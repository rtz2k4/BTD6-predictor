"""Setting up automatic round reading: mark the round counter, then check what is read."""

from __future__ import annotations

import html

from PySide6.QtCore import QPoint, QRect, Qt, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen, QPixmap, QScreen
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from .autoround import AutoRoundTracker

INSTRUCTIONS = (
    "Drag a box around the game's round counter, for example  63/100.\n"
    "Keep it tight around the numbers.   Esc or right-click cancels."
)


def _span(a: QPoint, b: QPoint) -> QRect:
    """The rectangle between two corners, whichever way the user dragged."""
    return QRect(QPoint(min(a.x(), b.x()), min(a.y(), b.y())), QPoint(max(a.x(), b.x()), max(a.y(), b.y())))


class RegionPicker(QWidget):
    """A dimmed full-screen layer on one screen; the user drags a rectangle on it."""

    picked = Signal(QRect)  # global, device-independent coordinates
    cancelled = Signal()

    def __init__(self, screen: QScreen):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setGeometry(screen.geometry())
        self._origin: QPoint | None = None
        self._rect = QRect()
        self._done = False

    def paintEvent(self, e):  # noqa: N802 (Qt API)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor(0, 0, 0, 110))
        if not self._rect.isNull():
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
            p.fillRect(self._rect, QColor(0, 0, 0, 1))  # clear, but still catches the mouse
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
            p.setPen(QPen(QColor("#4fc3f7"), 2))
            p.drawRect(self._rect.adjusted(-1, -1, 0, 0))

        font = QFont(self.font())
        font.setPointSizeF(11)
        p.setFont(font)
        fm = p.fontMetrics()
        lines = INSTRUCTIONS.split("\n")
        w = max(fm.horizontalAdvance(line) for line in lines) + 40
        h = fm.height() * len(lines) + 24
        box = QRect((self.width() - w) // 2, 40, w, h)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(20, 26, 34, 235))
        p.drawRoundedRect(box, 8, 8)
        p.setPen(QColor("#e8edf3"))
        p.drawText(box, Qt.AlignmentFlag.AlignCenter, INSTRUCTIONS)

    def mousePressEvent(self, e):  # noqa: N802 (Qt API)
        if e.button() == Qt.MouseButton.RightButton:
            self._cancel()
        elif e.button() == Qt.MouseButton.LeftButton:
            self._origin = e.position().toPoint()
            self._rect = QRect(self._origin, self._origin)
            self.update()

    def mouseMoveEvent(self, e):  # noqa: N802 (Qt API)
        if self._origin is not None:
            self._rect = _span(self._origin, e.position().toPoint())
            self.update()

    def mouseReleaseEvent(self, e):  # noqa: N802 (Qt API)
        if e.button() != Qt.MouseButton.LeftButton or self._origin is None:
            return
        rect, self._origin = self._rect, None
        if rect.width() < 12 or rect.height() < 8:
            self._rect = QRect()  # a click, not a box: let the user try again
            self.update()
            return
        self._done = True
        self.picked.emit(QRect(self.mapToGlobal(rect.topLeft()), rect.size()))
        self.close()

    def keyPressEvent(self, e):  # noqa: N802 (Qt API)
        if e.key() == Qt.Key.Key_Escape:
            self._cancel()

    def closeEvent(self, e):  # noqa: N802 (Qt API)
        if not self._done:
            self._done = True
            self.cancelled.emit()
        super().closeEvent(e)

    def _cancel(self) -> None:
        self.close()


class AutoRoundSetupDialog(QDialog):
    """Shows the marked area and the round read from it; the user keeps it or marks again."""

    MARK_AGAIN = 2

    def __init__(self, parent: QWidget, tracker: AutoRoundTracker, image: QImage):
        super().__init__(parent, Qt.WindowType.Dialog | Qt.WindowType.WindowStaysOnTopHint)
        self.setWindowTitle("Automatic round")
        self.setStyleSheet(
            "QDialog { background: #161b22; } QLabel { color: #e8edf3; font-size: 9pt; }"
            " QLabel#hint { color: #93a1b0; } QLabel#preview { background: #0d1117; border: 1px solid #39424e; }"
            " QPushButton { color: #e8edf3; background: #263040; border: 1px solid #39424e; border-radius: 4px;"
            " padding: 5px 12px; } QPushButton:default { background: #2f5f8a; border-color: #4fc3f7; }"
            " QPushButton:hover { background: #33465c; }"
        )
        self.value: int | None = None

        preview = QLabel()
        preview.setObjectName("preview")
        preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pm = QPixmap.fromImage(image)
        if not pm.isNull():
            pm = pm.scaled(min(420, max(pm.width() * 3, 120)), min(140, max(pm.height() * 3, 40)),
                           Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            preview.setPixmap(pm)
        preview.setMinimumHeight(60)

        self.result_label = QLabel("Reading…")
        self.result_label.setTextFormat(Qt.TextFormat.RichText)
        hint = QLabel(
            "The overlay reads this area about twice a second while BTD6 is the active window, "
            "and moves to the round it shows. Mark just the counter; the game has to show it right now."
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)

        use = QPushButton("Use this area")
        use.setDefault(True)
        use.clicked.connect(self.accept)
        again = QPushButton("Mark again")
        again.clicked.connect(lambda: self.done(self.MARK_AGAIN))
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        for b in (again, cancel, use):
            buttons.addWidget(b)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)
        lay.addWidget(QLabel("Marked area:"))
        lay.addWidget(preview)
        lay.addWidget(self.result_label)
        lay.addWidget(hint)
        lay.addLayout(buttons)
        self.setMinimumWidth(440)

        tracker.probe_finished.connect(self._on_probe)
        tracker.probe(image)

    def _on_probe(self, value, texts) -> None:
        self.value = value
        if value is not None:
            self.result_label.setText(f"<span style='color:#66bb6a'><b>✓ Read round {value}</b></span>")
        else:
            self.result_label.setText(
                "<span style='color:#e0a030'><b>No round number could be read here.</b></span><br>"
                "Mark the counter again, tighter. You can also keep this area if the counter "
                "is hidden right now (for example in a menu)."
            )
        seen = [t for t in texts if t]
        self.result_label.setToolTip("Text seen: " + html.escape(" | ".join(seen)) if seen else "No text seen")
