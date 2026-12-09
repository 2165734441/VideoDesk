"""Put the browser window that already shows a platform page in front.

This module is presentation only.  It never reads a captcha, fills a form or
bypasses a platform check; it only restores and foregrounds the window the app
already owns, so a person can complete the check themselves.

Two sources are used to find the right window:

* the persistent browser profile path (``--user-data-dir=...`` on the browser
  command line), which is unique to this app; and
* the page title, as a fallback when the profile is not visible in the process
  list (for example an already running browser reused by the user).
"""
from __future__ import annotations

import os
import subprocess
import time


_PID_CACHE: dict[str, tuple[float, list[int]]] = {}


def _profile_pids(profile_hint: str) -> list[int]:
    """PIDs of Edge/Chrome processes started with this user-data-dir."""
    hint = (profile_hint or '').strip()
    if os.name != 'nt' or not hint:
        return []
    cached = _PID_CACHE.get(hint)
    if cached:
        age = time.time() - cached[0]
        # A positive result is stable for a while; a negative one may simply be
        # a query that ran while the browser was still starting, so retry soon.
        if cached[1] and age < 10:
            return cached[1]
        if not cached[1] and age < 1.5:
            return []
    quoted = hint.replace("'", "''")
    # No double quotes in the script: subprocess quoting on Windows mangles a
    # -Command string that contains them, and the filter then silently matches
    # nothing.  The comparison is case-insensitive because Windows paths are.
    script = (
        "$h='" + quoted + "';"
        "Get-CimInstance Win32_Process | "
        "Where-Object { ($_.Name -eq 'msedge.exe' -or $_.Name -eq 'chrome.exe') -and "
        "$_.CommandLine -and "
        "$_.CommandLine.IndexOf($h, [System.StringComparison]::OrdinalIgnoreCase) -ge 0 } | "
        "ForEach-Object { $_.ProcessId }"
    )
    pids: list[int] = []
    for attempt in range(2):
        for exe in ('powershell', 'pwsh'):
            try:
                done = subprocess.run(
                    [exe, '-NoProfile', '-NonInteractive', '-Command', script],
                    capture_output=True, text=True, timeout=15,
                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
                pids = [int(x) for x in (done.stdout or '').split() if x.strip().isdigit()]
                break
            except Exception:
                continue
        if pids:
            break
        # WMI can lag a moment behind a just-launched browser; one short retry
        # avoids reporting "no window" for a browser that is already visible.
        if attempt == 0:
            time.sleep(0.8)
    _PID_CACHE[hint] = (time.time(), pids)
    return pids


def _windows() -> list[dict]:
    if os.name != 'nt':
        return []
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    rows: list[dict] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def enum_proc(hwnd, lparam):
        try:
            if not user32.IsWindowVisible(hwnd):
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if not length:
                return True
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            title = (buf.value or '').strip()
            if not title:
                return True
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            cls = ctypes.create_unicode_buffer(256)
            user32.GetClassNameW(hwnd, cls, 256)
            rect = wintypes.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(rect))
            rows.append({'hwnd': int(hwnd), 'pid': int(pid.value), 'title': title,
                         'class': cls.value or '',
                         'rect': (rect.left, rect.top, rect.right, rect.bottom)})
        except Exception:
            pass
        return True

    user32.EnumWindows(enum_proc, 0)
    return rows


def _move_back_on_screen(hwnd: int, rect: tuple[int, int, int, int]) -> None:
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    left, top, right, bottom = rect
    width, height = right - left, bottom - top
    if width <= 0 or height <= 0:
        return
    vx = user32.GetSystemMetrics(76)  # SM_XVIRTUALSCREEN
    vy = user32.GetSystemMetrics(77)  # SM_YVIRTUALSCREEN
    vw = user32.GetSystemMetrics(78)  # SM_CXVIRTUALSCREEN
    vh = user32.GetSystemMetrics(79)  # SM_CYVIRTUALSCREEN
    if vw <= 0 or vh <= 0:
        return
    if not (right <= vx or bottom <= vy or left >= vx + vw or top >= vy + vh):
        return
    # A window restored from a monitor that no longer exists would otherwise be
    # "in front" but invisible.  Put it in the middle of the current desktop.
    width, height = min(width, vw), min(height, vh)
    x = vx + max(0, (vw - width) // 2)
    y = vy + max(0, (vh - height) // 2)
    user32.SetWindowPos(wintypes.HWND(hwnd), wintypes.HWND(0), x, y, width, height,
                        0x0040)  # SWP_SHOWWINDOW


def _raise(hwnd: int, rect: tuple[int, int, int, int]) -> bool:
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    _move_back_on_screen(hwnd, rect)
    user32.ShowWindow(wintypes.HWND(hwnd), 9)  # SW_RESTORE
    foreground = user32.GetForegroundWindow()
    thread_fg = user32.GetWindowThreadProcessId(foreground, None) if foreground else 0
    thread_me = kernel32.GetCurrentThreadId()
    attached = False
    if thread_fg and thread_fg != thread_me:
        try:
            attached = bool(user32.AttachThreadInput(thread_me, thread_fg, True))
        except Exception:
            attached = False
    try:
        user32.BringWindowToTop(wintypes.HWND(hwnd))
        user32.SetForegroundWindow(wintypes.HWND(hwnd))
        try:
            user32.SwitchToThisWindow(wintypes.HWND(hwnd), True)
        except Exception:
            pass
    finally:
        if attached:
            try:
                user32.AttachThreadInput(thread_me, thread_fg, False)
            except Exception:
                pass
    if user32.GetForegroundWindow() == hwnd:
        return True
    # Windows sometimes refuses SetForegroundWindow for a process that is not
    # the active one.  A short topmost toggle still brings the window above the
    # workbench, which is all the user needs to see and solve the challenge.
    try:
        HWND_TOPMOST, HWND_NOTOPMOST = -1, -2
        SWP_NOMOVE, SWP_NOSIZE, SWP_SHOWWINDOW = 0x0002, 0x0001, 0x0040
        flags = SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW
        user32.SetWindowPos(wintypes.HWND(hwnd), wintypes.HWND(HWND_TOPMOST), 0, 0, 0, 0, flags)
        user32.SetWindowPos(wintypes.HWND(hwnd), wintypes.HWND(HWND_NOTOPMOST), 0, 0, 0, 0, flags)
        user32.SetForegroundWindow(wintypes.HWND(hwnd))
    except Exception:
        pass
    return True


def raise_window(title_hint: str = '', profile_hint: str = '') -> bool:
    """Restore and foreground the app's browser window.

    ``profile_hint`` is the persistent browser profile path; it identifies the
    window even when our own app is not the foreground process.  ``title_hint``
    is used when the profile is unknown.  Returns True when a candidate window
    was found, False when there was nothing to raise.
    """
    if os.name != 'nt':
        return False
    rows = _windows()
    if not rows:
        return False
    title = (title_hint or '').strip()
    pids = set(_profile_pids(profile_hint)) if profile_hint else set()

    def pick(rows_in):
        best = []
        for row in rows_in:
            width = row['rect'][2] - row['rect'][0]
            height = row['rect'][3] - row['rect'][1]
            if width <= 40 or height <= 40:
                continue
            score = width * height
            if 'chrome_widgetwin' in row['class'].lower():
                score += 10 ** 9
            if title and title in row['title']:
                score += 10 ** 10
            best.append((score, row))
        best.sort(key=lambda item: item[0], reverse=True)
        return [row for _, row in best]

    candidates = pick([row for row in rows if row['pid'] in pids]) if pids else []
    if not candidates and title:
        candidates = pick([row for row in rows
                           if title in row['title'] or row['title'] in title])
    if not candidates:
        return False
    for row in candidates[:2]:
        if _raise(row['hwnd'], row['rect']):
            return True
    return bool(candidates)
