"""Optional: follow the game's round by reading its on-screen round counter.

Off by default. When the user turns it on and marks the round counter once,
the overlay copies that small rectangle of the screen about twice a second,
reads the number with the OCR engine built into Windows, and moves to that
round. The copy stays in memory and is dropped after reading; nothing is
saved or sent anywhere, and the game itself is never touched: no memory
reading, no injected input.

Reading only happens while the active window is the game (by its title,
"BloonsTD6" by default), so another program showing numbers in the same place,
or a web page about BTD6, is never read.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import re
import sys
from collections import Counter
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Callable, Protocol

from PySide6.QtCore import QObject, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication, QImage, QPainter

log = logging.getLogger(__name__)

SUPPORTED = sys.platform == "win32"

# -- turning OCR text into a round number ------------------------------------------

MAX_ROUND = 999
KNOWN_TOTALS = frozenset({40, 50, 60, 80, 100})
"""Common last rounds shown after the slash ("63/100"). Only used to undo a slash
read as "1"; a counter read with its slash works with any total."""

_DIGITISH = "0-9OoDQIl|SZzB"
_FIX = str.maketrans({"O": "0", "o": "0", "D": "0", "Q": "0", "I": "1", "l": "1", "|": "1",
                      "S": "5", "Z": "2", "z": "2", "B": "8"})
_SLASH = re.compile(rf"(?<![{_DIGITISH}])([{_DIGITISH}]{{1,3}})\s*[/\\]\s*([{_DIGITISH}]{{1,3}})(?![{_DIGITISH}])")
_PAIR = re.compile(r"(?<!\d)(\d{1,3})\s+(\d{2,3})(?!\d)")
_TOKEN = re.compile(rf"[{_DIGITISH}]+")
_WORD = re.compile(r"[a-z]*ound\W*\d", re.IGNORECASE)


def _number(token: str) -> int | None:
    fixed = token.translate(_FIX)
    if not fixed.isdigit() or fixed.startswith("0"):
        return None
    value = int(fixed)
    return value if 0 < value <= MAX_ROUND else None


def parse_round(text: str) -> int | None:
    """The round in OCR output such as ``"Round 63/100"``, ``"63/100"`` or ``"Round 63"``.

    Common OCR slips are corrected: letters inside a number (``O`` for 0, ``l``
    for 1, ...), and a slash read as ``1`` (``"7140"`` is 7/40) when only one
    split gives a known round total. Anything ambiguous gives ``None``: a wrong
    round is worse than none.
    """
    if not text:
        return None
    m = _SLASH.search(text)
    if m:
        return _number(m.group(1))
    for a, b in _PAIR.findall(text):  # "10 40": the slash was lost
        if int(b) in KNOWN_TOTALS:
            return _number(a)

    # Runs of digit-like characters that contain at least one real digit.
    tokens = [t.translate(_FIX) for t in _TOKEN.findall(text) if any(c.isdigit() for c in t)]
    if len(tokens) != 1 or not tokens[0].isdigit():
        return None
    token = tokens[0]
    if len(token) <= 3:
        alone = text.strip().translate(_FIX) == token
        return _number(token) if alone or _WORD.search(text) else None
    splits = {
        int(token[:i])
        for i in range(1, len(token) - 1)
        if token[i] == "1" and token[0] != "0" and token[i + 1] != "0"
        and int(token[i + 1:]) in KNOWN_TOTALS and int(token[:i]) <= MAX_ROUND
    }
    return splits.pop() if len(splits) == 1 else None


# -- image preparation -----------------------------------------------------------------

# Each variant is (mode, threshold, height): which pixels count as the bright text
# (the darkest channel above a threshold for white digits, or overall brightness
# for off-white or tinted digits), and how tall the image is made for the OCR,
# which reads large, clean text best. The second set only runs when the first
# does not agree, so a clear counter costs four OCR calls.
VARIANTS: tuple[tuple[str, int, int], ...] = (
    ("min", 150, 72), ("min", 185, 72), ("min", 215, 72), ("luma", 200, 72),
)
EXTRA_VARIANTS: tuple[tuple[str, int, int], ...] = (
    ("min", 185, 48), ("min", 185, 100), ("min", 120, 72), ("min", 235, 72), ("luma", 170, 60),
)


def text_mask(img: QImage, mode: str, threshold: int) -> QImage:
    """Bright pixels become black, everything else white (dark text on a light page)."""
    img = img.convertToFormat(QImage.Format.Format_RGB32)  # rows are exactly 4*width bytes
    w, h = img.width(), img.height()
    data = bytes(img.constBits())[: w * h * 4]
    blue, green, red = data[0::4], data[1::4], data[2::4]
    n = w * h
    if mode == "min":
        table = bytes(255 if i > threshold else 0 for i in range(256))
        bits = (int.from_bytes(blue.translate(table), "little")
                & int.from_bytes(green.translate(table), "little")
                & int.from_bytes(red.translate(table), "little"))
        bright = bits.to_bytes(n, "little")
    else:  # luma = 0.299 R + 0.587 G + 0.114 B, compared in 1/1000 steps
        lum = [(299 * r + 587 * g + 114 * b) // 1000 for r, g, b in zip(red, green, blue)]
        bright = bytes(255 if v > threshold else 0 for v in lum)
    page = bright.translate(bytes(255 - i for i in range(256)))
    return QImage(page, w, h, w, QImage.Format.Format_Grayscale8).copy()


def prepare_for_ocr(img: QImage, mode: str, threshold: int, height: int = 72) -> QImage:
    """Mask, enlarge so the capture is about ``height`` pixels tall, and add a white margin."""
    mask = text_mask(img, mode, threshold)
    scale = max(1.0, min(6.0, height / max(1, img.height())))
    big = mask.scaled(round(mask.width() * scale), round(mask.height() * scale),
                      Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    margin = 24
    page = QImage(big.width() + 2 * margin, big.height() + 2 * margin, QImage.Format.Format_ARGB32_Premultiplied)
    page.fill(0xFFFFFFFF)
    p = QPainter(page)
    p.drawImage(margin, margin, big)
    p.end()
    return page


# -- OCR ---------------------------------------------------------------------------------


class Recognizer(Protocol):
    def __call__(self, img: QImage) -> str: ...


class WindowsOcr:
    """Text recognition with Windows.Media.Ocr. Create and use it on one worker thread."""

    def __init__(self):
        import winrt.runtime

        try:
            winrt.runtime.init_apartment(winrt.runtime.MTA)
        except OSError:
            pass  # this thread already has an apartment
        from winrt.windows.globalization import Language
        from winrt.windows.graphics.imaging import BitmapAlphaMode, BitmapPixelFormat, SoftwareBitmap
        from winrt.windows.media.ocr import OcrEngine
        from winrt.windows.storage.streams import DataWriter

        self._bitmap = SoftwareBitmap
        self._pixel_format = BitmapPixelFormat.BGRA8
        self._alpha_mode = BitmapAlphaMode.PREMULTIPLIED
        self._writer = DataWriter
        engine = None
        if OcrEngine.is_language_supported(Language("en-US")):
            engine = OcrEngine.try_create_from_language(Language("en-US"))
        engine = engine or OcrEngine.try_create_from_user_profile_languages()
        if engine is None:
            raise RuntimeError("Windows has no OCR language installed (Settings > Time & Language > Language)")
        self._engine = engine
        self._loop = asyncio.new_event_loop()

    def __call__(self, img: QImage) -> str:
        img = img.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        w, h = img.width(), img.height()
        writer = self._writer()
        writer.write_bytes(bytes(img.constBits())[: w * h * 4])
        bitmap = self._bitmap.create_copy_from_buffer(writer.detach_buffer(), self._pixel_format, w, h, self._alpha_mode)
        result = self._loop.run_until_complete(self._engine.recognize_async(bitmap))
        return result.text


class RoundReader:
    """Reads one capture several ways and keeps the number most variants agree on."""

    def __init__(self, recognize: Recognizer):
        self._recognize = recognize

    def read(self, img: QImage) -> tuple[int | None, list[str]]:
        texts: list[str] = []
        for variants in (VARIANTS, EXTRA_VARIANTS):
            texts += [self._recognize(prepare_for_ocr(img, *v)) for v in variants]
            value = self.agreed(texts)
            if value is not None:
                return value, texts
        return None, texts

    @staticmethod
    def agreed(texts: list[str]) -> int | None:
        """The round given by at least two readings and by more than all other readings together."""
        votes = Counter(v for v in map(parse_round, texts) if v is not None)
        if not votes:
            return None
        value, count = votes.most_common(1)[0]
        if count >= 2 and count > sum(votes.values()) - count:
            return value
        return None


def windows_reader() -> RoundReader:
    return RoundReader(WindowsOcr())


# -- deciding when a reading is trustworthy ---------------------------------------------------


class ReadingFilter:
    """Accepts a new round only after it has been read the same way several times in a row.

    The usual step (the next round, or two if a read was missed) needs ``confirm``
    readings; anything else (a new game, a round further away, going back) needs
    ``confirm_jump``, so a single misread never moves the overlay.
    """

    def __init__(self, confirm: int = 2, confirm_jump: int = 4):
        self.confirm = confirm
        self.confirm_jump = confirm_jump
        self.accepted: int | None = None
        self._candidate: int | None = None
        self._count = 0

    def reset(self) -> None:
        self.accepted = None
        self._candidate = None
        self._count = 0

    def feed(self, value: int | None) -> int | None:
        """Returns the newly accepted round, or ``None`` if nothing changed."""
        if value is None:
            return None
        if value == self._candidate:
            self._count += 1
        else:
            self._candidate, self._count = value, 1
        if value == self.accepted:
            return None
        usual = self.accepted is None or 0 < value - self.accepted <= 2
        if self._count >= (self.confirm if usual else self.confirm_jump):
            self.accepted = value
            return value
        return None


# -- screen capture ---------------------------------------------------------------------------------


def capture_region(rect: QRect) -> QImage:
    """Copy a rectangle of the screen (global, device-independent coordinates)."""
    screen = QGuiApplication.screenAt(rect.center()) or QGuiApplication.primaryScreen()
    if screen is None:
        return QImage()
    g = screen.geometry()
    pm = screen.grabWindow(0, rect.x() - g.x(), rect.y() - g.y(), rect.width(), rect.height())
    return pm.toImage()


def _normalise_title(title: str) -> str:
    return "".join(title.lower().split())


def game_window_check(expected_title: str) -> tuple[bool, str]:
    """Is the game the active window? Returns ``(active, reason shown when paused)``.

    Titles are compared ignoring case and spaces, so "BloonsTD6" also matches
    "Bloons TD 6". An empty ``expected_title`` turns the check off.
    """
    if not expected_title:
        return True, ""
    from . import winutil

    title = winutil.foreground_title()
    if _normalise_title(title) == _normalise_title(expected_title):
        return True, ""
    shown = f"“{title}”" if title else "another window"
    return False, f"Paused while {shown} is the active window. Reading runs while “{expected_title}” is active."


# -- the tracker ----------------------------------------------------------------------------------------


class AutoRoundTracker(QObject):
    """Captures the round counter on a timer, reads it on a worker thread, reports new rounds.

    States reported through :attr:`status_changed`:
    ``off``, ``ok`` (a round is being read), ``searching`` (no number readable),
    ``paused`` (the game is not the active window), ``covered`` (the overlay is on
    top of the counter) and ``error`` (OCR unavailable).
    """

    round_detected = Signal(int)
    status_changed = Signal(str, str)
    probe_finished = Signal(object, object)  # value or None, OCR texts
    _delivered = Signal(object, object, object, int)  # value, texts, error, generation

    def __init__(
        self,
        *,
        reader_factory: Callable[[], RoundReader] = windows_reader,
        capture: Callable[[QRect], QImage] = capture_region,
        game_active: Callable[[], tuple[bool, str]] = lambda: (True, ""),
        covered_by: Callable[[], QRect | None] = lambda: None,
        interval_ms: int = 500,
        parent: QObject | None = None,
    ):
        super().__init__(parent)
        self._reader_factory = reader_factory
        self._reader: RoundReader | None = None  # only touched on the worker thread
        self._capture = capture
        self._game_active = game_active
        self._covered_by = covered_by
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="round-ocr")
        self._busy = False
        self._generation = 0
        self._last_digest: bytes | None = None
        self._last_value: int | None = None
        self.region: QRect | None = None
        self.filter = ReadingFilter()
        self.state = "off"
        self.detail = ""
        self.last_texts: list[str] = []
        self._timer = QTimer(self, interval=interval_ms)
        self._timer.timeout.connect(self._tick)
        self._delivered.connect(self._on_delivered)

    @property
    def running(self) -> bool:
        return self._timer.isActive()

    @property
    def game_round(self) -> int | None:
        """The last round accepted from the screen."""
        return self.filter.accepted

    def start(self, region: QRect) -> None:
        self.region = QRect(region)
        self._generation += 1
        self.filter.reset()
        self._last_digest = None
        self._set_status("searching", "Looking for the round number…")
        self._timer.start()
        self._tick()

    def stop(self) -> None:
        self._timer.stop()
        self._generation += 1
        self._set_status("off", "")

    def close(self) -> None:
        self.stop()
        self._executor.shutdown(wait=False, cancel_futures=True)

    def probe(self, img: QImage) -> None:
        """Read one image now (used while setting up); the answer comes through :attr:`probe_finished`."""
        self._submit(img, generation=-1)

    # -- internals ---------------------------------------------------------------------------

    def _set_status(self, state: str, detail: str) -> None:
        if (state, detail) != (self.state, self.detail):
            self.state, self.detail = state, detail
            self.status_changed.emit(state, detail)

    def _tick(self) -> None:
        if self._busy or self.region is None:
            return
        active, reason = self._game_active()
        if not active:
            self._set_status("paused", reason or "Paused: the game is not the active window.")
            return
        cover = self._covered_by()
        if cover is not None and cover.intersects(self.region):
            self._set_status("covered", "The overlay is on top of the round counter. Move it away.")
            return
        img = self._capture(self.region)
        if img.isNull():
            self._set_status("error", "Could not copy that part of the screen.")
            return
        digest = hashlib.blake2b(bytes(img.constBits())[: img.sizeInBytes()], digest_size=16).digest()
        if digest == self._last_digest and self.state in ("ok", "searching"):
            self._handle(self._last_value)  # same picture as last time: same reading
            return
        self._last_digest = digest
        self._submit(img, self._generation)

    def _submit(self, img: QImage, generation: int) -> None:
        if generation >= 0:
            self._busy = True
        try:
            future = self._executor.submit(self._read, img.copy())
        except RuntimeError:  # executor already shut down
            self._busy = False
            return
        future.add_done_callback(lambda f: self._deliver(f, generation))

    def _read(self, img: QImage) -> tuple[int | None, list[str]]:
        if self._reader is None:
            self._reader = self._reader_factory()
        return self._reader.read(img)

    def _deliver(self, future: Future, generation: int) -> None:
        if future.cancelled():
            return
        error = future.exception()
        value, texts = (None, []) if error else future.result()
        self._delivered.emit(value, texts, error, generation)  # queued to the GUI thread

    def _on_delivered(self, value, texts, error, generation: int) -> None:
        if generation == -1:
            self.probe_finished.emit(None if error else value, [str(error)] if error else texts)
            return
        self._busy = False
        if generation != self._generation:
            return  # stopped or restarted meanwhile
        if error is not None:
            log.warning("Round OCR failed: %s", error)
            self._timer.stop()
            self._set_status("error", ocr_error_message(error))
            return
        self.last_texts = texts
        self._last_value = value
        self._handle(value)

    def _handle(self, value: int | None) -> None:
        accepted = self.filter.feed(value)
        if value is None:
            self._set_status("searching", "Can't read a round number in the marked area.")
        else:
            self._set_status("ok", f"Reading round {value} from the screen.")
        if accepted is not None:
            self.round_detected.emit(accepted)


def ocr_error_message(error: BaseException) -> str:
    if isinstance(error, ImportError):
        return "Windows OCR support is not installed. Run: pip install -r requirements.txt"
    return f"Text recognition is not available: {error}"
