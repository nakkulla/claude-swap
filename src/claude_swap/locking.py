"""File locking for concurrent access protection."""

from __future__ import annotations

import os
import stat
import sys
import time
from pathlib import Path
from typing import IO

# Platform-specific imports for file locking
if sys.platform == "win32":
    import msvcrt
else:
    import fcntl

from claude_swap.exceptions import LockError


def _try_lock(fd: int) -> None:
    if sys.platform == "win32":
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
    else:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)


def _open_nofollow(path: Path, *, create: bool = False) -> int:
    if sys.platform != "win32":
        flags = os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK
        if create:
            flags |= os.O_CREAT | os.O_EXCL
        return os.open(path, flags, 0o600)

    # Windows has no O_NOFOLLOW. Open the reparse point itself so a
    # concurrent symlink swap cannot redirect the open to its target.
    import _winapi

    handle = _winapi.CreateFile(
        str(path), _winapi.GENERIC_READ | _winapi.GENERIC_WRITE,
        0x3, 0, 1 if create else _winapi.OPEN_EXISTING, 0x00200000, 0,
    )  # FILE_SHARE_READ | FILE_SHARE_WRITE, CREATE_NEW, FILE_FLAG_OPEN_REPARSE_POINT
    try:
        return msvcrt.open_osfhandle(handle, os.O_RDWR | os.O_BINARY)
    except BaseException:
        _winapi.CloseHandle(handle)
        raise


def _open_query_lock(path: Path) -> IO:
    try:
        fd = _open_nofollow(path)
    except FileNotFoundError:
        try:
            fd = _open_nofollow(path, create=True)
        except FileExistsError:
            fd = _open_nofollow(path)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or (
            sys.platform == "win32" and info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise OSError("Invalid lock file")
        return os.fdopen(fd, "r+b", buffering=0)
    except BaseException:
        os.close(fd)
        raise


class FileLock:
    """Cross-process file lock using platform-specific APIs."""

    def __init__(self, lock_path: Path, timeout: float = 10.0):
        self.lock_path = lock_path
        self.timeout = timeout
        self._lock_file: IO | None = None
        self._locked = False

    def acquire(self, timeout: float | None = None) -> bool:
        """Acquire exclusive lock with timeout.

        Args:
            timeout: Maximum seconds to wait for lock. Defaults to the
                timeout given at construction.

        Returns:
            True if lock acquired, False if timeout.
        """
        if timeout is None:
            timeout = self.timeout
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock_file = open(self.lock_path, "w")

        start = time.monotonic()
        while True:
            try:
                _try_lock(self._lock_file.fileno())
                self._locked = True
                return True
            except (BlockingIOError, OSError):
                if time.monotonic() - start > timeout:
                    self._lock_file.close()
                    self._lock_file = None
                    return False
                time.sleep(0.1)

    def release(self) -> None:
        """Release the lock."""
        if self._lock_file and self._locked:
            if sys.platform == "win32":
                # Windows: unlock using msvcrt
                try:
                    msvcrt.locking(self._lock_file.fileno(), msvcrt.LK_UNLCK, 1)
                except OSError:
                    pass  # File may already be unlocked
            else:
                # POSIX: unlock using fcntl
                fcntl.flock(self._lock_file.fileno(), fcntl.LOCK_UN)
            self._lock_file.close()
            self._lock_file = None
            self._locked = False

    def __enter__(self) -> FileLock:
        if not self.acquire():
            raise LockError("Failed to acquire lock - another instance may be running")
        return self

    def __exit__(self, *args) -> None:
        self.release()


class QueryLock(FileLock):
    """Take the switch lock without creating the directory or truncating the file."""

    def acquire(self, timeout: float | None = None) -> bool:
        handle = _open_query_lock(self.lock_path)
        try:
            deadline = time.monotonic() + (self.timeout if timeout is None else timeout)
            while True:
                try:
                    _try_lock(handle.fileno())
                except OSError:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        return False
                    time.sleep(min(0.05, remaining))
                else:
                    self._lock_file = handle
                    self._locked = True
                    return True
        finally:
            if not self._locked:
                handle.close()

    def is_current(self) -> bool:
        try:
            return os.path.samestat(os.fstat(self._lock_file.fileno()), self.lock_path.lstat())
        except OSError:
            return False
