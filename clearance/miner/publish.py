"""Publish a reveal mirror kept in a git clone: commit whatever changed and push it.

    python -I -m clearance.miner.publish REPO_DIR

Use it as a miner's --publish-cmd, with --mirror-dir REPO_DIR/<hotkey ss58> and
--mirror-url https://raw.githubusercontent.com/<owner>/<repo>/main/<hotkey ss58>. Several miners on one
machine can share the clone: a lock serialises them. A failed push is retried with a rebase in
between; the exit code is 0 only once the remote has the commit, so the miner retries the reveal at its
next poll otherwise.
"""
from __future__ import annotations

import fcntl
import os
import subprocess
import sys
import time


def git(repo: str, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, timeout=300, check=check)


def publish(repo: str, attempts: int = 4, wait: float = 15.0) -> int:
    with open(os.path.join(repo, ".git", "clearance-publish.lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        git(repo, "add", "-A")
        if git(repo, "diff", "--cached", "--quiet", check=False).returncode != 0:
            changed = git(repo, "diff", "--cached", "--name-only").stdout.split()
            git(repo, "commit", "-q", "-m", "reveals: " + ", ".join(changed[:6]) + (" ..." if len(changed) > 6 else ""))
        for i in range(attempts):
            push = git(repo, "push", "-q", "origin", "HEAD", check=False)
            if push.returncode == 0:
                return 0
            print(f"push failed ({i + 1}/{attempts}): {(push.stderr or push.stdout).strip()[-300:]}", file=sys.stderr)
            git(repo, "pull", "-q", "--rebase", "origin", "main", check=False)
            if i < attempts - 1:
                time.sleep(wait * (i + 1))
        return 1


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    sys.exit(publish(sys.argv[1]))
