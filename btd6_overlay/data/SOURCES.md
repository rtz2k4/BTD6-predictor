# Round data sources

| File | Source | Revision |
|---|---|---|
| `default.json` | [BloonsWiki: JSON:Bloons TD 6/Rounds/DefaultRoundSet](https://www.bloonswiki.com/JSON:Bloons_TD_6/Rounds/DefaultRoundSet) | 120299 (2026-04-24) |
| `abr.json` | [BloonsWiki: JSON:Bloons TD 6/Rounds/AlternateRoundSet](https://www.bloonswiki.com/JSON:Bloons_TD_6/Rounds/AlternateRoundSet) | 120295 (2026-04-24) |

Retrieved 2026-12-13 with `tools/fetch_rounds.py`. The files themselves also
record their source, revision and licence in their `source` block.

BloonsWiki content is licensed under
[Creative Commons Attribution-NonCommercial-ShareAlike 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/).
These files are adapted from it: the game's compound bloon ids (for example
`CeramicRegrowFortifiedCamo`) were split into a bloon type plus `camo`, `regrow` and
`fortified` flags, and the layout was reformatted. The same licence applies to
these files and to the test fixtures in `tests/fixtures/`.

Bloons TD 6 is a trademark of Ninja Kiwi. This project is not affiliated with or
endorsed by Ninja Kiwi or BloonsWiki.
