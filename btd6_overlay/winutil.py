"""Window-focus helpers for Windows; they do nothing on other platforms.

When the "type a round" hotkey pulls the overlay to the front, these remember
which window had focus (normally the game) and give focus back afterwards, so
the player does not have to click back into the game. Only the window focus
changes: no input is sent to the other window.
"""

from __future__ import annotations

import sys

if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _user32.GetForegroundWindow.restype = wintypes.HWND
    _user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    _user32.SetForegroundWindow.restype = wintypes.BOOL
    _user32.IsWindow.argtypes = [wintypes.HWND]
    _user32.IsWindow.restype = wintypes.BOOL

    def foreground_window() -> int | None:
        return _user32.GetForegroundWindow() or None

    def restore_foreground(hwnd: int | None) -> bool:
        if not hwnd or not _user32.IsWindow(hwnd):
            return False
        return bool(_user32.SetForegroundWindow(hwnd))

else:

    def foreground_window() -> int | None:
        return None

    def restore_foreground(hwnd: int | None) -> bool:
        return False
