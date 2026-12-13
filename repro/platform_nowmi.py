import os
import platform
import collections

# This machine hangs inside platform.machine()/uname() because CPython's
# optional WMI query never returns. Patch the public functions as well as the
# private helper so both PyInstaller and any child process stay fast.
_Uname = collections.namedtuple(
    "uname_result", "system node release version machine processor"
)

platform.machine = lambda: "AMD64"
platform.processor = lambda: "AMD64"
platform.uname = lambda: _Uname(
    "Windows", os.environ.get("COMPUTERNAME", "localhost"),
    "10", "10.0", "AMD64", "AMD64",
)
platform.win32_ver = lambda *args, **kwargs: ("10", "10.0", "", "")
