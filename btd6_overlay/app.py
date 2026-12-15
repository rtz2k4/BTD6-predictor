"""Command line entry point: loads data and settings, then runs the overlay."""

from __future__ import annotations

import argparse
import logging
import signal
import sys
from pathlib import Path

from . import APP_ID, APP_NAME, __version__
from .data import BUNDLED_DATA_DIR, RoundSet, discover_round_sets
from .settings import (
    UPCOMING_MAX,
    UPCOMING_MIN,
    default_settings_path,
    load_settings,
    save_settings,
    user_rounds_dir,
)

log = logging.getLogger(APP_ID)


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(
        prog="btd6_overlay",
        description="Always-on-top overlay listing the current and upcoming BTD6 rounds from local JSON data.",
    )
    ap.add_argument("--round", type=int, metavar="N", help="start at round N")
    ap.add_argument("--set", dest="round_set", metavar="ID", help="round set to use, e.g. default or abr")
    ap.add_argument("--upcoming", type=int, metavar="N", help=f"upcoming rounds to show ({UPCOMING_MIN}-{UPCOMING_MAX})")
    ap.add_argument("--data-dir", type=Path, action="append", default=[], metavar="DIR",
                    help="extra folder of round-set JSON files (may be repeated)")
    ap.add_argument("--settings", type=Path, metavar="FILE", help="settings file to use instead of the default")
    ap.add_argument("--no-global-hotkeys", action="store_true", help="do not register system-wide hotkeys")
    ap.add_argument("--reset-position", action="store_true", help="put the overlay back in the top-right corner")
    ap.add_argument("--print", dest="print_rounds", action="store_true",
                    help="print the current and upcoming rounds to the console and exit (no window)")
    ap.add_argument("--debug", action="store_true", help="verbose logging")
    ap.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return ap.parse_args(argv)


def data_dirs(extra: list[Path]) -> list[Path]:
    return [BUNDLED_DATA_DIR, user_rounds_dir(), *extra]


def print_rounds(rs: RoundSet, start: int, upcoming: int) -> None:
    from .widgets import format_cash

    print(f"{rs.name} round set ({rs.first_round}-{rs.last_round})")
    for number in range(start, min(rs.last_round, start + upcoming) + 1):
        rnd = rs.get(number)
        tag = ">" if number == start else " "
        print(f"{tag} Round {number}: {rnd.rbe:,} RBE, {rnd.duration:.1f}s, "
              f"{format_cash(rnd.cash)} + ${rnd.end_bonus}")
        for st in rnd.stacks:
            print(f"      {st.count:>5,} x {st.label}")
    if start + upcoming > rs.last_round:
        print(f"  (no data after round {rs.last_round})")


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.debug else logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    settings_path = args.settings or default_settings_path()
    settings = load_settings(settings_path)
    if args.round_set:
        settings.round_set = args.round_set
    if args.round is not None:
        settings.current_round = max(1, args.round)
    if args.upcoming is not None:
        settings.upcoming = max(UPCOMING_MIN, min(UPCOMING_MAX, args.upcoming))
    if args.reset_position:
        settings.position = None

    dirs = data_dirs(args.data_dir)
    round_sets, errors = discover_round_sets(dirs)
    known = [rs.id for rs in round_sets]
    if round_sets and settings.round_set not in known:
        log.warning("Unknown round set %r; using %r. Available: %s", settings.round_set, known[0], ", ".join(known))
        settings.round_set = known[0]

    if args.print_rounds:
        if not round_sets:
            print("No round sets found in: " + ", ".join(map(str, dirs)), file=sys.stderr)
            return 1
        rs = next((r for r in round_sets if r.id == settings.round_set), round_sets[0])
        print_rounds(rs, rs.clamp(settings.current_round), settings.upcoming)
        return 0

    return run_gui(settings, settings_path, round_sets, errors, args)


def run_gui(settings, settings_path: Path, round_sets: list[RoundSet], errors: list[str], args) -> int:
    from PySide6.QtCore import QLockFile, QTimer
    from PySide6.QtGui import QFont, QIcon, QPainter, QPixmap
    from PySide6.QtWidgets import QApplication, QMenu, QMessageBox, QSystemTrayIcon

    from .autoround import SUPPORTED as AUTO_SUPPORTED
    from .autoround import AutoRoundTracker, game_window_check
    from .bloons import BLOON_TYPES
    from .hotkeys import SUPPORTED as HOTKEYS_SUPPORTED
    from .hotkeys import GlobalHotkeys
    from .overlay import OverlayWindow
    from .widgets import paint_bloon_icon

    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setApplicationName(APP_NAME)
    app.setQuitOnLastWindowClosed(False)  # the overlay may be hidden with only the tray icon left
    if sys.platform == "win32":
        app.setFont(QFont("Segoe UI", 9))

    icon = QIcon()
    for size in (16, 24, 32, 48, 64):
        pm = QPixmap(size, size)
        pm.fill(0)
        p = QPainter(pm)
        paint_bloon_icon(p, _icon_rect(size), BLOON_TYPES["Red"])
        p.end()
        icon.addPixmap(pm)
    app.setWindowIcon(icon)

    # One overlay per settings file: a second copy would fight over the hotkeys and the file.
    settings_path.parent.mkdir(parents=True, exist_ok=True)
    lock = QLockFile(str(settings_path.with_suffix(".lock")))
    lock.setStaleLockTime(0)  # a lock left by a crashed run is detected by its dead process id
    if not lock.tryLock(200):
        QMessageBox.information(None, APP_NAME, "The overlay is already running.\n"
                                "Show it with its tray icon or the show/hide hotkey.")
        return 0

    if not round_sets:
        QMessageBox.critical(None, APP_NAME, "No round data found.\n\nLooked in:\n" + "\n".join(
            str(d) for d in data_dirs(args.data_dir)) + ("\n\nErrors:\n" + "\n".join(errors) if errors else ""))
        return 1

    def reload_sets():
        return discover_round_sets(data_dirs(args.data_dir))

    window = OverlayWindow(
        round_sets,
        settings,
        save=lambda s: save_settings(s, settings_path),
        reload_sets=reload_sets,
        user_rounds_dir=user_rounds_dir(),
        settings_path=settings_path,
    )

    # Tray icon: a way back when the overlay is hidden or click-through.
    tray = None
    if QSystemTrayIcon.isSystemTrayAvailable():
        tray = QSystemTrayIcon(icon, app)
        tray.setToolTip(APP_NAME)
        tray_menu = QMenu()

        def rebuild_tray_menu():
            tray_menu.clear()
            tray_menu.addAction("Hide overlay" if window.isVisible() else "Show overlay", window.toggle_visibility)
            ct = tray_menu.addAction("Click-through (ignore the mouse)")
            ct.setCheckable(True)
            ct.setChecked(settings.click_through)
            ct.triggered.connect(window.set_click_through)
            if window.auto_tracker is not None:
                auto = tray_menu.addAction("Automatic round (read the game's counter)")
                auto.setCheckable(True)
                auto.setChecked(window.auto_round_on)
                auto.triggered.connect(window.set_auto_round)
            tray_menu.addAction("Reset position", lambda: (window.show_overlay(), window.reset_position()))
            tray_menu.addAction("Shortcuts and help…", window.show_help)
            tray_menu.addSeparator()
            tray_menu.addAction("Quit", window.quit_requested.emit)

        tray_menu.aboutToShow.connect(rebuild_tray_menu)
        rebuild_tray_menu()
        tray.setContextMenu(tray_menu)
        tray.activated.connect(
            lambda reason: window.toggle_visibility() if reason == QSystemTrayIcon.ActivationReason.Trigger else None
        )
        tray.show()
        window.tray_available = True

    hotkeys = None
    if not settings.global_hotkeys:
        pass  # the help dialog reports them as switched off in the settings
    elif args.no_global_hotkeys:
        window.hotkey_errors = {a: "off (--no-global-hotkeys)" for a in settings.hotkeys}
    elif not HOTKEYS_SUPPORTED:
        log.info("Global hotkeys are only available on Windows; use the overlay's own shortcuts.")
        window.hotkey_errors = {a: "only available on Windows" for a in settings.hotkeys}
    else:
        hotkeys = GlobalHotkeys(app)
        window.hotkey_errors = hotkeys.register_all(settings.hotkeys)
        window.hotkeys_registered = set(hotkeys.registered)
        hotkeys.activated.connect(window.handle_action)
    window.refresh()  # the footer shows only hotkeys that are active

    # Optional: follow the round shown on screen (Windows text recognition).
    tracker = None
    if AUTO_SUPPORTED:
        tracker = AutoRoundTracker(
            game_active=lambda: game_window_check(settings.auto_window_title),
            covered_by=lambda: window.frameGeometry() if window.isVisible() else None,
            parent=app,
        )
        window.attach_auto_round(tracker)

    def quit_app():
        window.flush_settings()
        if tracker is not None:
            tracker.close()
        if hotkeys is not None:
            hotkeys.close()
        if tray is not None:
            tray.hide()
        app.quit()

    window.quit_requested.connect(quit_app)

    if settings.click_through and not window.has_way_back("toggle_click_through"):
        window.set_click_through(False)  # never start locked with no way to unlock

    window.place_initially()
    if window.auto_round_on:
        window.move_off_round_counter()
    window.show()
    window.raise_()

    if errors:
        QMessageBox.warning(window, APP_NAME, "Some round-set files were skipped:\n\n" + "\n".join(errors))

    # Let Ctrl+C in the terminal stop the app: Python only sees signals between Qt events.
    signal.signal(signal.SIGINT, lambda *_: quit_app())
    keepalive = QTimer()
    keepalive.timeout.connect(lambda: None)
    keepalive.start(250)

    code = app.exec()
    window.flush_settings()
    if tracker is not None:
        tracker.close()
    if hotkeys is not None:
        hotkeys.close()
    return code


def _icon_rect(size: int):
    from PySide6.QtCore import QRectF

    m = size * 0.1
    h = size - 2 * m
    w = h * 0.86
    return QRectF((size - w) / 2, m, w, h)
