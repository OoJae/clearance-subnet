"""One download from an address that somebody else chose, such as a miner's mirror.

urllib alone trusts the server too much for that. Its time limit is per read, so a server that sends one byte now and
then holds the caller for hours. A chunk size of -1, or a redirect with an endless page, gets past any size limit into
memory. It opens file:// and ftp:// addresses, and raises on anything that is not an address.

fetch() is urllib with one clock and one size limit over the whole exchange: every address of the host name, the TLS
handshake, headers, redirects and body. It never raises. Only the system's own name lookup is outside the clock.
"""
from __future__ import annotations

import functools
import http.client
import io
import ipaddress
import socket
import time
import urllib.error
import urllib.request

UA = "Mozilla/5.0 (research-client)"
CONNECT = 20.0                                         # seconds that one address of a host name gets to answer
ASK_LATER = (408, 425, 429)                            # 4xx answers that say to come back later
FAKE_IPS = ipaddress.ip_network("198.18.0.0/15")       # what some VPN and proxy tools answer for every public name
NAT64 = ipaddress.ip_network("64:ff9b::/96")           # an IPv4 address, as a network that has only IPv6 writes it


class Clock:
    """Seconds the next wait may take: at most `each`, and at most `total` for all waits together."""

    def __init__(self, each: float, total: float | None):
        self.each, self.end = each, float("inf") if total is None else time.monotonic() + total

    def left(self) -> float:
        s = min(self.each, self.end - time.monotonic())
        if s <= 0:
            raise TimeoutError("the download took too long")
        return s


class Timed(io.RawIOBase):
    """What a socket receives, with the clock checked before every read."""

    def __init__(self, raw: io.RawIOBase, sock: socket.socket, clock: Clock):
        self.raw, self.sock, self.clock = raw, sock, clock

    def readable(self) -> bool:
        return True

    def readinto(self, b) -> int | None:
        self.sock.settimeout(self.clock.left())
        return self.raw.readinto(b)

    def close(self) -> None:
        self.raw.close()
        super().close()


class Response(http.client.HTTPResponse):
    def __init__(self, clock: Clock, sock: socket.socket, *a, **k):
        super().__init__(sock, *a, **k)
        self.fp = io.BufferedReader(Timed(self.fp.detach(), sock, clock), 1 << 16)


def internal(ip: str) -> bool:
    """An address of this machine or of the network it sits in, which no stranger may point us at."""
    a = ipaddress.ip_address(ip.split("%")[0])
    a = getattr(a, "ipv4_mapped", None) or (ipaddress.ip_address(int(a) % 2**32) if a in NAT64 else a)
    return not a.is_global and a not in FAKE_IPS


def dial(address: tuple[str, int], clock: Clock, public: bool) -> socket.socket:
    """A connection to the first address of the host name that answers. A name can have hundreds that never do."""
    err: OSError = OSError("the host name has no address")
    for family, kind, proto, _, addr in socket.getaddrinfo(*address, type=socket.SOCK_STREAM):
        if public and internal(addr[0]):
            raise ValueError("not a public address")
        s = socket.socket(family, kind, proto)
        try:
            s.settimeout(min(CONNECT, clock.left()))
            s.connect(addr)
            s.settimeout(clock.left())          # for the TLS handshake and the request
            return s
        except OSError as e:
            s.close()
            err = e
    raise err


class Handler(urllib.request.AbstractHTTPHandler):
    """http and https on the clock."""

    def __init__(self, clock: Clock, public: bool):
        super().__init__()
        self.clock, self.public = clock, public

    def start(self, cls, req):
        public = self.public and not (req._tunnel_host or req.has_proxy())      # a proxy may well be in our own network

        def connection(host: str, timeout=None, **kw):
            c = cls(host, timeout=self.clock.left(), **kw)
            c._create_connection = lambda address, *a: dial(address, self.clock, public)
            c.response_class = functools.partial(Response, self.clock)
            return c
        return self.do_open(connection, req)

    def http_open(self, req):
        return self.start(http.client.HTTPConnection, req)

    def https_open(self, req):
        return self.start(http.client.HTTPSConnection, req)

    http_request = https_request = urllib.request.AbstractHTTPHandler.do_request_


class Redirects(urllib.request.HTTPRedirectHandler):
    """A few redirects, to http and https only."""
    max_redirections = 5

    def http_error_302(self, req, fp, code, msg, headers):
        fp.close()                  # urllib would first read the redirect's own page to its end, however long it is
        return super().http_error_302(req, fp, code, msg, headers)

    http_error_301 = http_error_303 = http_error_307 = http_error_308 = http_error_302

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.lower().startswith(("http://", "https://")):
            raise urllib.error.HTTPError(req.full_url, code, "redirect to another kind of address", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url: str, limit: int, timeout: float = 60.0, total: float | None = None,
          schemes: tuple[str, ...] = ("http", "https", "file"), public: bool = False) -> tuple[str, bytes | None]:
    """("ok", body);
    ("absent", None) when that is the publisher's doing and asking again is no use: an HTTP 4xx, a body over `limit`,
        something that is not an address, or an address or a redirect we do not follow;
    ("unreachable", None) for what may pass, or may be our own line: no answer, a broken connection, a body that ends
        before its declared length, an HTTP 5xx, 408, 425 or 429, or no end within `total` seconds.
    `public` refuses hosts in our own network (for a request that goes through a proxy, that is up to the proxy)."""
    clock = Clock(timeout, total)
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        if req.type not in schemes or not (req.host or req.type == "file"):
            return "absent", None
        opener = urllib.request.OpenerDirector()
        for h in (urllib.request.ProxyHandler(), Handler(clock, public), Redirects(),
                  urllib.request.HTTPErrorProcessor(), urllib.request.HTTPDefaultErrorHandler(), urllib.request.FileHandler()):
            opener.add_handler(h)
        with opener.open(req, timeout=timeout) as r:
            body, missing = io.BytesIO(), lambda: getattr(r, "length", None) or 0      # of the length it declared, if any
            while body.tell() + missing() <= limit and (piece := r.read1(1 << 16)):
                body.write(piece)
            if body.tell() + missing() > limit:
                return "absent", None
            # a connection that breaks early ends the body without an error: only the declared length shows it
            return ("unreachable", None) if missing() else ("ok", body.getvalue())
    except urllib.error.HTTPError as e:
        e.close()
        return ("unreachable" if e.code >= 500 or e.code in ASK_LATER else "absent"), None
    except (ValueError, OverflowError, http.client.InvalidURL):
        return "absent", None
    except Exception:
        return "unreachable", None
