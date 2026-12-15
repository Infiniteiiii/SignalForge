"""Same-user, same-account execution exclusion; no broker or AI access."""
import os
from pathlib import Path


class ExecutionLock:
    """Hold across a runner's lifetime, or one manual start/submission.

    The OS releases a crashed process's lock. The file is deliberately retained.
    This is not a distributed lock across machines or protection from old code.
    """
    def __init__(self, journal_path):
        self.path = Path(journal_path).with_suffix('.execution.lock')
        self.stream = None

    def acquire(self):
        if self.stream is not None:
            raise ValueError('Execution lock is already held by this owner.')
        if self.path.is_symlink() or (hasattr(self.path, 'is_junction') and self.path.is_junction()):
            raise ValueError('Execution lock cannot be a link.')
        stream = self.path.open('a+b')
        try:
            if stream.seek(0, 2) == 0:
                stream.write(b'0'); stream.flush()
            stream.seek(0)
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            stream.close()
            raise ValueError('Another paper execution session owns this account. Stop it first.') from None
        self.stream = stream
        return self

    def release(self):
        stream, self.stream = self.stream, None
        if stream is None:
            return
        try:
            stream.seek(0)
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
        finally:
            stream.close()

    def __enter__(self):
        return self.acquire()

    def __exit__(self, *_):
        self.release()
