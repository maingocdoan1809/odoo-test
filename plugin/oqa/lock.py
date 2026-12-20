"""One runner per session, across processes."""
import errno
import os
from contextlib import contextmanager

from . import OqaError


class RunnerBusy(OqaError):
    pass


@contextmanager
def run_lock(path):
    """Own a session across processes. The OS releases the lock on process exit."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as handle:
        try:
            if os.name == "nt":
                import msvcrt
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as err:
            if err.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK, errno.EWOULDBLOCK):
                raise
            raise RunnerBusy("This session already has an active runner.") from err
        yield
