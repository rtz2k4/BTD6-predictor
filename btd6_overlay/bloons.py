"""Bloon types and the round-number rules used to compute RBE and cash.

The numbers follow the BloonsWiki "List of rounds in BTD6" model, which the test
suite checks for every round of the default and ABR round sets:

* RBE (red bloon equivalent) counts every hit needed to pop a bloon and all
  of its children.
* From round 81, non-MOAB bloons spawn a single child, and Ceramics become
  Super Ceramics with 60 health (120 if fortified) whose layer pays $87.
* From round 81, MOAB-class health grows with the round number.
* Fortified doubles the health of Lead, Ceramic and MOAB-class bloons, and a
  fortified MOAB-class bloon releases fortified children.
* Cash per pop shrinks from round 51 onwards.

Camo and Regrow change neither RBE nor cash.
"""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from functools import lru_cache

SUPER_CERAMIC_ROUND = 81
"""First round in which bloons spawn one child and Ceramics are Super Ceramics."""


@dataclass(frozen=True)
class BloonType:
    key: str
    """Canonical id, as used in the round data: ``"Ceramic"``, ``"Moab"``."""
    name: str
    """Display name."""
    color: str
    """Main fill colour."""
    accent: str
    """Second colour: stripes, outline or highlight."""
    moab_class: bool
    health: int
    """Health of the outer layer before modifiers."""
    children: tuple[str, ...]
    """Bloons released when the outer layer pops."""

    @property
    def fortifiable(self) -> bool:
        return self.moab_class or self.key in ("Lead", "Ceramic")


_TYPES = (
    BloonType("Red", "Red", "#e53935", "#ff8a80", False, 1, ()),
    BloonType("Blue", "Blue", "#1e88e5", "#82b1ff", False, 1, ("Red",)),
    BloonType("Green", "Green", "#43a047", "#b9f6ca", False, 1, ("Blue",)),
    BloonType("Yellow", "Yellow", "#fdd835", "#fff59d", False, 1, ("Green",)),
    BloonType("Pink", "Pink", "#ff5fa2", "#ffc1dc", False, 1, ("Yellow",)),
    BloonType("Black", "Black", "#1b1b1b", "#9e9e9e", False, 1, ("Pink", "Pink")),
    BloonType("White", "White", "#f2f2f2", "#b0bec5", False, 1, ("Pink", "Pink")),
    BloonType("Purple", "Purple", "#8e24aa", "#e1bee7", False, 1, ("Pink", "Pink")),
    BloonType("Lead", "Lead", "#8a959e", "#d5dde2", False, 1, ("Black", "Black")),
    BloonType("Zebra", "Zebra", "#f2f2f2", "#111111", False, 1, ("Black", "White")),
    BloonType("Rainbow", "Rainbow", "#ffb300", "#7e57c2", False, 1, ("Zebra", "Zebra")),
    BloonType("Ceramic", "Ceramic", "#c07a3e", "#6d3f1e", False, 10, ("Rainbow", "Rainbow")),
    BloonType("Moab", "MOAB", "#3d8bd9", "#e3f2fd", True, 200, ("Ceramic",) * 4),
    BloonType("Bfb", "BFB", "#d32f2f", "#ffcdd2", True, 700, ("Moab",) * 4),
    BloonType("Zomg", "ZOMG", "#2e7d32", "#111111", True, 4000, ("Bfb",) * 4),
    BloonType("Ddt", "DDT", "#3a464d", "#9ccc65", True, 400, ("Ceramic",) * 4),
    BloonType("Bad", "BAD", "#6a1b9a", "#e1bee7", True, 20000, ("Zomg", "Zomg", "Ddt", "Ddt", "Ddt")),
)

BLOON_TYPES: dict[str, BloonType] = {t.key: t for t in _TYPES}
BLOON_ORDER: dict[str, int] = {t.key: i for i, t in enumerate(_TYPES)}

_LOOKUP = {t.key.lower(): t.key for t in _TYPES}
_MODIFIERS = ("camo", "regrow", "fortified")


def parse_bloon_id(text: str) -> tuple[str, bool, bool, bool]:
    """Split a bloon id into ``(key, camo, regrow, fortified)``.

    Accepts the game's compound ids (``"CeramicRegrowFortifiedCamo"``), readable
    forms (``"Fortified Camo Lead"``) and any case or modifier order.
    """
    rest = "".join(ch for ch in str(text).lower() if ch.isalnum())
    found: set[str] = set()
    changed = True
    while changed:
        changed = False
        for mod in _MODIFIERS:
            if len(rest) > len(mod) and rest.endswith(mod):
                rest, changed = rest[: -len(mod)], True
                found.add(mod)
            elif len(rest) > len(mod) and rest.startswith(mod):
                rest, changed = rest[len(mod):], True
                found.add(mod)
    key = _LOOKUP.get(rest)
    if key is None:
        raise ValueError(f"unknown bloon type {text!r}")
    return key, "camo" in found, "regrow" in found, "fortified" in found


def health_multiplier(round_number: int) -> Fraction:
    """MOAB-class health multiplier for a round (1 up to round 80)."""
    r = round_number
    steps = (  # (first round, multiplier at the round before it, increase per round)
        (501, Fraction("491.5"), Fraction(5)),
        (401, Fraction("241.5"), Fraction("2.5")),
        (301, Fraction("91.5"), Fraction("1.5")),
        (251, Fraction("41.5"), Fraction(1)),
        (151, Fraction("6.5"), Fraction("0.35")),
        (125, Fraction("2.6"), Fraction("0.15")),
        (101, Fraction("1.4"), Fraction("0.05")),
        (81, Fraction(1), Fraction("0.02")),
    )
    for first, base, per_round in steps:
        if r >= first:
            return base + (r - first + 1) * per_round
    return Fraction(1)


def cash_multiplier(round_number: int) -> Fraction:
    """Cash-per-pop multiplier for a round."""
    r = round_number
    if r <= 50:
        return Fraction(1)
    if r <= 60:
        return Fraction(1, 2)
    if r <= 85:
        return Fraction(1, 5)
    if r <= 100:
        return Fraction(1, 10)
    if r <= 120:
        return Fraction(1, 20)
    if r <= 140:
        return Fraction(1, 25)
    return Fraction(1, 50)


def round_end_bonus(round_number: int) -> int:
    """Cash paid at the end of a round, before mode and difficulty modifiers."""
    return 100 + round_number


def _children(bloon: BloonType, reduced: bool) -> tuple[str, ...]:
    if reduced and not bloon.moab_class:
        return bloon.children[:1]
    return bloon.children


def _layer_health(bloon: BloonType, fortified: bool, reduced: bool, moab_mult: Fraction) -> Fraction:
    fortified = fortified and bloon.fortifiable
    if bloon.moab_class:
        return bloon.health * (2 if fortified else 1) * moab_mult
    if bloon.key == "Ceramic":
        return Fraction((60 if reduced else 10) * (2 if fortified else 1))
    if bloon.key == "Lead" and fortified:
        return Fraction(4)
    return Fraction(bloon.health)


@lru_cache(maxsize=None)
def _rbe(key: str, fortified: bool, reduced: bool, moab_mult: Fraction) -> Fraction:
    bloon = BLOON_TYPES[key]
    child_fortified = fortified and bloon.moab_class
    total = _layer_health(bloon, fortified, reduced, moab_mult)
    for child in _children(bloon, reduced):
        total += _rbe(child, child_fortified, reduced, moab_mult)
    return total


@lru_cache(maxsize=None)
def _cash(key: str, reduced: bool) -> int:
    bloon = BLOON_TYPES[key]
    layer = 87 if (reduced and key == "Ceramic") else 1
    return layer + sum(_cash(child, reduced) for child in _children(bloon, reduced))


def bloon_rbe(key: str, round_number: int, fortified: bool = False) -> Fraction:
    """RBE of one bloon of type ``key`` spawned in ``round_number``."""
    reduced = round_number >= SUPER_CERAMIC_ROUND
    return _rbe(key, fortified, reduced, health_multiplier(round_number))


def bloon_cash(key: str, round_number: int) -> Fraction:
    """Cash for fully popping one bloon in ``round_number``."""
    reduced = round_number >= SUPER_CERAMIC_ROUND
    return _cash(key, reduced) * cash_multiplier(round_number)


def display_name(key: str, camo: bool = False, regrow: bool = False, fortified: bool = False) -> str:
    """Readable name, for example ``"Fortified Camo Regrow Lead"``."""
    parts = []
    if fortified:
        parts.append("Fortified")
    if camo:
        parts.append("Camo")
    if regrow:
        parts.append("Regrow")
    parts.append(BLOON_TYPES[key].name)
    return " ".join(parts)
