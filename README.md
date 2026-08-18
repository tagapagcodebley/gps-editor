# GPS Route Editor

A browser-based tool for cleaning up noisy GPS tracks logged as CSV. Load a
track, mark the corners that are actually real, delete points that are
obviously GPS noise, drop a new pin anywhere the true path should have gone
but no GPS point landed exactly there — then export a corrected version of
the file.

It runs entirely as a static HTML page (Leaflet + vanilla JS) with a small
Python build step. No server, no framework, no dependencies to install
beyond Python's standard library.

Built originally for [GPSLogger for Android](https://github.com/mendhak/gpslogger)
exports, but works with any CSV that has `lat`, `lon`, `timestamp_ms` (or a
parseable ISO `time` column), `speed`, and `elevation` columns — GPX-derived
CSVs, other logging apps, etc. Extra columns are preserved untouched.

## Why

Consumer GPS logs are noisy: a few points scattered off the real path near
stops, an occasional multi-hundred-meter teleport from a bad fix, corners
that get rounded off because the logger didn't sample fast enough. Snapping
everything to a road network is overkill (and wrong if you weren't on a
road). This tool does the minimum useful thing instead: you tell it which
points are real corners, it straightens the path between them, and it
leaves everything else exactly as logged.

## Quick start

```bash
git clone <this-repo>
cd gps-route-editor
python build_data.py      # reads data/*.csv, writes editor_data.json + meta.json
python render_html.py     # bakes those into route_editor.html
```

Open `route_editor.html` in a browser. A `sample_loop.csv` is included in
`data/` (a synthetic loop, not a real GPS log) so there's something to try
immediately.

To use your own tracks, drop CSVs into `data/` and re-run both commands.

## How editing works

- **Left-click** a grey point to mark it as a real corner (it becomes a
  numbered pin). Click again to unmark it.
- **Right-click** a point to delete it outright — for a single bad GPS fix.
  It's excluded entirely, not just skipped as a corner.
- **Click a line** between two corners to drop a new draggable pin exactly
  where you click, then drag it onto the true corner. It doesn't have to
  sit on an existing GPS point — useful when the real corner falls between
  two logged samples.
- **Right-click a dropped pin** to remove it.

The map shows two kinds of lines between corners:

- **Solid blue** — every point on that stretch will be pulled onto the
  straight line between its two corners once you export and bake.
  Timestamps and logged speed are left untouched; only position moves.
- **Dashed grey** — the original path there is more than 3x longer than a
  straight line would be, so it's left exactly as logged instead. This is
  what stops a stray pair of far-apart corners from silently flattening a
  big chunk of a track that curves.

Nothing is marked by default — not even the first or last point of the
track — so anything you haven't bracketed with two corners of your own is
left untouched. Nothing loads automatically either: switching to a track
you've edited before doesn't bring back old corrections unless you
explicitly load them.

## Saving your edits

Click **Export** to save the current track's corrections as JSON. Two ways
this can happen:

- **Direct save (Chrome/Edge only, needs `localhost` or `https`)** — click
  **Connect corrections/ folder** once to grant the page write access via
  the File System Access API. After that, Export overwrites
  `corrections/<name>.json` in place every time, and **Load saved
  corrections for this track** pulls it back up if you revisit later. This
  doesn't work over a plain double-clicked `file://` page — that's a
  browser security restriction, not a bug — so if `Connect` says it's
  unavailable, run a local server instead:
  ```bash
  python -m http.server 8000
  ```
  and open `http://localhost:8000/route_editor.html`.
- **Download fallback** — if direct save isn't available, Export downloads
  the JSON instead. Move it into `corrections/<name>.json` yourself.

## Turning corrections into a cleaned CSV

```bash
python build_data.py --bake <name>
```

reads `corrections/<name>.json`, applies it to `data/<name>.csv`, and
writes `data/<name>_cleaned.csv` — a full CSV in the same schema as the
original, including dropped pins as real rows (with interpolated
elevation/speed, so they're visible points, not just an invisible nudge to
their neighbors).

**This only happens once.** If `<name>_cleaned.csv` already exists, a plain
`--bake` leaves it alone — it might have hand edits of its own by now.
From that point on, the cleaned file is yours: edit it directly in a text
editor or spreadsheet tool, or drop in a completely different CSV, and any
downstream tool built on this pipeline's `load_rows()` picks up whatever's
actually there. Pass `--force` if you genuinely want to discard the current
cleaned file and regenerate it from the raw CSV and corrections again:

```bash
python build_data.py --bake <name> --force
```

The route editor itself always works from the *raw* CSV, never the cleaned
one — it's the tool you use to produce a cleaned file, so it shouldn't
start from an already-smoothed version of itself.

## Loading an arbitrary CSV

Besides the tracks in `data/`, the page has a **Load any CSV** file picker
that parses a file client-side for a one-off editing session — nothing is
written to disk until you export. If the filename matches a track that's
already in `data/`, it switches to that track's real tab instead of making
a duplicate (so corrections always end up in the right file).

## Known limitations

- Direct folder save needs a Chromium browser and a secure context
  (`localhost`/`https`); Safari/Firefox and plain `file://` fall back to
  downloading the JSON.
- The "3x straight-line" smoothing threshold is a fixed heuristic
  (`MAX_SMOOTH_RATIO` in `build_data.py`), not configurable from the UI —
  edit the constant if your tracks need something different.
- No undo — `Ctrl+Z`-style history isn't implemented. Clear all anchors and
  start over, or don't export until you're happy.

## License

MIT — see [LICENSE](LICENSE).
