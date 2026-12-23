"""Runs a program from the Microsoft Store package so that everything it starts stays in the package.

Postgres's programs start each other through cmd.exe. Windows runs cmd.exe outside the package,
where it may not start anything from it ("Access is denied"). A program started with the policy
below keeps its whole family inside. (Windows calls leaving "breakaway"; see
PROC_THREAD_ATTRIBUTE_DESKTOP_APP_POLICY in the documentation of UpdateProcThreadAttribute.)

    python in_package.py <program> [arguments]      (same input, output and exit code)
"""
import ctypes
import msvcrt
import subprocess
import sys
from ctypes import wintypes

DESKTOP_APP_POLICY = 0x00020012
STAY_IN_PACKAGE = wintypes.DWORD(0x02)      # PROCESS_CREATION_DESKTOP_APP_BREAKAWAY_DISABLE_PROCESS_TREE
EXTENDED_STARTUPINFO_PRESENT = 0x00080000
CREATE_NO_WINDOW = 0x08000000
STARTF_USESTDHANDLES = 0x00000100
HANDLE_FLAG_INHERIT = 1


class StartupInfo(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("reserved", wintypes.LPWSTR), ("desktop", wintypes.LPWSTR),
                ("title", wintypes.LPWSTR), ("x", wintypes.DWORD), ("y", wintypes.DWORD),
                ("width", wintypes.DWORD), ("height", wintypes.DWORD), ("columns", wintypes.DWORD),
                ("rows", wintypes.DWORD), ("fill", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("show", wintypes.WORD), ("cbReserved2", wintypes.WORD), ("reserved2", ctypes.c_void_p),
                ("stdin", wintypes.HANDLE), ("stdout", wintypes.HANDLE), ("stderr", wintypes.HANDLE),
                ("attributes", ctypes.c_void_p)]


class ProcessInformation(ctypes.Structure):
    _fields_ = [("process", wintypes.HANDLE), ("thread", wintypes.HANDLE),
                ("pid", wintypes.DWORD), ("tid", wintypes.DWORD)]


def main(argv: list[str]) -> int:
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.UpdateProcThreadAttribute.argtypes = [
        ctypes.c_void_p, wintypes.DWORD, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t,
        ctypes.c_void_p, ctypes.c_void_p]
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel32.SetHandleInformation.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD]

    def check(ok):
        if not ok:
            raise ctypes.WinError(ctypes.get_last_error())

    size = ctypes.c_size_t()
    kernel32.InitializeProcThreadAttributeList(None, 1, 0, ctypes.byref(size))      # says how big
    attributes = ctypes.create_string_buffer(size.value)
    check(kernel32.InitializeProcThreadAttributeList(attributes, 1, 0, ctypes.byref(size)))
    check(kernel32.UpdateProcThreadAttribute(attributes, 0, DESKTOP_APP_POLICY, ctypes.byref(STAY_IN_PACKAGE),
                                             ctypes.sizeof(STAY_IN_PACKAGE), None, None))
    handles = [msvcrt.get_osfhandle(n) for n in (0, 1, 2)]
    for handle in handles:
        check(kernel32.SetHandleInformation(handle, HANDLE_FLAG_INHERIT, HANDLE_FLAG_INHERIT))
    startup = StartupInfo(flags=STARTF_USESTDHANDLES, stdin=handles[0], stdout=handles[1], stderr=handles[2],
                          attributes=ctypes.addressof(attributes))
    startup.cb = ctypes.sizeof(startup)
    started = ProcessInformation()
    command = ctypes.create_unicode_buffer(subprocess.list2cmdline(argv))
    check(kernel32.CreateProcessW(argv[0], command, None, None, True,
                                  EXTENDED_STARTUPINFO_PRESENT | CREATE_NO_WINDOW, None, None,
                                  ctypes.byref(startup), ctypes.byref(started)))
    kernel32.WaitForSingleObject(started.process, 0xFFFFFFFF)
    code = wintypes.DWORD()
    check(kernel32.GetExitCodeProcess(started.process, ctypes.byref(code)))
    return code.value


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
