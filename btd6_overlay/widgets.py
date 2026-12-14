"""Painted widgets: bloon icons, bloon chips and round cards."""

from __future__ import annotations

import html
from dataclasses import dataclass

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QConicalGradient,
    QFont,
    QFontMetricsF,
    QPainter,
    QPainterPath,
    QPen,
)
from PySide6.QtWidgets import QToolTip, QWidget

from .bloons import BloonType
from .data import BloonStack, Round

TEXT = QColor("#e8edf3")
TEXT_DIM = QColor("#93a1b0")
CHIP_BG = QColor(255, 255, 255, 20)
CARD_BG = QColor(255, 255, 255, 13)
CURRENT_BG = QColor(79, 195, 247, 30)
ACCENT = QColor("#4fc3f7")

BADGES = {  # letter, background, text colour, tooltip text
    "camo": ("C", QColor("#7c8f2a"), QColor("#ffffff"), "Camo: needs camo detection"),
    "regrow": ("R", QColor("#e0457b"), QColor("#ffffff"), "Regrow: regrows layers it lost"),
    "fortified": ("F", QColor("#d4a72c"), QColor("#1b1b1b"), "Fortified: double health"),
}


def format_number(value: float) -> str:
    return f"{round(value):,}"


def format_compact(value: float) -> str:
    """Short number for tight columns: 9,999 / 14.4k / 1.23M."""
    if value < 10_000:
        return f"{round(value):,}"
    if value < 1_000_000:
        return f"{value / 1000:.1f}k" if value < 100_000 else f"{value / 1000:.0f}k"
    return f"{value / 1_000_000:.2f}M"


def format_cash(value: float) -> str:
    return f"${value:,.2f}".rstrip("0").rstrip(".") if value % 1 else f"${value:,.0f}"


def format_seconds(value: float) -> str:
    return f"{value:.1f}s"


def icon_width(bloon: BloonType, height: float) -> float:
    return height * (1.55 if bloon.moab_class else 0.86)


def paint_bloon_icon(p: QPainter, rect: QRectF, bloon: BloonType) -> None:
    """Draw a small bloon (balloon) or blimp (MOAB-class) inside ``rect``."""
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    fill = QColor(bloon.color)
    accent = QColor(bloon.accent)
    outline = QColor("#6f6f6f") if bloon.key == "Black" else fill.darker(175)
    shape = QPainterPath()
    shape.addEllipse(rect)

    if bloon.key == "Rainbow":
        grad = QConicalGradient(rect.center(), 90)
        for stop, color in ((0, "#ff3b30"), (0.18, "#ff9500"), (0.36, "#ffcc00"),
                            (0.54, "#34c759"), (0.72, "#007aff"), (0.88, "#af52de"), (1, "#ff3b30")):
            grad.setColorAt(stop, QColor(color))
        p.fillPath(shape, QBrush(grad))
        outline = QColor("#5e3a8c")
    else:
        p.fillPath(shape, fill)

    p.setClipPath(shape)
    if bloon.key == "Zebra":
        p.setPen(QPen(accent, rect.width() * 0.16))
        for i in range(-2, 4):
            x = rect.left() + rect.width() * i * 0.36
            p.drawLine(QPointF(x, rect.bottom()), QPointF(x + rect.width() * 0.6, rect.top()))
    elif bloon.key == "Ceramic":
        p.setPen(QPen(accent, max(1.0, rect.width() * 0.08)))
        p.drawLine(QPointF(rect.left() + rect.width() * 0.3, rect.top()), QPointF(rect.center().x(), rect.center().y()))
        p.drawLine(QPointF(rect.center().x(), rect.center().y()), QPointF(rect.right(), rect.top() + rect.height() * 0.65))
    elif bloon.moab_class:
        band = QRectF(rect.left(), rect.center().y() - rect.height() * 0.12, rect.width(), rect.height() * 0.24)
        p.fillRect(band, accent)
        fin = QRectF(rect.right() - rect.width() * 0.16, rect.top(), rect.width() * 0.16, rect.height())
        p.fillRect(fin, fill.darker(140))
    p.setClipping(False)

    if not bloon.moab_class:  # glossy highlight
        hl = QRectF(rect.left() + rect.width() * 0.2, rect.top() + rect.height() * 0.14,
                    rect.width() * 0.3, rect.height() * 0.24)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 110 if bloon.key not in ("White", "Zebra") else 0))
        p.drawEllipse(hl)

    p.setPen(QPen(outline, max(1.0, rect.height() * 0.08)))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(rect)
    p.restore()


@dataclass
class _ChipLayout:
    rect: QRectF
    stack: BloonStack


class RoundCard(QWidget):
    """One round: its number, RBE and a chip for every kind of bloon in it.

    The card lays out and paints its chips itself and fixes its own height for
    the width it is given, so the overlay can size itself from its children.
    """

    activated = Signal(int)
    """Double-click: the user wants this round to become the current round."""

    def __init__(self, emphasized: bool = False, parent: QWidget | None = None):
        super().__init__(parent)
        self._round: Round | None = None
        self._emphasized = emphasized
        self._scale = 1.0
        self._chips: list[_ChipLayout] = []
        self._number_w = 0.0
        self._rbe_w = 0.0

    # -- data -----------------------------------------------------------------

    @property
    def round(self) -> Round | None:
        return self._round

    def set_round(self, rnd: Round | None, width: int, scale: float) -> None:
        self._round = rnd
        self._scale = scale
        self.setFixedWidth(width)
        self.setFixedHeight(round(self._layout(width)))
        self.update()

    # -- geometry -------------------------------------------------------------

    def _fonts(self) -> tuple[QFont, QFont, QFont]:
        base = QFont(self.font())
        base.setPointSizeF(9.0 * self._scale)
        bold = QFont(base)
        bold.setWeight(QFont.Weight.DemiBold)
        title = QFont(bold)
        title.setPointSizeF(11.0 * self._scale)
        return base, bold, title

    def _metrics(self):
        s = self._scale
        base, bold, title = self._fonts()
        fm = QFontMetricsF(base)
        chip_h = fm.height() + 6 * s
        return {
            "s": s, "base": base, "bold": bold, "title": title,
            "fm": fm, "fmb": QFontMetricsF(bold), "fmt": QFontMetricsF(title),
            "pad": 6 * s, "gap": 4 * s, "chip_h": chip_h,
            "icon_h": chip_h - 8 * s, "badge": chip_h - 9 * s,
        }

    def _chip_width(self, stack: BloonStack, m) -> float:
        badges = sum(1 for flag in ("camo", "regrow", "fortified") if getattr(stack, flag))
        return (
            m["pad"] * 0.8
            + icon_width(stack.type, m["icon_h"])
            + 4 * m["s"]
            + m["fmb"].horizontalAdvance(f"{stack.count:,}")
            + 3 * m["s"]
            + m["fm"].horizontalAdvance(stack.type.name)
            + badges * (m["badge"] + 2 * m["s"])
            + m["pad"] * 0.8
        )

    def _flow(self, left: float, top: float, right: float, m) -> float:
        """Place chips in rows between ``left`` and ``right``; returns the bottom edge."""
        self._chips = []
        if not self._round or not self._round.stacks:
            return top + m["chip_h"]
        x, y = left, top
        for stack in self._round.stacks:
            w = min(self._chip_width(stack, m), right - left)
            if x > left and x + w > right:
                x, y = left, y + m["chip_h"] + m["gap"]
            self._chips.append(_ChipLayout(QRectF(x, y, w, m["chip_h"]), stack))
            x += w + m["gap"]
        return y + m["chip_h"]

    def _layout(self, width: int) -> float:
        m = self._metrics()
        pad = m["pad"]
        if self._emphasized:
            top = pad + m["fmt"].height() + 4 * m["s"]
            bottom = self._flow(pad, top, width - pad, m)
            return bottom + 4 * m["s"] + m["fm"].height() + pad
        self._number_w = m["fmb"].horizontalAdvance("888") + 2 * pad
        self._rbe_w = m["fm"].horizontalAdvance("888.8k RBE") + pad
        bottom = self._flow(self._number_w, pad * 0.7, width - self._rbe_w - pad * 0.5, m)
        return bottom + pad * 0.7

    # -- painting -------------------------------------------------------------

    def paintEvent(self, event):  # noqa: N802 (Qt API)
        m = self._metrics()
        s, pad = m["s"], m["pad"]
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(CURRENT_BG if self._emphasized else CARD_BG)
        p.drawRoundedRect(r, 6 * s, 6 * s)
        if self._emphasized:
            p.setBrush(ACCENT)
            p.drawRoundedRect(QRectF(r.left(), r.top() + 6 * s, 3 * s, r.height() - 12 * s), 1.5 * s, 1.5 * s)

        rnd = self._round
        if rnd is None:
            return
        if self._emphasized:
            title_rect = QRectF(pad, pad, r.width() - 2 * pad, m["fmt"].height())
            p.setFont(m["title"])
            p.setPen(TEXT)
            p.drawText(title_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, f"ROUND {rnd.number}")
            p.setPen(ACCENT)
            p.drawText(title_rect, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                       f"{format_number(rnd.rbe)} RBE")
            meta = (
                f"{format_seconds(rnd.duration)}  ·  {rnd.bloon_count:,} bloons  ·  "
                f"{format_cash(rnd.cash)} pops + ${rnd.end_bonus} end"
            )
            p.setFont(m["base"])
            p.setPen(TEXT_DIM)
            meta_rect = QRectF(pad, self.height() - pad - m["fm"].height(), r.width() - 2 * pad, m["fm"].height())
            p.drawText(meta_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, meta)
        else:
            first_row = QRectF(0, pad * 0.7, self._number_w - pad * 0.6, m["chip_h"])
            p.setFont(m["bold"])
            p.setPen(TEXT)
            p.drawText(first_row, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, str(rnd.number))
            rbe_rect = QRectF(r.width() - self._rbe_w - pad * 0.2, pad * 0.7, self._rbe_w, m["chip_h"])
            p.setFont(m["base"])
            p.setPen(TEXT_DIM)
            p.drawText(rbe_rect, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                       f"{format_compact(rnd.rbe)} RBE")

        if not rnd.stacks:
            p.setFont(m["base"])
            p.setPen(TEXT_DIM)
            left = pad if self._emphasized else self._number_w
            y = (pad + m["fmt"].height() + 4 * s) if self._emphasized else pad * 0.7
            p.drawText(QRectF(left, y, r.width(), m["chip_h"]), Qt.AlignmentFlag.AlignVCenter, "No bloons")
        for chip in self._chips:
            self._paint_chip(p, chip, m)

    def _paint_chip(self, p: QPainter, chip: _ChipLayout, m) -> None:
        s, stack, rect = m["s"], chip.stack, chip.rect
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(CHIP_BG)
        p.drawRoundedRect(rect, rect.height() / 2, rect.height() / 2)

        x = rect.left() + m["pad"] * 0.8
        ih = m["icon_h"]
        iw = icon_width(stack.type, ih)
        paint_bloon_icon(p, QRectF(x, rect.center().y() - ih / 2, iw, ih), stack.type)
        x += iw + 4 * s

        count = f"{stack.count:,}"
        p.setFont(m["bold"])
        p.setPen(TEXT)
        w = m["fmb"].horizontalAdvance(count)
        p.drawText(QRectF(x, rect.top(), w + 1, rect.height()), Qt.AlignmentFlag.AlignVCenter, count)
        x += w + 3 * s

        p.setFont(m["base"])
        p.setPen(TEXT_DIM)
        w = m["fm"].horizontalAdvance(stack.type.name)
        p.drawText(QRectF(x, rect.top(), w + 1, rect.height()), Qt.AlignmentFlag.AlignVCenter, stack.type.name)
        x += w + 2 * s

        bs = m["badge"]
        badge_font = QFont(m["bold"])
        badge_font.setPointSizeF(7.0 * s)
        p.setFont(badge_font)
        for flag in ("camo", "regrow", "fortified"):
            if not getattr(stack, flag):
                continue
            letter, bg, fg, _ = BADGES[flag]
            br = QRectF(x, rect.center().y() - bs / 2, bs, bs)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(bg)
            p.drawRoundedRect(br, 3 * s, 3 * s)
            p.setPen(fg)
            p.drawText(br, Qt.AlignmentFlag.AlignCenter, letter)
            x += bs + 2 * s

    # -- interaction ----------------------------------------------------------

    def chip_at(self, pos: QPointF) -> BloonStack | None:
        for chip in self._chips:
            if chip.rect.contains(pos):
                return chip.stack
        return None

    def event(self, e):  # noqa: D401 (Qt API)
        if e.type() == QEvent.Type.ToolTip and self._round is not None:
            stack = self.chip_at(QPointF(e.pos()))
            QToolTip.showText(e.globalPos(), stack_tooltip(stack, self._round) if stack else round_tooltip(self._round), self)
            return True
        return super().event(e)

    def mouseDoubleClickEvent(self, e):  # noqa: N802 (Qt API)
        if e.button() == Qt.MouseButton.LeftButton and self._round is not None and not self._emphasized:
            self.activated.emit(self._round.number)
            e.accept()
            return
        super().mouseDoubleClickEvent(e)


def stack_tooltip(stack: BloonStack, rnd: Round) -> str:
    lines = [f"<b>{stack.count:,} × {html.escape(stack.label)}</b>", f"RBE {stack.rbe:,}"]
    for flag in ("camo", "regrow", "fortified"):
        if getattr(stack, flag):
            lines.append(f"<span style='color:{BADGES[flag][1].name()}'>■</span> {BADGES[flag][3]}")
    spawns = [
        f"{g.count:,} at {g.start:.1f}s" if g.count == 1 or g.duration == 0
        else f"{g.count:,} over {g.start:.1f}s – {g.end:.1f}s"
        for g in sorted(stack.groups, key=lambda g: g.start)
    ]
    lines.append("Spawns: " + "; ".join(spawns))
    return "<br>".join(lines)


def round_tooltip(rnd: Round) -> str:
    flags = [name for name, on in (("Camo", rnd.has_camo), ("Regrow", rnd.has_regrow),
                                   ("Fortified", rnd.has_fortified), ("MOAB-class", rnd.has_moab_class)) if on]
    lines = [
        f"<b>Round {rnd.number}</b>",
        f"RBE {rnd.rbe:,}",
        f"{rnd.bloon_count:,} bloons over {rnd.duration:.1f}s",
        f"Cash: {format_cash(rnd.cash)} from pops + ${rnd.end_bonus} round bonus",
    ]
    if flags:
        lines.append("Contains: " + ", ".join(flags))
    return "<br>".join(lines)
