"""User settings, kept in a small JSON file the user can also edit by hand."""

from __future__ import annotations

import json
import logging
import os
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from . import APP_ID

log = logging.getLogger(__name__)

UPCOMING_MIN, UPCOMING_MAX = 5, 10
OPACITY_MIN, OPACITY_MAX = 0.3, 1.0
SCALE_MIN, SCALE_MAX = 0.8, 1.6

# Global hotkeys work while the game has focus. Ctrl+Alt with navigation keys
# avoids BTD6's own hotkeys and the AltGr (Ctrl+Alt) letters of many layouts.
DEFAULT_HOTKEYS: dict[str, str] = {
    "toggle_visibility": "Ctrl+Alt+Home",
    "next_round": "Ctrl+Alt+PgDown",
    "previous_round": "Ctrl+Alt+PgUp",
    "forward_10": "Ctrl+Alt+Shift+PgDown",
    "back_10": "Ctrl+Alt+Shift+PgUp",
    "go_to_round": "Ctrl+Alt+Insert",
    "toggle_click_through": "Ctrl+Alt+End",
}

HOTKEY_LABELS: dict[str, str] = {
    "toggle_visibility": "Show / hide the overlay",
    "next_round": "Next round",
    "previous_round": "Previous round",
    "forward_10": "Forward 10 rounds",
    "back_10": "Back 10 rounds",
    "go_to_round": "Type a round number",
    "toggle_click_through": "Click-through on / off",
}


def config_dir() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / APP_ID


def default_settings_path() -> Path:
    return config_dir() / "settings.json"


def user_rounds_dir() -> Path:
    """Extra round sets the user adds; they replace bundled sets with the same id."""
    return config_dir() / "rounds"


@dataclass
class Settings:
    round_set: str = "default"
    current_round: int = 1
    upcoming: int = 5
    opacity: float = 0.92
    scale: float = 1.0
    position: list[int] | None = None
    click_through: bool = False
    global_hotkeys: bool = True
    hotkeys: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_HOTKEYS))
    auto_round: bool = False
    """Follow the round shown on screen (needs ``auto_region``)."""
    auto_region: list[int] | None = None
    """The game's round counter: ``[x, y, width, height]`` in screen coordinates."""
    auto_window_title: str = "BloonsTD6"
    """Read only while the active window has this title ("" reads always)."""

    @classmethod
    def from_dict(cls, raw: Any) -> "Settings":
        """Build settings from decoded JSON, keeping the default for any bad value."""
        s = cls()
        if not isinstance(raw, dict):
            return s

        def pick(name: str, check, convert=lambda v: v):
            if name not in raw:
                return
            value = raw[name]
            try:
                if check(value):
                    setattr(s, name, convert(value))
                    return
            except (TypeError, ValueError):
                pass
            log.warning("Ignoring invalid setting %s=%r", name, value)

        is_int = lambda v: isinstance(v, int) and not isinstance(v, bool)  # noqa: E731
        is_num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)  # noqa: E731
        pick("round_set", lambda v: isinstance(v, str) and v.strip() != "", str.strip)
        pick("current_round", lambda v: is_int(v) and v >= 1)
        pick("upcoming", is_int, lambda v: max(UPCOMING_MIN, min(UPCOMING_MAX, v)))
        pick("opacity", is_num, lambda v: max(OPACITY_MIN, min(OPACITY_MAX, float(v))))
        pick("scale", is_num, lambda v: max(SCALE_MIN, min(SCALE_MAX, float(v))))
        pick("position", lambda v: v is None or (isinstance(v, list) and len(v) == 2 and all(map(is_int, v))))
        pick("click_through", lambda v: isinstance(v, bool))
        pick("global_hotkeys", lambda v: isinstance(v, bool))
        pick("auto_round", lambda v: isinstance(v, bool))
        pick("auto_region", lambda v: v is None or (
            isinstance(v, list) and len(v) == 4 and all(map(is_int, v)) and v[2] >= 4 and v[3] >= 4))
        pick("auto_window_title", lambda v: isinstance(v, str), str.strip)
        if isinstance(raw.get("hotkeys"), dict):
            for action, seq in raw["hotkeys"].items():
                if action in DEFAULT_HOTKEYS and isinstance(seq, str):
                    s.hotkeys[action] = seq.strip()
                else:
                    log.warning("Ignoring unknown hotkey entry %r", action)
        return s

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def load_settings(path: Path) -> Settings:
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return Settings()
    except (OSError, ValueError) as exc:
        log.warning("Could not read settings from %s (%s); using defaults", path, exc)
        return Settings()
    return Settings.from_dict(raw)


def save_settings(settings: Settings, path: Path) -> None:
    """Write atomically, so a crash mid-write never leaves a broken file."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(settings.to_dict(), indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, path)
    except OSError as exc:
        log.warning("Could not save settings to %s: %s", path, exc)
