"""Only one R6 Counter may run.  A new start ends any copy that is still running (even one whose window is gone),
so two counters can never fight over the mouse."""
import ctypes
import json
import os
from ctypes import wintypes

from .model import settings_path

k32 = ctypes.windll.kernel32
k32.OpenProcess.restype = wintypes.HANDLE
k32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
k32.CloseHandle.argtypes = [wintypes.HANDLE]
k32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
PROCESS_TERMINATE, PROCESS_QUERY_LIMITED = 0x0001, 0x1000


def _lock():
    return settings_path().with_name("running.json")


def _image(pid):
    h = k32.OpenProcess(PROCESS_QUERY_LIMITED, False, pid)
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(520)
        n = wintypes.DWORD(520)
        return buf.value if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)) else ""
    finally:
        k32.CloseHandle(h)


def take_over(log=lambda m: None):
    """End an older R6 Counter that is still running, then mark this one as the running copy."""
    me = os.getpid()
    try:
        old = json.loads(_lock().read_text(encoding="utf-8"))
    except Exception:
        old = {}
    for pid in [old.get("pid"), old.get("parent")]:
        if not pid or pid in (me, os.getppid()):
            continue
        img = os.path.basename(_image(int(pid))).lower()
        if img.startswith("r6 counter") or (old.get("dev") and img.startswith("python")):
            h = k32.OpenProcess(PROCESS_TERMINATE, False, int(pid))
            if h:
                k32.TerminateProcess(h, 0)
                k32.CloseHandle(h)
                log(f"ended an older R6 Counter that was still running (pid {pid})")
    try:
        import sys
        _lock().write_text(json.dumps({"pid": me, "parent": os.getppid(), "dev": not getattr(sys, "frozen", False)}),
                           encoding="utf-8")
    except Exception:
        pass


def release():
    try:
        cur = json.loads(_lock().read_text(encoding="utf-8"))
        if cur.get("pid") == os.getpid():
            _lock().unlink()
    except Exception:
        pass
