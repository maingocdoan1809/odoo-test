"""OS ownership for the local OQA browser service."""
import ctypes as ct
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import subprocess


def directory():
    return Path(os.getenv("OQA_DAEMON_DIR") or Path.home() / ".oqa" / "daemon").resolve()


def secure_directory():
    root = directory()
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name == "nt":
        # On a new directory remove inherited ACEs before writing a token.
        sid = subprocess.check_output(["whoami", "/user", "/fo", "csv", "/nh"],
                                      creationflags=subprocess.CREATE_NO_WINDOW).decode("ascii", "ignore").strip().split('"')[-2]
        subprocess.run(["icacls", str(root), "/inheritance:r", "/grant:r", f"*{sid}:(OI)(CI)F"],
                       check=True, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
    else:
        root.chmod(0o700)


def kernel():
    k = ct.WinDLL("kernel32", use_last_error=True)
    handle = ct.c_void_p
    k.CreateMutexW.argtypes = [handle, ct.c_int, ct.c_wchar_p]
    k.CreateMutexW.restype = handle
    k.WaitForSingleObject.argtypes = [handle, ct.c_uint]
    k.WaitForSingleObject.restype = ct.c_uint
    k.ReleaseMutex.argtypes = k.CloseHandle.argtypes = [handle]
    k.CreateJobObjectW.restype = k.GetCurrentProcess.restype = handle
    k.SetInformationJobObject.argtypes = [handle, ct.c_int, handle, ct.c_uint]
    k.AssignProcessToJobObject.argtypes = [handle, handle]
    return k


@contextmanager
def mutex(name, wait=15000):
    if os.name != "nt":
        import fcntl
        directory().mkdir(parents=True, exist_ok=True, mode=0o700)
        with (directory() / (name + ".lock")).open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
            yield
        return
    k = kernel()
    suffix = hashlib.sha256(str(directory()).casefold().encode()).hexdigest()
    h = k.CreateMutexW(None, False, "Local\\OQA-" + name + suffix)
    if not h:
        raise ct.WinError(ct.get_last_error())
    try:
        if k.WaitForSingleObject(h, wait) not in (0, 128):
            raise TimeoutError("OQA daemon lock unavailable")
        try:
            yield
        finally:
            k.ReleaseMutex(h)
    finally:
        k.CloseHandle(h)


def own_children():
    """Keep the only job handle until process exit, including abrupt termination."""
    if os.name != "nt":
        return
    k = kernel()
    job = k.CreateJobObjectW(None, None)
    # JOBOBJECT_EXTENDED_LIMIT_INFORMATION starts with two LARGE_INTEGERs and LimitFlags.
    info = ct.create_string_buffer(144 if ct.sizeof(ct.c_void_p) == 8 else 112)
    ct.c_uint.from_buffer(info, 16).value = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not job or not k.SetInformationJobObject(job, 9, info, ct.sizeof(info)) or not k.AssignProcessToJobObject(job, k.GetCurrentProcess()):
        raise ct.WinError(ct.get_last_error())
    return job
