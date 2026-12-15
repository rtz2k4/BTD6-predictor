"""The overlay window: a small frameless, always-on-top panel listing rounds."""

from __future__ import annotations

import html
import logging
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QPoint, QRect, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QColor,
    QCursor,
    QDesktopServices,
    QGuiApplication,
    QPainter,
    QPen,
)
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLayout,
    QMenu,
    QMessageBox,
    QSpinBox,
    QTextBrowser,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from . import APP_NAME, winutil
from .autoround import AutoRoundTracker, capture_region
from .autoround_ui import AutoRoundSetupDialog, RegionPicker
from .data import RoundSet
from .settings import (
    HOTKEY_LABELS,
    OPACITY_MAX,
    OPACITY_MIN,
    SCALE_MAX,
    SCALE_MIN,
    UPCOMING_MAX,
    UPCOMING_MIN,
    Settings,
)
from .widgets import BADGES, RoundCard

log = logging.getLogger(__name__)

BASE_WIDTH = 372
BACKGROUND = QColor(14, 18, 25, 232)
BORDER = QColor(255, 255, 255, 34)
SIZES = (("Small", 0.85), ("Normal", 1.0), ("Large", 1.2), ("Extra large", 1.4))

LOCAL_KEYS = (
    ("→ / ↓  ·  ← / ↑", "Next / previous round"),
    ("PgDn / PgUp", "Forward / back 10 rounds"),
    ("Home / End", "First / last round of the set"),
    ("0–9, then Enter", "Jump to a round (Esc cancels)"),
    ("+ / −", "Show more / fewer upcoming rounds (5–10)"),
    ("[ / ]", "Less / more opacity"),
    ("Ctrl + / Ctrl − / Ctrl 0", "Bigger / smaller / normal size"),
    ("S", "Next round set (Default, ABR, …)"),
    ("A", "Automatic round on / off"),
    ("T", "Click-through on / off"),
    ("H", "Hide the overlay"),
    ("F1", "This help"),
    ("Ctrl+Q", "Quit"),
)
MOUSE_ACTIONS = (
    ("Drag", "Move the overlay"),
    ("Mouse wheel", "Change round (Ctrl + wheel: opacity)"),
    ("Double-click a round", "Make it the current round"),
    ("Right-click", "Menu: round set, upcoming count, opacity, size, …"),
    ("Hover a bloon", "RBE and spawn timings of that group"),
)


class RoundSpinBox(QSpinBox):
    """Round number entry. Applies on Enter; Esc reverts. Leaves the wheel to the window."""

    committed = Signal()
    cancelled = Signal()

    def wheelEvent(self, e):  # noqa: N802 (Qt API)
        e.ignore()

    def keyPressEvent(self, e):  # noqa: N802 (Qt API)
        if e.key() == Qt.Key.Key_Escape:
            self.lineEdit().setText(str(self.value()))
            self.cancelled.emit()
            return
        super().keyPressEvent(e)
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.committed.emit()


class OverlayWindow(QWidget):
    quit_requested = Signal()
    click_through_changed = Signal(bool)
    visibility_changed = Signal(bool)

    def __init__(
        self,
        round_sets: list[RoundSet],
        settings: Settings,
        *,
        save: Callable[[Settings], None] = lambda s: None,
        reload_sets: Callable[[], tuple[list[RoundSet], list[str]]] | None = None,
        user_rounds_dir: Path | None = None,
        settings_path: Path | None = None,
    ):
        super().__init__()
        if not round_sets:
            raise ValueError("at least one round set is required")
        self.round_sets = list(round_sets)
        self.settings = settings
        self._save = save
        self._reload_sets = reload_sets
        self._user_rounds_dir = user_rounds_dir
        self._settings_path = settings_path
        self.hotkey_errors: dict[str, str] = {}
        self.hotkeys_registered: set[str] = set()
        self.tray_available = False
        self._drag_offset: QPoint | None = None
        self._wheel_accum = 0
        self._return_focus_to: int | None = None
        self._help: QDialog | None = None
        self.auto_tracker: AutoRoundTracker | None = None
        self._picker: RegionPicker | None = None

        self._save_timer = QTimer(self, singleShot=True, interval=400)
        self._save_timer.timeout.connect(lambda: self._save(self.settings))

        if self.current_set.id != settings.round_set:
            settings.round_set = self.current_set.id
        self._build_ui()
        self._apply_window_flags()
        self._apply_style()
        self.setWindowOpacity(settings.opacity)
        self.refresh()

    # -- state ----------------------------------------------------------------

    @property
    def current_set(self) -> RoundSet:
        for rs in self.round_sets:
            if rs.id == self.settings.round_set:
                return rs
        return self.round_sets[0]

    @property
    def current_round(self) -> int:
        return self.settings.current_round

    def set_round(self, number: int) -> None:
        number = self.current_set.clamp(int(number))
        if number != self.settings.current_round:
            self.settings.current_round = number
        self.refresh()

    def step(self, delta: int) -> None:
        self.set_round(self.settings.current_round + delta)

    def set_round_set(self, set_id: str) -> None:
        if any(rs.id == set_id for rs in self.round_sets):
            self.settings.round_set = set_id
            self.refresh()

    def cycle_round_set(self) -> None:
        ids = [rs.id for rs in self.round_sets]
        i = ids.index(self.current_set.id)
        self.set_round_set(ids[(i + 1) % len(ids)])

    def set_upcoming(self, count: int) -> None:
        self.settings.upcoming = max(UPCOMING_MIN, min(UPCOMING_MAX, int(count)))
        self.refresh()

    def set_opacity(self, value: float) -> None:
        self.settings.opacity = round(max(OPACITY_MIN, min(OPACITY_MAX, value)), 2)
        self.setWindowOpacity(self.settings.opacity)
        self._schedule_save()

    def set_scale(self, value: float) -> None:
        self.settings.scale = round(max(SCALE_MIN, min(SCALE_MAX, value)), 2)
        self._apply_style()
        self.refresh()

    def replace_round_sets(self, round_sets: list[RoundSet]) -> None:
        if round_sets:
            self.round_sets = list(round_sets)
            self.settings.round_set = self.current_set.id
            self.refresh()

    # -- building -------------------------------------------------------------

    def _build_ui(self) -> None:
        self.setWindowTitle(APP_NAME)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_MacAlwaysShowToolWindow)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        root = QVBoxLayout(self)
        root.setSizeConstraint(QLayout.SizeConstraint.SetFixedSize)  # window follows its content
        self._root = root

        header = QHBoxLayout()
        header.setSpacing(2)
        self.title = QLabel()
        self.title.setObjectName("title")
        self.auto_label = QLabel("AUTO")
        self.auto_label.setObjectName("auto")
        self.auto_label.hide()
        self.lock_label = QLabel("CLICK-THROUGH")
        self.lock_label.setObjectName("lock")
        self.lock_label.setToolTip("The overlay ignores the mouse. Use the hotkey or the tray menu to unlock it.")
        self.prev_btn = self._tool_button("‹", "Previous round (← or mouse wheel up)", lambda: self.step(-1))
        self.round_box = RoundSpinBox()
        self.round_box.setObjectName("roundBox")
        self.round_box.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self.round_box.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.round_box.setKeyboardTracking(False)
        self.round_box.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.round_box.setToolTip("Current round: click and type a number, then Enter")
        self.round_box.valueChanged.connect(self.set_round)
        self.round_box.committed.connect(self._finish_round_entry)
        self.round_box.cancelled.connect(self._finish_round_entry)
        self.next_btn = self._tool_button("›", "Next round (→ or mouse wheel down)", lambda: self.step(1))
        self.menu_btn = self._tool_button("≡", "Menu", lambda: self._show_menu(self.menu_btn.mapToGlobal(
            QPoint(0, self.menu_btn.height()))))
        self.hide_btn = self._tool_button("–", "Hide (show again with the hotkey or tray icon)", self.hide_overlay)
        self.close_btn = self._tool_button("×", "Quit", self.quit_requested.emit)
        header.addWidget(self.title)
        header.addWidget(self.auto_label)
        header.addWidget(self.lock_label)
        header.addStretch(1)
        for w in (self.prev_btn, self.round_box, self.next_btn):
            header.addWidget(w)
        header.addSpacing(6)
        for w in (self.menu_btn, self.hide_btn, self.close_btn):
            header.addWidget(w)
        root.addLayout(header)

        self.current_card = RoundCard(emphasized=True)
        root.addWidget(self.current_card)

        self.next_label = QLabel("NEXT ROUNDS")
        self.next_label.setObjectName("section")
        root.addWidget(self.next_label)

        self.upcoming_cards: list[RoundCard] = []
        for _ in range(UPCOMING_MAX):
            card = RoundCard()
            card.activated.connect(self.set_round)
            self.upcoming_cards.append(card)
            root.addWidget(card)

        self.end_label = QLabel()
        self.end_label.setObjectName("note")
        self.end_label.setWordWrap(True)
        root.addWidget(self.end_label)

        self.footer = QLabel()
        self.footer.setObjectName("footer")
        self.footer.setWordWrap(True)
        root.addWidget(self.footer)

    def _tool_button(self, text: str, tip: str, slot) -> QToolButton:
        b = QToolButton()
        b.setText(text)
        b.setToolTip(tip)
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.clicked.connect(slot)
        return b

    def _apply_window_flags(self) -> None:
        flags = Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool
        if self.settings.click_through:
            flags |= Qt.WindowType.WindowTransparentForInput
        self.setWindowFlags(flags)
        self.lock_label.setVisible(self.settings.click_through)

    def _apply_style(self) -> None:
        s = self.settings.scale
        m = round(8 * s)
        self._root.setContentsMargins(m, round(6 * s), m, m)
        self._root.setSpacing(round(4 * s))
        pt = lambda v: f"{v * s:.1f}pt"  # noqa: E731
        self.setStyleSheet(f"""
            QLabel {{ color: #e8edf3; font-size: {pt(9)}; }}
            QLabel#title {{ color: #93a1b0; font-size: {pt(8.5)}; font-weight: 600; }}
            QLabel#lock {{ color: #1b1b1b; background: #d4a72c; border-radius: 3px;
                          font-size: {pt(7)}; font-weight: 700; padding: 0 4px; }}
            QLabel#auto {{ color: white; background: #455a64; border-radius: 3px;
                          font-size: {pt(7)}; font-weight: 700; padding: 0 4px; }}
            QLabel#auto[state="ok"] {{ background: #2e7d32; }}
            QLabel#auto[state="searching"], QLabel#auto[state="covered"] {{ background: #b26a00; }}
            QLabel#auto[state="error"] {{ background: #c62828; }}
            QLabel#section {{ color: #93a1b0; font-size: {pt(7.5)}; font-weight: 600; padding-top: {round(2 * s)}px; }}
            QLabel#note {{ color: #c9a227; font-size: {pt(8)}; }}
            QLabel#footer {{ color: #6f7d8c; font-size: {pt(7.5)}; }}
            QToolButton {{ color: #cfd8dc; background: transparent; border: none; border-radius: 4px;
                          font-size: {pt(12)}; padding: 0 {round(5 * s)}px; }}
            QToolButton:hover {{ background: rgba(255, 255, 255, 0.14); color: white; }}
            QToolButton:disabled {{ color: #4a5561; }}
            QSpinBox#roundBox {{ color: white; background: rgba(0, 0, 0, 0.35);
                                border: 1px solid rgba(255, 255, 255, 0.18); border-radius: 4px;
                                font-size: {pt(10)}; font-weight: 700; padding: 0 2px;
                                selection-background-color: #2f6fa3; }}
            QSpinBox#roundBox:focus {{ border-color: #4fc3f7; }}
            QMenu {{ background: #1d232d; color: #e8edf3; border: 1px solid #39424e; padding: 4px; }}
            QMenu::item {{ padding: 4px 18px 4px 22px; border-radius: 3px; }}
            QMenu::item:selected {{ background: #2f5f8a; }}
            QMenu::item:disabled {{ color: #6f7d8c; }}
            QMenu::separator {{ height: 1px; background: #39424e; margin: 4px 6px; }}
            QToolTip {{ color: #e8edf3; background: #1d232d; border: 1px solid #39424e; padding: 4px; }}
        """)
        fm = self.round_box.fontMetrics()
        self.round_box.setFixedWidth(round(fm.horizontalAdvance("8888") * 1.25 * s + 12 * s))

    def _content_width(self) -> int:
        m = self._root.contentsMargins()
        return round(BASE_WIDTH * self.settings.scale) - m.left() - m.right()

    # -- refresh ----------------------------------------------------------------

    def refresh(self) -> None:
        rs = self.current_set
        s = self.settings
        s.current_round = rs.clamp(s.current_round)
        n = s.current_round
        width = self._content_width()

        self.title.setText(f"BTD6 · {html.escape(rs.name)}")
        self.title.setToolTip(rs.description or rs.name)
        self.round_box.blockSignals(True)
        self.round_box.setRange(rs.first_round, rs.last_round)
        self.round_box.setValue(n)
        self.round_box.blockSignals(False)
        self.prev_btn.setEnabled(n > rs.first_round)
        self.next_btn.setEnabled(n < rs.last_round)

        self.current_card.set_round(rs.get(n), width, s.scale)
        shown = 0
        for i, card in enumerate(self.upcoming_cards):
            rnd = rs.get(n + 1 + i) if i < s.upcoming else None
            if rnd is not None:
                card.set_round(rnd, width, s.scale)
                shown += 1
            card.setVisible(rnd is not None)
        self.next_label.setVisible(shown > 0)

        if n + s.upcoming > rs.last_round:
            note = f"No round data after round {rs.last_round} in this set."
            if rs.last_round >= 140:
                note += " Freeplay rounds past 140 are randomly generated."
            self.end_label.setText(note)
            self.end_label.setFixedWidth(width)
            self.end_label.show()
        else:
            self.end_label.hide()

        self.footer.setText(self._footer_text())
        self.footer.setFixedWidth(width)
        self._schedule_save()

    def _footer_text(self) -> str:
        hk = self.settings.hotkeys
        if self.settings.global_hotkeys and {"previous_round", "next_round"} <= self.hotkeys_registered:
            parts = [f"{hk['previous_round']} / {hk['next_round'].split('+')[-1]}: round"]
            if "toggle_visibility" in self.hotkeys_registered:
                parts.append(f"{hk['toggle_visibility']}: hide")
            parts.append("F1: help")
            return "  ·  ".join(parts)
        return "←/→: round  ·  wheel: round  ·  right-click: menu  ·  F1: help"

    def _schedule_save(self) -> None:
        self._save_timer.start()

    def flush_settings(self) -> None:
        self._save_timer.stop()
        self._save(self.settings)

    # -- visibility, click-through, position ------------------------------------

    def has_way_back(self, action: str) -> bool:
        """True if the user can undo hiding / click-through without the mouse on the overlay."""
        return self.tray_available or action in self.hotkeys_registered

    def show_overlay(self) -> None:
        if not self.isVisible():
            self.show()
            self.visibility_changed.emit(True)
        self.raise_()

    def hide_overlay(self) -> None:
        if not self.has_way_back("toggle_visibility"):
            QMessageBox.information(
                self, APP_NAME,
                "There is no tray icon and no show/hide hotkey, so the overlay could not be shown again.\n"
                "Use the menu's Quit instead, or set a toggle_visibility hotkey in the settings file.",
            )
            return
        if self.isVisible():
            self.hide()
            self.visibility_changed.emit(False)

    def toggle_visibility(self) -> None:
        if self.isVisible():
            self.hide_overlay()
        else:
            self.show_overlay()

    def set_click_through(self, on: bool) -> None:
        if on and not self.has_way_back("toggle_click_through"):
            QMessageBox.information(
                self, APP_NAME,
                "Click-through needs the tray icon or the click-through hotkey to switch it off again, "
                "and neither is available.",
            )
            return
        if on == self.settings.click_through:
            return
        self.settings.click_through = on
        was_visible = self.isVisible()
        pos = self.pos()
        self._apply_window_flags()  # changing flags hides the window
        self.move(pos)
        if was_visible:
            self.show()
        self.click_through_changed.emit(on)
        self._schedule_save()

    def toggle_click_through(self) -> None:
        self.set_click_through(not self.settings.click_through)

    def place_initially(self) -> None:
        """Move to the saved position, or to the top-right corner if that is off-screen."""
        self.adjustSize()
        pos = self.settings.position
        if pos is not None:
            rect = QRect(QPoint(*pos), self.size())
            for screen in QGuiApplication.screens():
                visible = screen.availableGeometry().intersected(rect)
                if visible.width() >= 80 and visible.height() >= 40:
                    self.move(*pos)
                    return
        self.reset_position()

    def reset_position(self) -> None:
        screen = QGuiApplication.primaryScreen()
        area = screen.availableGeometry() if screen else QRect(0, 0, 1280, 720)
        margin = 24
        self.move(area.right() - self.width() - margin, area.top() + margin)

    def _keep_on_screen(self) -> None:
        if self._drag_offset is not None or not self.isVisible():
            return
        screen = self.screen()
        if screen is None:
            return
        area = screen.availableGeometry()
        geo = self.frameGeometry()
        dy = area.bottom() - geo.bottom()
        if dy < 0:
            self.move(geo.left(), max(area.top(), geo.top() + dy))

    def moveEvent(self, e):  # noqa: N802 (Qt API)
        super().moveEvent(e)
        if self.isVisible():
            self.settings.position = [self.x(), self.y()]
            self._schedule_save()

    def resizeEvent(self, e):  # noqa: N802 (Qt API)
        super().resizeEvent(e)
        QTimer.singleShot(0, self, self._keep_on_screen)

    # -- automatic round from the screen ----------------------------------------------

    def attach_auto_round(self, tracker: AutoRoundTracker) -> None:
        """Connect the screen reader; it starts now if it was on when the app last closed."""
        self.auto_tracker = tracker
        tracker.round_detected.connect(self._on_auto_round)
        tracker.status_changed.connect(lambda *_: self._update_auto_label())
        if self.settings.auto_round and self.settings.auto_region:
            tracker.start(QRect(*self.settings.auto_region))
        else:
            self.settings.auto_round = False
        self._update_auto_label()

    @property
    def auto_round_on(self) -> bool:
        return self.auto_tracker is not None and self.auto_tracker.running

    def set_auto_round(self, on: bool) -> None:
        if self.auto_tracker is None:
            return
        if on and not self.settings.auto_region:
            self.mark_round_counter()  # turns it on once an area is chosen
            return
        self.settings.auto_round = on
        if on:
            self.auto_tracker.start(QRect(*self.settings.auto_region))
            self.move_off_round_counter()
        else:
            self.auto_tracker.stop()
        self._update_auto_label()
        self._schedule_save()

    def toggle_auto_round(self) -> None:
        self.set_auto_round(not self.auto_round_on)

    def mark_round_counter(self) -> None:
        """Let the user drag a box around the game's round counter."""
        if self.auto_tracker is None or self._picker is not None:
            return
        was_visible = self.isVisible()
        self.hide()  # out of the way of the picker and of the capture
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        picker = RegionPicker(screen)
        picker.picked.connect(lambda rect: QTimer.singleShot(150, self, lambda: self._region_picked(rect, was_visible)))
        picker.cancelled.connect(lambda: self._after_picker(was_visible))
        self._picker = picker
        picker.show()
        picker.raise_()
        picker.activateWindow()

    def _after_picker(self, was_visible: bool) -> None:
        self._picker = None
        if was_visible:
            self.show()
            self.raise_()

    def _region_picked(self, rect: QRect, was_visible: bool) -> None:
        image = capture_region(rect)  # taken while the overlay is still hidden
        self._after_picker(was_visible)
        dialog = AutoRoundSetupDialog(self, self.auto_tracker, image)
        code = dialog.exec()
        dialog.deleteLater()
        if code == QDialog.DialogCode.Accepted:
            self.settings.auto_region = [rect.x(), rect.y(), rect.width(), rect.height()]
            self.set_auto_round(True)
            if dialog.value is not None:
                self.set_round(dialog.value)
        elif code == AutoRoundSetupDialog.MARK_AGAIN:
            QTimer.singleShot(0, self, self.mark_round_counter)

    def move_off_round_counter(self) -> None:
        """Keep the overlay off the round counter, or it would hide the numbers it reads."""
        if not self.settings.auto_region:
            return
        region = QRect(*self.settings.auto_region)
        if not self.frameGeometry().intersects(region):
            return
        screen = QGuiApplication.screenAt(region.center()) or QGuiApplication.primaryScreen()
        area = screen.availableGeometry()
        gap = 12
        x = max(area.left(), min(region.right() - self.width(), area.right() - self.width()))
        y = region.bottom() + gap  # below the counter, right edges lined up
        if y + self.height() > area.bottom():
            y = region.top() - gap - self.height()  # or above it
        if y < area.top():  # no room above or below: beside it
            y = max(area.top(), region.top())
            x = region.left() - gap - self.width()
            if x < area.left():
                x = region.right() + gap
        self.move(x, y)

    def _on_auto_round(self, number: int) -> None:
        self.set_round(number)
        self._update_auto_label()

    def _update_auto_label(self) -> None:
        tracker = self.auto_tracker
        if tracker is None or not tracker.running:
            self.auto_label.hide()
            return
        state = tracker.state
        game_round = tracker.game_round
        text = {"ok": f"AUTO {game_round}" if game_round else "AUTO", "searching": "AUTO ?",
                "error": "AUTO !"}.get(state, "AUTO")
        self.auto_label.setText(text)
        self.auto_label.setToolTip(self.auto_status_text())
        self.auto_label.setProperty("state", state)
        self.auto_label.style().unpolish(self.auto_label)
        self.auto_label.style().polish(self.auto_label)
        self.auto_label.show()

    def auto_status_text(self) -> str:
        tracker = self.auto_tracker
        if tracker is None:
            return "Automatic round is only available on Windows."
        if not tracker.running:
            if tracker.state == "error":
                return tracker.detail
            return "Off" if self.settings.auto_region else "Off: mark the round counter first"
        detail = tracker.detail or "Starting…"
        if tracker.game_round is not None and tracker.state != "ok":
            detail += f" Last round read: {tracker.game_round}."
        return detail

    # -- painting & mouse -------------------------------------------------------

    def paintEvent(self, e):  # noqa: N802 (Qt API)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        radius = 10 * self.settings.scale
        p.setPen(QPen(BORDER, 1))
        p.setBrush(BACKGROUND)
        p.drawRoundedRect(self.rect().adjusted(0, 0, -1, -1), radius, radius)

    def mousePressEvent(self, e):  # noqa: N802 (Qt API)
        if e.button() == Qt.MouseButton.LeftButton:
            handle = self.windowHandle()
            if handle is not None and handle.startSystemMove():
                e.accept()
                return
            self._drag_offset = e.globalPosition().toPoint() - self.frameGeometry().topLeft()
            e.accept()
            return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):  # noqa: N802 (Qt API)
        if self._drag_offset is not None and e.buttons() & Qt.MouseButton.LeftButton:
            self.move(e.globalPosition().toPoint() - self._drag_offset)
            e.accept()
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):  # noqa: N802 (Qt API)
        if self._drag_offset is not None:
            self._drag_offset = None
            self._keep_on_screen()
        super().mouseReleaseEvent(e)

    def wheelEvent(self, e):  # noqa: N802 (Qt API)
        self._wheel_accum += e.angleDelta().y()
        steps = int(self._wheel_accum / 120)
        if steps:
            self._wheel_accum -= steps * 120
            if e.modifiers() & Qt.KeyboardModifier.ControlModifier:
                self.set_opacity(self.settings.opacity + 0.05 * steps)
            else:
                self.step(-steps)  # wheel down = later rounds
        e.accept()

    def contextMenuEvent(self, e):  # noqa: N802 (Qt API)
        self._show_menu(e.globalPos())

    def closeEvent(self, e):  # noqa: N802 (Qt API)
        # Alt+F4 and friends: quit rather than leave an invisible app running.
        self.quit_requested.emit()
        super().closeEvent(e)

    # -- keyboard -----------------------------------------------------------------

    def keyPressEvent(self, e):  # noqa: N802 (Qt API)
        key, text = e.key(), e.text()
        ctrl = bool(e.modifiers() & Qt.KeyboardModifier.ControlModifier)
        K = Qt.Key
        if ctrl and key in (K.Key_Equal, K.Key_Plus):
            self.set_scale(self.settings.scale + 0.1)
        elif ctrl and key == K.Key_Minus:
            self.set_scale(self.settings.scale - 0.1)
        elif ctrl and key == K.Key_0:
            self.set_scale(1.0)
        elif ctrl and key == K.Key_Q:
            self.quit_requested.emit()
        elif key in (K.Key_Right, K.Key_Down):
            self.step(1)
        elif key in (K.Key_Left, K.Key_Up):
            self.step(-1)
        elif key == K.Key_PageDown:
            self.step(10)
        elif key == K.Key_PageUp:
            self.step(-10)
        elif key == K.Key_Home:
            self.set_round(self.current_set.first_round)
        elif key == K.Key_End:
            self.set_round(self.current_set.last_round)
        elif text.isdigit() and not ctrl:
            self.begin_round_entry(text)
        elif key in (K.Key_Plus, K.Key_Equal):
            self.set_upcoming(self.settings.upcoming + 1)
        elif key in (K.Key_Minus, K.Key_Underscore):
            self.set_upcoming(self.settings.upcoming - 1)
        elif key == K.Key_BracketRight:
            self.set_opacity(self.settings.opacity + 0.05)
        elif key == K.Key_BracketLeft:
            self.set_opacity(self.settings.opacity - 0.05)
        elif key == K.Key_S:
            self.cycle_round_set()
        elif key == K.Key_A:
            self.toggle_auto_round()
        elif key == K.Key_T:
            self.toggle_click_through()
        elif key == K.Key_H:
            self.hide_overlay()
        elif key == K.Key_F1 or text == "?":
            self.show_help()
        elif key == K.Key_Escape:
            self._finish_round_entry()
        else:
            super().keyPressEvent(e)
            return
        e.accept()

    def begin_round_entry(self, initial: str | None = None, *, from_hotkey: bool = False) -> None:
        """Focus the round box so the user can type a round number."""
        if from_hotkey:
            fg = winutil.foreground_window()
            self._return_focus_to = fg if fg and fg != int(self.winId()) else None
        if self.settings.click_through:
            self.set_click_through(False)
        self.show_overlay()
        self.activateWindow()
        self.round_box.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.round_box.selectAll()
        if initial:
            self.round_box.lineEdit().insert(initial)

    def _finish_round_entry(self) -> None:
        self.setFocus(Qt.FocusReason.OtherFocusReason)
        hwnd, self._return_focus_to = self._return_focus_to, None
        if hwnd:
            winutil.restore_foreground(hwnd)

    # -- actions from hotkeys and the tray ------------------------------------------

    def handle_action(self, action: str) -> None:
        navigation = {
            "next_round": lambda: self.step(1),
            "previous_round": lambda: self.step(-1),
            "forward_10": lambda: self.step(10),
            "back_10": lambda: self.step(-10),
        }
        if action in navigation:
            navigation[action]()
            self.show_overlay()  # changing round while hidden brings the overlay back
        elif action == "toggle_visibility":
            self.toggle_visibility()
        elif action == "toggle_click_through":
            self.toggle_click_through()
        elif action == "go_to_round":
            self.begin_round_entry(from_hotkey=True)
        else:
            log.warning("Unknown action %r", action)

    # -- menu ---------------------------------------------------------------------

    def build_menu(self, parent: QWidget | None = None) -> QMenu:
        menu = QMenu(parent or self)
        menu.addAction("Go to round…", lambda: self.begin_round_entry())

        auto = menu.addMenu("Automatic round")
        follow = auto.addAction("Follow the game's round counter")
        follow.setCheckable(True)
        follow.setChecked(self.auto_round_on)
        follow.triggered.connect(self.set_auto_round)
        mark = auto.addAction("Mark the round counter…", self.mark_round_counter)
        status = auto.addAction(self.auto_status_text())
        status.setEnabled(False)
        if self.auto_tracker is None:
            follow.setEnabled(False)
            mark.setEnabled(False)

        sets = menu.addMenu("Round set")
        group = QActionGroup(sets)
        for rs in self.round_sets:
            a = QAction(f"{rs.name}  ({rs.first_round}–{rs.last_round})", sets, checkable=True)
            a.setChecked(rs.id == self.current_set.id)
            a.setToolTip(rs.description)
            a.triggered.connect(lambda _=False, i=rs.id: self.set_round_set(i))
            group.addAction(a)
            sets.addAction(a)

        upcoming = menu.addMenu("Upcoming rounds")
        group = QActionGroup(upcoming)
        for n in range(UPCOMING_MIN, UPCOMING_MAX + 1):
            a = QAction(str(n), upcoming, checkable=True)
            a.setChecked(n == self.settings.upcoming)
            a.triggered.connect(lambda _=False, v=n: self.set_upcoming(v))
            group.addAction(a)
            upcoming.addAction(a)

        opacity = menu.addMenu("Opacity")
        group = QActionGroup(opacity)
        for pct in range(40, 101, 10):
            a = QAction(f"{pct}%", opacity, checkable=True)
            a.setChecked(abs(self.settings.opacity * 100 - pct) < 5)
            a.triggered.connect(lambda _=False, v=pct / 100: self.set_opacity(v))
            group.addAction(a)
            opacity.addAction(a)

        size = menu.addMenu("Size")
        group = QActionGroup(size)
        for label, value in SIZES:
            a = QAction(label, size, checkable=True)
            a.setChecked(abs(self.settings.scale - value) < 0.05)
            a.triggered.connect(lambda _=False, v=value: self.set_scale(v))
            group.addAction(a)
            size.addAction(a)

        menu.addSeparator()
        ct = menu.addAction("Click-through (ignore the mouse)")
        ct.setCheckable(True)
        ct.setChecked(self.settings.click_through)
        ct.triggered.connect(self.set_click_through)
        menu.addAction("Reset position", self.reset_position)
        menu.addSeparator()
        if self._reload_sets is not None:
            menu.addAction("Reload round data", self.reload_round_sets)
        if self._user_rounds_dir is not None:
            menu.addAction("Open folder for extra round sets", self.open_user_rounds_dir)
        menu.addAction("Shortcuts and help…", self.show_help)
        menu.addSeparator()
        menu.addAction("Hide overlay", self.hide_overlay)
        menu.addAction("Quit", self.quit_requested.emit)
        return menu

    def _show_menu(self, global_pos: QPoint) -> None:
        menu = self.build_menu()
        menu.exec(global_pos)
        menu.deleteLater()

    def reload_round_sets(self) -> None:
        if self._reload_sets is None:
            return
        sets, errors = self._reload_sets()
        if sets:
            self.replace_round_sets(sets)
        if errors or not sets:
            QMessageBox.warning(
                self, APP_NAME,
                ("Some round-set files were skipped:\n\n" + "\n".join(errors)) if sets
                else "No round set could be loaded; keeping the current data.",
            )

    def open_user_rounds_dir(self) -> None:
        if self._user_rounds_dir is None:
            return
        self._user_rounds_dir.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._user_rounds_dir)))

    # -- help ---------------------------------------------------------------------

    def help_html(self) -> str:
        rows = []
        for action, label in HOTKEY_LABELS.items():
            seq = self.settings.hotkeys.get(action, "")
            if not self.settings.global_hotkeys:
                status = "<span style='color:#93a1b0'>global hotkeys off</span>"
            elif not seq:
                status = "<span style='color:#93a1b0'>disabled</span>"
            elif action in self.hotkeys_registered:
                status = "<span style='color:#66bb6a'>active</span>"
            else:
                status = f"<span style='color:#ef5350'>{html.escape(self.hotkey_errors.get(action, 'not active'))}</span>"
            rows.append(f"<tr><td nowrap><b>{html.escape(seq or '—')}</b></td><td>{label}</td><td>{status}</td></tr>")

        def table(items):
            return "".join(f"<tr><td nowrap><b>{html.escape(k)}</b></td><td>{html.escape(v)}</td></tr>" for k, v in items)

        badges = "".join(
            f"<tr><td nowrap><span style='background:{bg.name()}; color:{fg.name()}'>&nbsp;<b>{letter}</b>&nbsp;</span>"
            f"</td><td>{html.escape(tip)}</td></tr>"
            for letter, bg, fg, tip in BADGES.values()
        )
        rs = self.current_set
        src = rs.source or {}
        source = html.escape(src.get("title") or src.get("url") or "unknown")
        if src.get("url"):
            source = f"<a style='color:#4fc3f7' href='{html.escape(src['url'])}'>{source}</a>"
        lic = html.escape(src.get("license", ""))
        settings_line = (
            f"<p>Settings file: <code>{html.escape(str(self._settings_path))}</code><br>"
            "Hotkeys can be changed there; an empty string disables one.</p>"
            if self._settings_path else ""
        )
        cell = "cellspacing='0' cellpadding='3'"
        return f"""
            <h3>Global hotkeys <span style='font-weight:normal; color:#93a1b0'>(work while the game has focus)</span></h3>
            <table {cell}>{''.join(rows)}</table>
            <h3>When the overlay has focus</h3><table {cell}>{table(LOCAL_KEYS)}</table>
            <h3>Mouse</h3><table {cell}>{table(MOUSE_ACTIONS)}</table>
            <h3>Bloon badges</h3><table {cell}>{badges}</table>
            <p>RBE counts every hit needed to pop a round, children included. From round 81
            bloons use the game's freeplay rules (Super Ceramics, tougher MOAB-class bloons).
            Cash is the base amount before mode and difficulty changes.</p>
            <h3>Automatic round</h3>
            <p>Right-click → <i>Automatic round</i> → <i>Mark the round counter…</i>, then drag a box
            around the game's counter (for example 63/100). While BTD6 is the active window the
            overlay reads that box about twice a second with the text recognition built into
            Windows and moves to the round shown. The picture is never saved or sent anywhere,
            and the game itself is not touched. You can still change the round by hand: it moves
            again when the game's round changes.<br>
            <b>AUTO 63</b> green: reading · <b>AUTO ?</b> orange: no number readable, or the overlay
            covers the counter · grey: paused while another window is active.<br>
            Status: {html.escape(self.auto_status_text())}</p>
            <h3>Data</h3>
            <p>Round set <b>{html.escape(rs.name)}</b>: {source}{(' — ' + lic) if lic else ''}.
            Without automatic round, set the round yourself; the round set (Default or ABR)
            is always your choice.</p>
            {settings_line}
        """

    def show_help(self) -> None:
        if self._help is None:
            dlg = QDialog(self, Qt.WindowType.Dialog | Qt.WindowType.WindowStaysOnTopHint)
            dlg.setWindowTitle(f"{APP_NAME}: shortcuts and help")
            dlg.setStyleSheet(
                "QDialog { background: #161b22; }"
                " QTextBrowser { background: #161b22; color: #e8edf3; border: none; font-size: 9pt; }"
            )
            browser = QTextBrowser()
            browser.setObjectName("helpText")
            browser.setOpenExternalLinks(True)
            browser.document().setDefaultStyleSheet("h3 { color: #4fc3f7; } code { color: #c9d1d9; }")
            lay = QVBoxLayout(dlg)
            lay.setContentsMargins(12, 8, 4, 8)
            lay.addWidget(browser)
            dlg.resize(600, 700)
            self._help = dlg
        self._help.findChild(QTextBrowser, "helpText").setHtml(self.help_html())
        self._help.show()
        self._help.raise_()
        self._help.activateWindow()
