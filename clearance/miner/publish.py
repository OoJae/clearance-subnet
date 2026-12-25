"""Publish a reveal mirror kept in a git clone: commit whatever changed and push it.

    python -I -m clearance.miner.publish REPO_DIR

Use it as a miner's --publish-cmd, with --mirror-dir REPO_DIR/<hotkey ss58> and
--mirror-url https://raw.githubusercontent.com/<owner>/<repo>/main/<hotkey ss58>. Several miners on one
machine can share the clone: a lock serialises them. A failed push is retried with a rebase in
between; the exit code is 0 only once the remote has the commit, so the miner retries the reveal at its
next poll otherwise. It refuses to publish while a miner's sealed tables lie in the clone.
"""
from __future__ import annotations

import fcntl
import os
import re
import subprocess
import sys
import time


def git(repo: str, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    p = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, timeout=300)
    if check and p.returncode:
        raise RuntimeError(f"git {args[0]} failed: {(p.stderr or p.stdout).strip()[:300]}")
    return p


def publish(repo: str, attempts: int = 4, wait: float = 15.0) -> int:
    with open(os.path.join(repo, ".git", "clearance-publish.lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        for p in git(repo, "ls-files", "--others", "--exclude-standard", "-z").stdout.split("\0"):
            if re.search(r"(^|/)miner/[^/]+/tables/", p):
                raise RuntimeError(f"{p} is a sealed table and must stay secret: keep the miner's --data folder out of {repo}")
        git(repo, "rebase", "--quit", check=False)      # one that was left half-way: keep the files, which --abort would delete
        if git(repo, "symbolic-ref", "-q", "HEAD", check=False).returncode:      # it leaves the folder on no branch
            git(repo, "add", "-A")
            git(repo, "checkout", "-q", "-B", "main")
        git(repo, "add", "-A")
        if (git(repo, "diff", "--cached", "--quiet", check=False).returncode != 0
                or os.path.exists(os.path.join(repo, ".git", "MERGE_HEAD"))):        # a merge left half-way that changes nothing here
            changed = git(repo, "diff", "--cached", "--name-only").stdout.split()
            git(repo, "commit", "-q", "-m", "reveals: " + ", ".join(changed[:6]) + (" ..." if len(changed) > 6 else ""))
        for i in range(attempts):
            push = git(repo, "push", "-q", "origin", "HEAD", check=False)
            if push.returncode == 0:
                return 0
            print(f"push failed ({i + 1}/{attempts}): {(push.stderr or push.stdout).strip()[-300:]}", file=sys.stderr)
            # where both sides changed a file, ours wins; a rebase left open would make every later push fail
            if git(repo, "pull", "-q", "--rebase", "-X", "theirs", "origin", "main", check=False).returncode:
                git(repo, "rebase", "--abort", check=False)
            if i < attempts - 1:
                time.sleep(wait * (i + 1))
        return 1


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    try:
        sys.exit(publish(sys.argv[1]))
    except RuntimeError as e:
        sys.exit(f"not published: {e}")
