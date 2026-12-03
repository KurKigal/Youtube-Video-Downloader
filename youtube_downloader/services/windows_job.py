"""Windows Job Object ownership for a suspended Popen child."""
from __future__ import annotations

import ctypes as ct
from ctypes import wintypes as w
from time import monotonic, sleep


class _Limits(ct.Structure):
    _fields_ = [("process_time", ct.c_int64), ("job_time", ct.c_int64), ("flags", w.DWORD),
                ("min_working_set", ct.c_size_t), ("max_working_set", ct.c_size_t),
                ("max_processes", w.DWORD), ("affinity", ct.c_size_t), ("priority", w.DWORD),
                ("scheduling", w.DWORD)]


class _ExtendedLimits(ct.Structure):
    _fields_ = [("basic", _Limits), ("io", ct.c_uint64 * 6), ("memory", ct.c_size_t * 4)]


class _Accounting(ct.Structure):
    _fields_ = [("times", ct.c_int64 * 4), ("faults", w.DWORD), ("total", w.DWORD),
                ("active", w.DWORD), ("terminated", w.DWORD)]


class WindowsJob:
    def __enter__(self):
        kernel = ct.WinDLL("kernel32", use_last_error=True)
        self._create = self._bind(kernel, "CreateJobObjectW", w.HANDLE, ct.c_void_p, w.LPCWSTR)
        self._set = self._bind(kernel, "SetInformationJobObject", w.BOOL, w.HANDLE, ct.c_int, ct.c_void_p, w.DWORD)
        self._assign = self._bind(kernel, "AssignProcessToJobObject", w.BOOL, w.HANDLE, w.HANDLE)
        self._terminate = self._bind(kernel, "TerminateJobObject", w.BOOL, w.HANDLE, w.UINT)
        self._query = self._bind(kernel, "QueryInformationJobObject", w.BOOL, w.HANDLE, ct.c_int, ct.c_void_p,
                                 w.DWORD, ct.c_void_p)
        self._close = self._bind(kernel, "CloseHandle", w.BOOL, w.HANDLE)
        self.handle = self._create(None, None)
        if not self.handle:
            raise ct.WinError(ct.get_last_error())
        limits = _ExtendedLimits()
        limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not self._set(self.handle, 9, ct.byref(limits), ct.sizeof(limits)):
            error = ct.WinError(ct.get_last_error())
            self._close(self.handle)
            raise error
        return self

    @staticmethod
    def _bind(module, name, result, *arguments):
        function = getattr(module, name)
        function.restype, function.argtypes = result, arguments
        return function

    def start(self, process) -> None:
        handle = int(process._handle)  # Popen retains the process handle on Windows.
        if not self._assign(self.handle, handle):
            raise ct.WinError(ct.get_last_error())
        # Popen has closed the primary thread handle. Resume the assigned process.
        resume = self._bind(ct.WinDLL("ntdll"), "NtResumeProcess", ct.c_long, w.HANDLE)
        if resume(handle) != 0:
            raise OSError("Could not resume the assigned engine process")

    def stop(self) -> None:
        accounting = _Accounting()

        def active() -> int:
            if not self._query(self.handle, 1, ct.byref(accounting), ct.sizeof(accounting), None):
                raise ct.WinError(ct.get_last_error())
            return accounting.active

        if active() and not self._terminate(self.handle, 1) and active():
            raise ct.WinError(ct.get_last_error())
        deadline = monotonic() + 2.0
        while active():
            if monotonic() >= deadline:
                raise OSError("Timed out reaping the engine process tree")
            sleep(0.02)

    def __exit__(self, *_):
        self._close(self.handle)
