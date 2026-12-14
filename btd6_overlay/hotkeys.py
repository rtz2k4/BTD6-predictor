"""System-wide hotkeys, so the overlay can be driven while the game has focus.

Uses the Win32 ``RegisterHotKey`` API: Windows posts a ``WM_HOTKEY`` message to
this process when the combination is pressed. Nothing here reads, hooks or
sends input to any other program. On other platforms global hotkeys are
unavailable and the overlay's own shortcuts and tray menu still work.
"""

from __future__ import annotations

import ctypes
import logging
import sys

from PySide6.QtCore import QAbstractNativeEventFilter, QCoreApplication, QObject, Qt, Signal
from PySide6.QtGui import QKeySequence

log = logging.getLogger(__name__)

SUPPORTED = sys.platform == "win32"

MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x8, 0x4000
WM_HOTKEY = 0x0312

_VK_NAMED = {
    Qt.Key.Key_Space: 0x20, Qt.Key.Key_PageUp: 0x21, Qt.Key.Key_PageDown: 0x22,
    Qt.Key.Key_End: 0x23, Qt.Key.Key_Home: 0x24, Qt.Key.Key_Left: 0x25, Qt.Key.Key_Up: 0x26,
    Qt.Key.Key_Right: 0x27, Qt.Key.Key_Down: 0x28, Qt.Key.Key_Insert: 0x2D, Qt.Key.Key_Delete: 0x2E,
    Qt.Key.Key_Pause: 0x13, Qt.Key.Key_Tab: 0x09, Qt.Key.Key_Backspace: 0x08,
    Qt.Key.Key_Return: 0x0D, Qt.Key.Key_Enter: 0x0D, Qt.Key.Key_Escape: 0x1B,
    Qt.Key.Key_Semicolon: 0xBA, Qt.Key.Key_Equal: 0xBB, Qt.Key.Key_Plus: 0xBB, Qt.Key.Key_Comma: 0xBC,
    Qt.Key.Key_Minus: 0xBD, Qt.Key.Key_Period: 0xBE, Qt.Key.Key_Slash: 0xBF, Qt.Key.Key_QuoteLeft: 0xC0,
    Qt.Key.Key_BracketLeft: 0xDB, Qt.Key.Key_Backslash: 0xDC, Qt.Key.Key_BracketRight: 0xDD,
    Qt.Key.Key_Apostrophe: 0xDE,
}


def parse_hotkey(text: str) -> tuple[int, int]:
    """Turn ``"Ctrl+Alt+PgDown"`` into Win32 ``(modifiers, virtual_key)``.

    Raises ``ValueError`` for an empty, unparsable or unsupported combination.
    """
    seq = QKeySequence(text)
    if seq.isEmpty() or seq.count() != 1:
        raise ValueError(f"not a single key combination: {text!r}")
    combo = seq[0]
    key = combo.key()
    mods_qt = combo.keyboardModifiers()

    key_value = key.value if hasattr(key, "value") else int(key)
    if Qt.Key.Key_A.value <= key_value <= Qt.Key.Key_Z.value or Qt.Key.Key_0.value <= key_value <= Qt.Key.Key_9.value:
        vk = key_value  # Qt uses ASCII for letters and digits, as Win32 does
    elif Qt.Key.Key_F1.value <= key_value <= Qt.Key.Key_F24.value:
        vk = 0x70 + key_value - Qt.Key.Key_F1.value
    elif key in _VK_NAMED:
        vk = _VK_NAMED[key]
    else:
        raise ValueError(f"unsupported key in {text!r}")

    mods = 0
    if mods_qt & Qt.KeyboardModifier.ControlModifier:
        mods |= MOD_CONTROL
    if mods_qt & Qt.KeyboardModifier.AltModifier:
        mods |= MOD_ALT
    if mods_qt & Qt.KeyboardModifier.ShiftModifier:
        mods |= MOD_SHIFT
    if mods_qt & Qt.KeyboardModifier.MetaModifier:
        mods |= MOD_WIN
    if not mods & (MOD_CONTROL | MOD_ALT | MOD_WIN):
        # A bare key (or Shift+key) would be swallowed in every program, the game included.
        raise ValueError(f"{text!r} needs Ctrl, Alt or Win so it does not block normal typing")
    return mods, vk


class _Filter(QAbstractNativeEventFilter):
    def __init__(self, owner: "GlobalHotkeys"):
        super().__init__()
        self._owner = owner

    def nativeEventFilter(self, event_type, message):  # noqa: N802 (Qt API)
        # PySide passes ``message`` as a VoidPtr, which is falsy: test its address instead.
        address = int(message) if message is not None else 0
        if address and bytes(event_type) == b"windows_generic_MSG":
            from ctypes import wintypes

            msg = wintypes.MSG.from_address(address)
            if msg.message == WM_HOTKEY and self._owner._dispatch(int(msg.wParam)):
                return True, 0
        return False, 0


class GlobalHotkeys(QObject):
    """Registers named hotkeys and emits :attr:`activated` with the action name."""

    activated = Signal(str)

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self._ids: dict[int, str] = {}
        self._next_id = 1
        self._filter: _Filter | None = None
        self._user32 = None
        if SUPPORTED:
            from ctypes import wintypes

            self._user32 = ctypes.WinDLL("user32", use_last_error=True)
            self._user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
            self._user32.RegisterHotKey.restype = wintypes.BOOL
            self._user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
            self._user32.UnregisterHotKey.restype = wintypes.BOOL
            self._filter = _Filter(self)
            QCoreApplication.instance().installNativeEventFilter(self._filter)

    @property
    def registered(self) -> dict[str, int]:
        return {action: hid for hid, action in self._ids.items()}

    def register_all(self, hotkeys: dict[str, str]) -> dict[str, str]:
        """Replace all hotkeys. Returns ``{action: error}`` for those that failed."""
        self.unregister_all()
        errors: dict[str, str] = {}
        if not SUPPORTED:
            return {a: "global hotkeys are only available on Windows" for a, s in hotkeys.items() if s}
        for action, text in hotkeys.items():
            if not text:
                continue  # disabled by the user
            try:
                mods, vk = parse_hotkey(text)
            except ValueError as exc:
                errors[action] = str(exc)
                continue
            hid = self._next_id
            self._next_id += 1
            if self._user32.RegisterHotKey(None, hid, mods | MOD_NOREPEAT, vk):
                self._ids[hid] = action
            else:
                err = ctypes.get_last_error()
                errors[action] = (
                    f"{text} is already taken by another program" if err == 1409 else f"{text}: Windows error {err}"
                )
        for action, err in errors.items():
            log.warning("Global hotkey for %s not registered: %s", action, err)
        return errors

    def unregister_all(self) -> None:
        if self._user32 is not None:
            for hid in self._ids:
                self._user32.UnregisterHotKey(None, hid)
        self._ids.clear()

    def close(self) -> None:
        self.unregister_all()
        if self._filter is not None:
            QCoreApplication.instance().removeNativeEventFilter(self._filter)
            self._filter = None

    def _dispatch(self, hotkey_id: int) -> bool:
        action = self._ids.get(hotkey_id)
        if action is None:
            return False
        self.activated.emit(action)
        return True
