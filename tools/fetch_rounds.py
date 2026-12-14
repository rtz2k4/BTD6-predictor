"""Refresh the bundled round sets from BloonsWiki.

Downloads the round-set JSON pages through the wiki's API, converts them to the
overlay's format in ``btd6_overlay/data/``, and saves the wiki's published
per-round RBE, cash and duration to ``tests/fixtures/`` so the tests can check
the overlay's numbers against them.

    python tools/fetch_rounds.py              # download everything
    python tools/fetch_rounds.py --no-stats   # round sets only

Run it after a game update changes the rounds, then run the tests.
BloonsWiki content is licensed CC BY-NC-SA 4.0; the files keep the attribution.
"""

from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from btd6_overlay.data import parse_round_set  # noqa: E402

API = "https://www.bloonswiki.com/api.php"
WIKI = "https://www.bloonswiki.com/"
USER_AGENT = "Mozilla/5.0 (compatible; btd6-round-overlay data refresh)"
LICENSE = {"license": "CC BY-NC-SA 4.0", "license_url": "https://creativecommons.org/licenses/by-nc-sa/4.0/"}

SETS = (
    {
        "id": "default",
        "name": "Default",
        "description": "Standard rounds 1-140, used by every mode except Alternate Bloons Rounds.",
        "page": "JSON:Bloons TD 6/Rounds/DefaultRoundSet",
        "stats_page": "List of rounds in BTD6",
    },
    {
        "id": "abr",
        "name": "ABR",
        "description": "Alternate Bloons Rounds, rounds 1-140.",
        "page": "JSON:Bloons TD 6/Rounds/AlternateRoundSet",
        "stats_page": "Alternate Bloons Rounds",
    },
)


def api_get(**params: str) -> dict:
    params = {"format": "json", "formatversion": "2", **params}
    url = API + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=60) as resp:
        body = resp.read().decode("utf-8")
    if body.lstrip().startswith("<"):
        raise RuntimeError(f"the wiki answered {url} with a web page instead of JSON (blocked or down?)")
    return json.loads(body)


def page_url(title: str) -> str:
    return WIKI + urllib.parse.quote(title.replace(" ", "_"), safe="/:()")


def fetch_round_set(page: str) -> tuple[dict, dict]:
    doc = api_get(action="query", prop="revisions", rvprop="ids|timestamp|content", rvslots="main", titles=page)
    wiki_page = doc["query"]["pages"][0]
    if wiki_page.get("missing"):
        raise RuntimeError(f"wiki page not found: {page}")
    rev = wiki_page["revisions"][0]
    meta = {"revision": rev["revid"], "revision_time": rev["timestamp"]}
    return json.loads(rev["slots"]["main"]["content"]), meta


def fetch_stats(page: str) -> dict[int, dict]:
    """Read RBE, cash and duration per round from the first table of a wiki article."""
    text = api_get(action="parse", page=page, prop="text", redirects="1")["parse"]["text"]
    table = re.search(r"<table[^>]*>(.*?)</table>", text, re.S)
    if not table:
        raise RuntimeError(f"no round table on {page}")

    def clean(cell: str) -> str:
        return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", cell))).strip()

    def number(s: str) -> float | int:
        s = s.replace(",", "").replace("$", "").strip()
        return float(s) if "." in s else int(s)

    stats = {}
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", table.group(1), re.S):
        cells = [clean(c) for c in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", row, re.S)]
        if len(cells) < 5 or not cells[0].isdigit():
            continue
        cash = re.match(r"\$([\d,.]+) \+ \$([\d,.]+)", cells[4])
        stats[int(cells[0])] = {
            "duration": float(cells[2].rstrip("s")),
            "rbe": number(cells[3].split("(")[0]),
            "cash_pops": number(cash.group(1)),
            "cash_round_end": number(cash.group(2)),
        }
    if not stats:
        raise RuntimeError(f"could not read any rounds from the table on {page}")
    return stats


def convert(raw: dict, spec: dict, meta: dict) -> dict:
    """Turn the wiki's round set into the overlay's normalised layout."""
    rs = parse_round_set(raw, set_id=spec["id"])  # validates every group
    rounds = []
    for rnd in rs.rounds:
        groups = []
        for g in rnd.groups:
            entry = {"bloon": g.bloon, "count": g.count}
            for flag in ("camo", "regrow", "fortified"):
                if getattr(g, flag):
                    entry[flag] = True
            entry["start"] = round(g.start, 5)
            entry["duration"] = round(g.duration, 5)
            groups.append(entry)
        rounds.append({"round": rnd.number, "groups": groups})
    return {
        "id": spec["id"],
        "name": spec["name"],
        "game": "Bloons TD 6",
        "description": spec["description"],
        "source": {
            "title": f"BloonsWiki - {spec['page']}",
            "url": page_url(spec["page"]),
            **meta,
            "retrieved": dt.date.today().isoformat(),
            **LICENSE,
        },
        "rounds": rounds,
    }


def dump_round_set(doc: dict) -> str:
    """JSON with one line per group, so the file stays readable and diffs well."""
    header = {k: v for k, v in doc.items() if k != "rounds"}
    head = json.dumps(header, indent=2, ensure_ascii=False)[:-2]  # drop the closing "\n}"
    lines = [head + ",", '  "rounds": [']
    for i, rnd in enumerate(doc["rounds"]):
        groups = ",\n".join("      " + json.dumps(g, ensure_ascii=False) for g in rnd["groups"])
        comma = "," if i < len(doc["rounds"]) - 1 else ""
        lines.append(f'    {{"round": {rnd["round"]}, "groups": [\n{groups}\n    ]}}{comma}')
    lines += ["  ]", "}", ""]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=ROOT / "btd6_overlay" / "data", help="where to write round sets")
    ap.add_argument("--fixtures", type=Path, default=ROOT / "tests" / "fixtures", help="where to write wiki stats")
    ap.add_argument("--no-stats", action="store_true", help="skip downloading the published per-round stats")
    args = ap.parse_args(argv)

    args.out.mkdir(parents=True, exist_ok=True)
    for spec in SETS:
        print(f"Downloading {spec['page']} ...")
        raw, meta = fetch_round_set(spec["page"])
        doc = convert(raw, spec, meta)
        target = args.out / f"{spec['id']}.json"
        target.write_text(dump_round_set(doc), encoding="utf-8")
        print(f"  wrote {target} ({len(doc['rounds'])} rounds, revision {meta['revision']})")

        if not args.no_stats:
            print(f"Downloading published stats from '{spec['stats_page']}' ...")
            stats = fetch_stats(spec["stats_page"])
            args.fixtures.mkdir(parents=True, exist_ok=True)
            fixture = {
                "source": page_url(spec["stats_page"]),
                "retrieved": dt.date.today().isoformat(),
                **LICENSE,
                "rounds": {str(k): v for k, v in sorted(stats.items())},
            }
            target = args.fixtures / f"wiki_{spec['id']}_stats.json"
            target.write_text(json.dumps(fixture, indent=1) + "\n", encoding="utf-8")
            print(f"  wrote {target} ({len(stats)} rounds)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
