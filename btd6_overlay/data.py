"""Load round sets from local JSON files.

Two layouts are accepted, so a round set copied straight from BloonsWiki's JSON
pages works as well as the files shipped in ``btd6_overlay/data``:

Normalised (what the bundled files use)::

    {"id": "default", "name": "Default", "rounds": [
        {"round": 1, "groups": [{"bloon": "Red", "count": 20, "start": 0, "duration": 17.5}]},
        {"round": 2, "groups": [{"bloon": "Lead", "count": 4, "fortified": true, "camo": true}]}
    ]}

Game/wiki export::

    {"rounds": [{"bloonGroups": [{"bloon": "LeadFortifiedCamo", "count": 4, "start": 0, "duration": 2}]}]}

Modifiers may be given as booleans, folded into the bloon id, or both.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path
from typing import Any, Iterable

from .bloons import (
    BLOON_ORDER,
    BLOON_TYPES,
    BloonType,
    bloon_cash,
    bloon_rbe,
    display_name,
    parse_bloon_id,
    round_end_bonus,
)

log = logging.getLogger(__name__)

BUNDLED_DATA_DIR = Path(__file__).resolve().parent / "data"


class DatasetError(ValueError):
    """A round-set file could not be read or is malformed."""


@dataclass(frozen=True)
class BloonGroup:
    """One spawn group: ``count`` bloons released over ``duration`` seconds from ``start``."""

    bloon: str
    count: int
    camo: bool = False
    regrow: bool = False
    fortified: bool = False
    start: float = 0.0
    duration: float = 0.0

    @property
    def type(self) -> BloonType:
        return BLOON_TYPES[self.bloon]

    @property
    def label(self) -> str:
        return display_name(self.bloon, self.camo, self.regrow, self.fortified)

    @property
    def end(self) -> float:
        return self.start + self.duration

    @property
    def kind(self) -> tuple[str, bool, bool, bool]:
        return self.bloon, self.camo, self.regrow, self.fortified


@dataclass(frozen=True)
class BloonStack:
    """All groups of one round that spawn the same bloon with the same modifiers."""

    bloon: str
    camo: bool
    regrow: bool
    fortified: bool
    count: int
    rbe: int
    groups: tuple[BloonGroup, ...]

    @property
    def type(self) -> BloonType:
        return BLOON_TYPES[self.bloon]

    @property
    def label(self) -> str:
        return display_name(self.bloon, self.camo, self.regrow, self.fortified)


@dataclass(frozen=True)
class Round:
    number: int
    groups: tuple[BloonGroup, ...]
    stacks: tuple[BloonStack, ...]
    rbe: int
    cash: float
    """Cash from popping everything, after the round's cash-per-pop multiplier."""
    end_bonus: int
    """Cash paid when the round ends."""
    duration: float
    """Seconds until the last bloon has spawned."""

    @property
    def bloon_count(self) -> int:
        return sum(g.count for g in self.groups)

    @property
    def has_camo(self) -> bool:
        return any(g.camo for g in self.groups)

    @property
    def has_regrow(self) -> bool:
        return any(g.regrow for g in self.groups)

    @property
    def has_fortified(self) -> bool:
        return any(g.fortified and g.type.fortifiable for g in self.groups)

    @property
    def has_moab_class(self) -> bool:
        return any(g.type.moab_class for g in self.groups)


@dataclass(frozen=True)
class RoundSet:
    id: str
    name: str
    rounds: tuple[Round, ...]
    description: str = ""
    source: dict[str, Any] = field(default_factory=dict)
    path: Path | None = None

    @property
    def first_round(self) -> int:
        return self.rounds[0].number if self.rounds else 1

    @property
    def last_round(self) -> int:
        return self.rounds[-1].number if self.rounds else 0

    def get(self, number: int) -> Round | None:
        index = number - self.first_round
        if 0 <= index < len(self.rounds):
            return self.rounds[index]
        return None

    def clamp(self, number: int) -> int:
        return max(self.first_round, min(self.last_round, number))


def build_round(number: int, groups: Iterable[BloonGroup]) -> Round:
    """Compute a round's stacks, RBE, cash and duration from its groups."""
    groups = tuple(groups)
    rbe = Fraction(0)
    cash = Fraction(0)
    stacks: dict[tuple[str, bool, bool, bool], list[BloonGroup]] = {}
    for g in groups:
        rbe += bloon_rbe(g.bloon, number, g.fortified) * g.count
        cash += bloon_cash(g.bloon, number) * g.count
        stacks.setdefault(g.kind, []).append(g)

    # Stacks appear in spawn order; ties go to the stronger bloon.
    ordered = sorted(
        stacks.items(),
        key=lambda item: (min(g.start for g in item[1]), -BLOON_ORDER[item[0][0]]),
    )
    built = tuple(
        BloonStack(
            bloon=kind[0],
            camo=kind[1],
            regrow=kind[2],
            fortified=kind[3],
            count=sum(g.count for g in members),
            rbe=round(bloon_rbe(kind[0], number, kind[3]) * sum(g.count for g in members)),
            groups=tuple(members),
        )
        for kind, members in ordered
    )
    duration = max((g.end for g in groups), default=0.0)
    return Round(
        number=number,
        groups=groups,
        stacks=built,
        rbe=round(rbe),
        cash=round(float(cash), 2),
        end_bonus=round_end_bonus(number),
        duration=round(duration, 3),
    )


def _as_bool(value: Any, where: str) -> bool:
    if isinstance(value, bool):
        return value
    if value in (0, 1):
        return bool(value)
    raise DatasetError(f"{where}: expected true or false, got {value!r}")


def _as_number(value: Any, where: str, *, allow_negative: bool = False) -> float:
    if value is None:
        return 0.0
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise DatasetError(f"{where}: expected a number, got {value!r}")
    if value < 0 and not allow_negative:
        raise DatasetError(f"{where}: must not be negative, got {value!r}")
    return float(value)


def parse_group(raw: Any, where: str) -> BloonGroup | None:
    """Parse one group entry; returns ``None`` for groups that spawn nothing."""
    if not isinstance(raw, dict):
        raise DatasetError(f"{where}: expected an object, got {type(raw).__name__}")
    if "bloon" not in raw:
        raise DatasetError(f"{where}: missing 'bloon'")
    try:
        key, camo, regrow, fortified = parse_bloon_id(raw["bloon"])
    except ValueError as exc:
        raise DatasetError(f"{where}: {exc}") from None
    count = raw.get("count", 1)
    if isinstance(count, bool) or not isinstance(count, int) or count < 0:
        raise DatasetError(f"{where}: 'count' must be a whole number >= 0, got {count!r}")
    if count == 0:
        return None
    for flag in ("camo", "regrow", "fortified"):
        if flag in raw:
            value = _as_bool(raw[flag], f"{where}.{flag}")
            if flag == "camo":
                camo = camo or value
            elif flag == "regrow":
                regrow = regrow or value
            else:
                fortified = fortified or value
    return BloonGroup(
        bloon=key,
        count=count,
        camo=camo,
        regrow=regrow,
        fortified=fortified,
        # The game's own data has a few slightly negative start times (round 86).
        start=_as_number(raw.get("start"), f"{where}.start", allow_negative=True),
        duration=_as_number(raw.get("duration"), f"{where}.duration"),
    )


def parse_round_set(doc: Any, *, set_id: str, path: Path | None = None) -> RoundSet:
    """Build a :class:`RoundSet` from decoded JSON."""
    if isinstance(doc, list):
        doc = {"rounds": doc}
    if not isinstance(doc, dict) or not isinstance(doc.get("rounds"), list):
        raise DatasetError("expected an object with a 'rounds' list")

    first = doc.get("first_round", 1)
    if isinstance(first, bool) or not isinstance(first, int) or first < 1:
        raise DatasetError(f"'first_round' must be a whole number >= 1, got {first!r}")

    rounds = []
    for index, raw_round in enumerate(doc["rounds"]):
        number = first + index
        where = f"round {number}"
        if isinstance(raw_round, list):
            raw_groups = raw_round
        elif isinstance(raw_round, dict):
            if "round" in raw_round and raw_round["round"] != number:
                raise DatasetError(
                    f"rounds[{index}]: says round {raw_round['round']!r} but should be round {number}"
                    " (rounds must be listed in order with none missing)"
                )
            raw_groups = raw_round.get("groups", raw_round.get("bloonGroups", []))
        else:
            raise DatasetError(f"{where}: expected an object or a list of groups")
        if not isinstance(raw_groups, list):
            raise DatasetError(f"{where}: 'groups' must be a list")
        groups = [parse_group(g, f"{where}, group {i + 1}") for i, g in enumerate(raw_groups)]
        rounds.append(build_round(number, (g for g in groups if g is not None)))

    if not rounds:
        raise DatasetError("the round set has no rounds")

    source = doc.get("source", {})
    if isinstance(source, str):
        source = {"url": source}
    elif not isinstance(source, dict):
        source = {}

    return RoundSet(
        id=str(doc.get("id") or set_id),
        name=str(doc.get("name") or set_id),
        description=str(doc.get("description") or ""),
        source=source,
        rounds=tuple(rounds),
        path=path,
    )


def load_round_set(path: str | Path) -> RoundSet:
    path = Path(path)
    try:
        with path.open(encoding="utf-8-sig") as fh:
            doc = json.load(fh)
    except OSError as exc:
        raise DatasetError(f"{path}: cannot read file: {exc.strerror or exc}") from None
    except json.JSONDecodeError as exc:
        raise DatasetError(f"{path}: invalid JSON at line {exc.lineno}, column {exc.colno}: {exc.msg}") from None
    try:
        return parse_round_set(doc, set_id=path.stem, path=path)
    except DatasetError as exc:
        raise DatasetError(f"{path.name}: {exc}") from None


def discover_round_sets(directories: Iterable[str | Path]) -> tuple[list[RoundSet], list[str]]:
    """Load every ``*.json`` round set in ``directories``.

    A set in a later directory replaces one with the same id from an earlier
    directory. Returns the sets (``default`` first, then by name) and the errors
    for files that could not be loaded.
    """
    found: dict[str, RoundSet] = {}
    errors: list[str] = []
    for directory in directories:
        directory = Path(directory)
        if not directory.is_dir():
            continue
        for path in sorted(directory.glob("*.json")):
            try:
                rs = load_round_set(path)
            except DatasetError as exc:
                log.warning("Skipping round set: %s", exc)
                errors.append(str(exc))
                continue
            found[rs.id] = rs
    sets = sorted(found.values(), key=lambda s: (s.id != "default", s.name.lower()))
    return sets, errors
