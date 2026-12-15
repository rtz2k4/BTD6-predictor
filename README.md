# BTD6 Round Overlay

A small, semi-transparent, always-on-top window that shows what is coming in
Bloons TD 6: the current round and the next 5–10 rounds, with bloon types and
counts, Camo / Regrow / Fortified modifiers, RBE, duration and cash.

![The overlay on round 63](docs/screenshot.png)

The round data comes from local JSON files. You choose the round, or switch on
[automatic round](#automatic-round) and the overlay follows the round counter
on your screen. It never reads game memory, sends input to the game or plays
for you.

## Install and run

Requires Python 3.10 or newer (tested with 3.12 and PySide6 6.12 on Windows 10).
On Windows, `requirements.txt` also installs the small `winrt-*` packages that
give Python access to Windows' built-in text recognition, used by automatic round.

```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python -m btd6_overlay
```

To start it without a console window, run `.venv\Scripts\pythonw.exe run_overlay.pyw`
(or double-click `run_overlay.pyw` if your default Python has PySide6 installed).

The overlay draws over BTD6 in **windowed** or **borderless fullscreen** mode.
It cannot draw over exclusive fullscreen, which is a Windows limitation.

### Command-line options

| Option | Effect |
|---|---|
| `--round N` | Start at round N |
| `--set ID` | Round set to use: `default` or `abr` (or the id of one you added) |
| `--upcoming N` | Number of upcoming rounds to show, 5–10 |
| `--data-dir DIR` | Extra folder of round-set JSON files (repeatable) |
| `--settings FILE` | Use another settings file |
| `--no-global-hotkeys` | Don't register system-wide hotkeys |
| `--reset-position` | Put the overlay back in the top-right corner |
| `--print` | Print the rounds to the console and exit, without opening a window |

```text
> python -m btd6_overlay --print --round 63
Default round set (1-140)
> Round 63: 14,413 RBE, 42.3s, $2,663 + $163
         75 x Lead
        122 x Ceramic
  Round 64: 6,264 RBE, 9.5s, $685.8 + $164
          6 x MOAB
          3 x Fortified MOAB
  ...
```

## Reading the overlay

- The **top card** is the current round. It shows the exact RBE, how long the
  round takes to spawn, the number of bloons, and the base cash (from pops, plus
  the end-of-round bonus).
- **Each row below** is an upcoming round: its number, its bloons and its RBE
  (shortened, for example `19.0k`).
- Each **chip** is one kind of bloon in the round, for example `122 Ceramic`.
  Groups of the same bloon are added together. Hover over a chip to see its RBE
  and spawn timings. Hover over the round itself for its totals.
- **Badges** on a chip: **C** Camo (needs camo detection), **R** Regrow,
  **F** Fortified (double health).

## Controls

### Global hotkeys (Windows; they work while the game has focus)

| Hotkey | Action |
|---|---|
| `Ctrl+Alt+PgDown` / `Ctrl+Alt+PgUp` | Next / previous round |
| `Ctrl+Alt+Shift+PgDown` / `Ctrl+Alt+Shift+PgUp` | Forward / back 10 rounds |
| `Ctrl+Alt+Home` | Show / hide the overlay |
| `Ctrl+Alt+Insert` | Type a round number, then press Enter; focus goes back to the game |
| `Ctrl+Alt+End` | Click-through on / off |

The defaults use Ctrl+Alt with navigation keys. That keeps them clear of
BTD6's own hotkeys, and of AltGr (Ctrl+Alt) letters such as ă, ș or ł on
non-English keyboard layouts. If another program already uses one of these
combinations, the help window (F1) says so. To change hotkeys, see
[Settings](#settings).

### When the overlay has focus

| Key | Action |
|---|---|
| `→` `↓` / `←` `↑` | Next / previous round |
| `PgDn` / `PgUp` | Forward / back 10 rounds |
| `Home` / `End` | First / last round |
| `0`–`9` then `Enter` | Jump to a round (`Esc` cancels) |
| `+` / `-` | Show more / fewer upcoming rounds (5–10) |
| `[` / `]` | Less / more opacity |
| `Ctrl +` / `Ctrl -` / `Ctrl 0` | Bigger / smaller / normal size |
| `S` | Next round set (Default ↔ ABR) |
| `A` | Automatic round on / off |
| `T` | Click-through on / off |
| `H` | Hide |
| `F1` | Shortcuts and help |
| `Ctrl+Q` | Quit |

### Mouse

- **Drag** anywhere on the overlay to move it. It remembers where you left it.
- **Mouse wheel**: change the round. **Ctrl + wheel**: change the opacity.
- **Double-click** an upcoming round to make it the current round.
- **Right-click** (or the `≡` button) opens the menu: round set, number of
  upcoming rounds, opacity, size, click-through, automatic round, reset position,
  reload data and help.
- The **round box** in the header: click it, type a number and press Enter.

**Click-through** makes the overlay ignore the mouse, so clicks go to the game
underneath. Switch it off with `Ctrl+Alt+End` or the tray icon's menu.

The **tray icon** (a red bloon) shows or hides the overlay with a left-click and
has a menu with a right-click. The overlay won't let you hide it or lock it if
neither the tray icon nor the matching hotkey is available to bring it back.

## Automatic round

Windows only, and off until you switch it on. The overlay reads the round
counter BTD6 draws on screen (for example `63/100`) and moves to that round by
itself.

1. Start a game, so the round counter is visible.
2. Right-click the overlay → **Automatic round** → **Mark the round counter…**
   (or press `A` the first time). The overlay hides and the screen dims.
3. Drag a box around the counter, digits and slash included, with a little
   margin. `Esc` or a right-click cancels.
4. A preview shows what was read, for example *✓ Read round 63*. Pick **Use
   this area**, or **Mark again** if the number is wrong or missing.

From then on, while BTD6 is the active window, the overlay copies that box of
the screen about twice a second and reads it with the text recognition built
into Windows. The picture stays in memory and is never saved or sent anywhere.
Nothing is sent to the game.

The pill next to the title shows the state:

| Pill | Meaning |
|---|---|
| **AUTO 63** (green) | Reading round 63 |
| **AUTO ?** (orange) | No round number in the box, or the overlay covers the counter |
| **AUTO** (grey) | Paused because another window is active |
| **AUTO !** (red) | Text recognition is not available (hover for the reason) |

Hover over the pill, or open the *Automatic round* menu, for the detailed status.

- **You can still change the round by hand**, for example to look ahead. The
  overlay moves again only when the game's round changes.
- **Restarting or a new game** is followed too: a jump to another round needs a
  few matching reads in a row, the next round needs two, so one misread doesn't
  move the overlay.
- **Keep the overlay off the counter.** Windows includes the overlay in the
  copied picture, so it moves aside when you switch automatic round on and
  shows *AUTO ?* if you drag it back over the counter.
- **Mark the counter again** after changing the game's resolution or window
  size, or moving its window.
- **Only while BTD6 is active.** Reading pauses whenever the active window's
  title is not `BloonsTD6`. If your game window has another title, set
  `auto_window_title` (see [Settings](#settings)); `""` reads all the time.

## Settings

Settings are saved automatically to `%APPDATA%\btd6-round-overlay\settings.json`
(on macOS `~/Library/Application Support/btd6-round-overlay/`, on Linux
`~/.config/btd6-round-overlay/`). You can edit the file while the overlay is closed:

```json
{
  "round_set": "default",
  "current_round": 63,
  "upcoming": 5,
  "opacity": 0.92,
  "scale": 1.0,
  "position": [1500, 24],
  "click_through": false,
  "auto_round": true,
  "auto_region": [1060, 18, 150, 40],
  "auto_window_title": "BloonsTD6",
  "global_hotkeys": true,
  "hotkeys": {
    "toggle_visibility": "Ctrl+Alt+Home",
    "next_round": "Ctrl+Alt+PgDown",
    "previous_round": "Ctrl+Alt+PgUp",
    "forward_10": "Ctrl+Alt+Shift+PgDown",
    "back_10": "Ctrl+Alt+Shift+PgUp",
    "go_to_round": "Ctrl+Alt+Insert",
    "toggle_click_through": "Ctrl+Alt+End"
  }
}
```

`auto_region` is the marked round counter as `[x, y, width, height]` in screen
pixels, or `null` if none is marked. `auto_window_title` is the window title
that automatic round waits for, ignoring spaces and case; `""` reads whatever
window is active.

Hotkeys use Qt's key names (`Ctrl+Alt+F9`, `Ctrl+Shift+K`, `Alt+PgDown` and so on).
Every hotkey needs Ctrl, Alt or Win, so it can't take over a key you type
normally. An empty string (`""`) disables a hotkey. If a value is invalid, the
overlay uses the default for it and logs a warning.

## Round data

| Set | File | Rounds |
|---|---|---|
| Default | `btd6_overlay/data/default.json` | 1–140, used by every mode except ABR |
| ABR (Alternate Bloons Rounds) | `btd6_overlay/data/abr.json` | 1–140 |

The data comes from [BloonsWiki](https://www.bloonswiki.com/)'s copies of the
game's round sets (CC BY-NC-SA 4.0; see
[btd6_overlay/data/SOURCES.md](btd6_overlay/data/SOURCES.md)). Rounds after 140
are randomly generated in freeplay, so no static data exists for them.

### How RBE and cash are worked out

The overlay calculates RBE and cash from the bloon groups, using the same rules
as BloonsWiki's round tables. The tests check every round of both sets against
the numbers the wiki publishes: all 280 rounds match.

- RBE counts every hit needed to pop a bloon and everything inside it.
- From round 81, bloons release one child instead of two. Ceramics become
  Super Ceramics with 60 health (120 if fortified).
- From round 81, MOAB-class health grows each round (+2% per round up to 100,
  then +5%, then +15%, and so on).
- Fortified doubles the health of Leads, Ceramics and MOAB-class bloons. A
  fortified MOAB-class bloon releases fortified children.
- Cash per pop drops from round 51 (50%), 61 (20%), 86 (10%), 101 (5%) and
  121 (4%). The round bonus is $100 + the round number.

Mode and difficulty effects are not included, for example Easy's weaker round-40
MOAB, CHIMPS' lack of income, or Half Cash.

### Updating the data after a game patch

```powershell
.venv\Scripts\python tools\fetch_rounds.py
.venv\Scripts\python -m unittest discover -s tests -t .
```

The script downloads the round sets and the wiki's published per-round numbers,
then rewrites `btd6_overlay/data/*.json` and `tests/fixtures/*.json`.

### Adding your own round sets

Put a `.json` file in `%APPDATA%\btd6-round-overlay\rounds\` (the menu item
*Open folder for extra round sets* opens it), or pass `--data-dir`. Then pick
*Reload round data* from the menu. A file whose `id` matches a bundled set
replaces that set.

```json
{
  "id": "my-challenge",
  "name": "My challenge",
  "rounds": [
    {"round": 1, "groups": [
      {"bloon": "Red", "count": 20, "start": 0, "duration": 17.5}
    ]},
    {"round": 2, "groups": [
      {"bloon": "Lead", "count": 4, "camo": true, "fortified": true},
      {"bloon": "Moab", "count": 1, "start": 5}
    ]}
  ]
}
```

- `bloon` can be `Red`, `Blue`, `Green`, `Yellow`, `Pink`, `Black`, `White`,
  `Purple`, `Lead`, `Zebra`, `Rainbow`, `Ceramic`, `Moab`, `Bfb`, `Zomg`, `Ddt` or
  `Bad`, in any case.
- `count`, `start` and `duration` are optional (defaults: 1, 0, 0).
- Rounds must be in order. Use `"first_round": N` if the set doesn't start at round 1.
- The game's own export layout also works as-is, for example
  `{"rounds": [{"bloonGroups": [{"bloon": "CeramicRegrowFortifiedCamo", "count": 4}]}]}`.
  So you can drop in any round set copied from a BloonsWiki `JSON:Bloons TD 6/Rounds/…` page.

A file with an error is skipped, and a message names the file, round and group.

## Development

```powershell
.venv\Scripts\python -m unittest discover -s tests -t .
```

The tests cover the data model (every bundled round against the wiki), the
settings file, the overlay window, the global hotkeys and automatic round
(parsing the counter text, the read filter, and the overlay following a
simulated game). GUI tests run on Qt's offscreen platform, so no windows
appear. One test runs Windows' real text recognition on drawn round counters
in a separate process; it is skipped on other systems.

```text
btd6_overlay/
  app.py           command line, tray icon, wiring
  overlay.py       the overlay window: header, cards, mouse, keyboard, menu, help
  widgets.py       painted round cards, bloon chips and icons
  data.py          round-set loading and validation
  bloons.py        bloon types, RBE and cash rules
  autoround.py     automatic round: screen copy, text recognition, read filter
  autoround_ui.py  marking the round counter: screen picker and preview dialog
  hotkeys.py       global hotkeys (Win32 RegisterHotKey)
  winutil.py       active window: focus back to the game, window title
  settings.py      settings file
  data/            bundled round sets (JSON)
tools/fetch_rounds.py   refreshes the data from BloonsWiki
tests/                  unit and GUI tests, wiki fixtures
```

## Legal

Bloons TD 6 is a trademark of Ninja Kiwi. This is an unofficial fan tool, not
affiliated with or endorsed by Ninja Kiwi or BloonsWiki. Round data is adapted
from BloonsWiki under
[CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/).
"# BTD6-predictor" 
