"""Windows cross-process guard shared by the interactive app and installer preparation."""
import ctypes
from contextlib import contextmanager


class ProcessLockError(RuntimeError):
    pass


class DesktopOperationLock:
    """A bounded Windows Local mutex; other platforms use the deterministic no-op Adapter."""

    def __init__(self, timeout_seconds=30):
        self.timeout_seconds = timeout_seconds

    @contextmanager
    def guard(self):
        import os
        if os.name != "nt":
            yield
            return
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        create_mutex = kernel32.CreateMutexW
        create_mutex.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
        create_mutex.restype = ctypes.c_void_p
        handle = create_mutex(None, False, "Local\\BidMonitorDesktop.Operation")
        if not handle:
            raise ProcessLockError(
                f"无法创建桌面跨进程互斥锁：Win32 {ctypes.get_last_error()}")
        acquired = False
        try:
            result = kernel32.WaitForSingleObject(
                ctypes.c_void_p(handle), max(0, int(self.timeout_seconds * 1000)))
            if result not in (0, 0x80):  # WAIT_OBJECT_0 or WAIT_ABANDONED
                raise ProcessLockError(
                    "另一个桌面实例仍在运行或正在升级；请先正常退出旧应用后重试")
            acquired = True
            yield
        finally:
            if acquired:
                kernel32.ReleaseMutex(ctypes.c_void_p(handle))
            kernel32.CloseHandle(ctypes.c_void_p(handle))
