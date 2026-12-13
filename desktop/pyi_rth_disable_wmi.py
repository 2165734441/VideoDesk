"""PyInstaller runtime hook: disable CPython's optional WMI probe before imports.

Python 3.12's platform module can block for minutes on this Windows host while
querying WMI. PySide6 and PyInstaller's bootstrap import platform before
desktop.main gets a chance to disable it, so this hook runs first.
"""
import os
import sys

try:
    if os.name == "nt":
        import platform

        class _DisabledWmi:
            @staticmethod
            def exec_query(*args, **kwargs):
                raise OSError("WMI disabled")

        platform._wmi = _DisabledWmi()
except Exception:
    pass
