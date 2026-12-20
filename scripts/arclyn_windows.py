"""Windows process ownership and discovery for the Arclyn desktop launcher."""
import ctypes as c
from ctypes import wintypes as w
import os
from pathlib import Path
import socket
import struct

if os.name == "nt":
    kernel = c.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = w.HANDLE
    kernel.CreateJobObjectW.restype = w.HANDLE


def listeners(executable):
    """Yield only loopback listeners owned by this checkout's exact executable."""
    if os.name != "nt":
        return
    table = c.windll.iphlpapi.GetExtendedTcpTable
    size = w.DWORD()
    table(None, c.byref(size), False, socket.AF_INET, 3, 0)
    for _ in range(3):
        buf = c.create_string_buffer(size.value)
        rc = table(buf, c.byref(size), False, socket.AF_INET, 3, 0)
        if rc == 0:
            break
        if rc != 122:
            raise OSError("Cannot inspect local listeners")
    else:
        raise OSError("Local listeners changed during startup. Retry.")
    for i in range(struct.unpack_from("<I", buf)[0]):
        _, addr, port, _, _, pid = struct.unpack_from("<6I", buf, 4 + i * 24)
        if addr != 0x0100007f:
            continue
        handle = kernel.OpenProcess(0x1000, False, pid)
        if not handle:
            continue
        try:
            path = c.create_unicode_buffer(32768)
            length = w.DWORD(len(path))
            if (kernel.QueryFullProcessImageNameW(w.HANDLE(handle), 0, path, c.byref(length))
                    and Path(path.value).resolve() == executable.resolve()):
                yield socket.ntohs(port & 0xffff), pid
        finally:
            kernel.CloseHandle(w.HANDLE(handle))


class Job:
    """Windows kills only assigned children if the owning console closes abruptly."""
    def __init__(self):
        self.handle = None
        if os.name == "nt":
            handle = kernel.CreateJobObjectW(None, None)
            if not handle:
                raise c.WinError(c.get_last_error())
            self.handle = w.HANDLE(handle)
            # JOBOBJECT_EXTENDED_LIMIT_INFORMATION, BasicLimitInformation.LimitFlags
            limits = c.create_string_buffer(144 if c.sizeof(c.c_void_p) == 8 else 112)
            struct.pack_into("<I", limits, 16, 0x2000)
            if not kernel.SetInformationJobObject(self.handle, 9, limits, len(limits)):
                self.close()
                raise OSError("Cannot configure child cleanup. Check Windows job permissions.")

    def add(self, process):
        if self.handle and not kernel.AssignProcessToJobObject(self.handle, w.HANDLE(int(process._handle))):
            process.terminate()
            process.wait(timeout=5)
            raise OSError("Cannot supervise model process. Check Windows job permissions.")

    def close(self):
        if self.handle:
            kernel.CloseHandle(self.handle)
            self.handle = None
