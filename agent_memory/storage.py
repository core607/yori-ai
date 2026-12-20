"""Local POSIX storage. Locks live separately from replaced files."""
import fcntl
import hashlib
import os
import tempfile
from contextlib import contextmanager
from pathlib import Path


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read(path):
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""


def atomic(path, text, backup=None):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if path.exists():
        old = read(path)
        if old == text:
            return
        if backup:
            atomic(backup, old)
    tmp = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    try:
        with tmp:
            tmp.write(text.encode())
            tmp.flush()
            os.fsync(tmp.fileno())
        os.replace(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


@contextmanager
def lock(path, *, shared=False, wait=True):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with path.open("a") as fd:
        flags = fcntl.LOCK_SH if shared else fcntl.LOCK_EX
        fcntl.flock(fd, flags if wait else flags | fcntl.LOCK_NB)
        yield
