"""
Turns raw GPS-logger CSVs (GPSLogger for Android's export format, or
anything with the same lat/lon/timestamp_ms/time/speed/elevation/annotation
columns) into editor_data.json + meta.json for route_editor.html.

Distance is computed from GPS coordinates (haversine) rather than trusting
the logger's own cumulative `distance` column, which some loggers reset to 0
every time logging is stopped and restarted. Steps that imply an unrealistic
speed (see MAX_PLAUSIBLE_MS below) are treated as GPS glitches and excluded
from the running total.

Two layers per track, in order of precedence, both under data/:
  data/<name>.csv           the raw export -- never written to by this
                             script, always the fallback source.
  data/<name>_cleaned.csv    an optional, finalized override in the same CSV
                             schema as the raw file, sitting next to it (not
                             a further subfolder, so both can be open at once
                             in tools that key off filename alone -- Excel
                             won't open two files named identically even
                             from different folders). If present, it's what
                             downstream tools should read instead of the raw
                             file. Create one with
                             `python build_data.py --bake <name>` (applies
                             that track's corrections/<name>.json -- anchors
                             and deletions drawn in route_editor.html -- to
                             the raw CSV, including materializing dropped
                             pins as real rows, and writes the result here).
                             It's only created once: a plain --bake leaves
                             an existing cleaned file alone, since it may
                             have hand edits of its own by now -- hand-edit
                             it directly any time, or drop in your own CSV,
                             and everything downstream just reads whatever
                             is there. Pass --force to actually discard it
                             and regenerate from raw + corrections.json.

The route editor always works from the RAW file regardless of whether a
cleaned one exists (see build_editor_data) -- it's the tool you use to
*produce* a cleaned file, so it should never start from an already-smoothed
version of itself.

Usage:
  python build_data.py              build editor_data.json + meta.json from
                                     every data/*.csv (excluding *_cleaned.csv)
  python build_data.py --bake NAME  bake data/NAME_cleaned.csv from
                                     corrections/NAME.json
  python build_data.py --bake all   bake every track that has a
                                     corrections/*.json
  ... --force                       with --bake, overwrite an existing
                                     cleaned file instead of leaving it alone

Run this after adding a new CSV or a new corrections file, then open
route_editor.html.
"""
import csv, glob, json, math, os, sys, datetime

BASE = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE, "data")
CORRECTIONS_DIR = os.path.join(BASE, "corrections")

MAX_PLAUSIBLE_MS = 15.0  # ~54 km/h -- above this, a GPS step is treated as a glitch. Raise this if your data legitimately moves faster (e.g. driving/flying logs).


def discover_tracks():
    """Every data/*.csv except *_cleaned.csv, sorted by filename."""
    names = []
    for path in sorted(glob.glob(os.path.join(DATA_DIR, "*.csv"))):
        base = os.path.splitext(os.path.basename(path))[0]
        if base.endswith("_cleaned"):
            continue
        names.append(base)
    return names


def haversine_m(lat1, lon1, lat2, lon2):
    R = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlmb = math.radians(lon2 - lon1)
    a = math.sin(dphi/2)**2 + math.cos(p1)*math.cos(p2)*math.sin(dlmb/2)**2
    return 2*R*math.asin(math.sqrt(a))


_EPOCH = datetime.datetime(1970, 1, 1, tzinfo=datetime.timezone.utc)


def _ms_from_time_str(time_str):
    dt = datetime.datetime.strptime(time_str, '%Y-%m-%dT%H:%M:%S.%fZ').replace(tzinfo=datetime.timezone.utc)
    return round((dt - _EPOCH).total_seconds() * 1000)


def _read_valid_rows(path):
    with open(path, newline='', encoding='utf-8') as fh:
        reader = csv.DictReader(fh)
        fieldnames = reader.fieldnames
        rows = []
        for row in reader:
            try:
                float(row['lat']); float(row['lon'])
            except (TypeError, ValueError):
                continue
            # A logger's own timestamp_ms can come back corrupted -- e.g.
            # opening the CSV in a spreadsheet tool that rounds every row's
            # large integer to the same 6-digit scientific-notation value on
            # save. Recompute from the ISO `time` string instead of trusting
            # the raw column (verified byte-identical against known-good
            # files), so the whole pipeline is immune to that either way.
            try:
                row['timestamp_ms'] = str(_ms_from_time_str(row['time']))
            except (ValueError, KeyError):
                pass  # leave as-is; downstream int() will surface a real problem
            rows.append(row)
    return rows, fieldnames


def load_rows(name):
    """Prefer <name>_cleaned.csv (a finalized override) over the raw
    <name>.csv. Returns (rows, used_cleaned)."""
    cleaned_path = os.path.join(DATA_DIR, f"{name}_cleaned.csv")
    used_cleaned = os.path.exists(cleaned_path)
    src_path = cleaned_path if used_cleaned else os.path.join(DATA_DIR, f"{name}.csv")
    rows, _ = _read_valid_rows(src_path)
    return rows, used_cleaned


def _load_corrections_payload(name):
    path = os.path.join(CORRECTIONS_DIR, f"{name}.json")
    if not os.path.exists(path):
        return None
    return json.load(open(path, encoding="utf-8"))


def bake_cleaned(name, force=False):
    """Apply corrections/<name>.json to the raw CSV and write the result to
    data/<name>_cleaned.csv the FIRST time. After that the cleaned file is
    yours -- a plain --bake leaves it alone rather than silently
    regenerating over hand edits. Pass force=True to discard it and rebuild
    from raw + corrections.json again."""
    out_path = os.path.join(DATA_DIR, f"{name}_cleaned.csv")
    if os.path.exists(out_path) and not force:
        print(f"  {name}: {name}_cleaned.csv already exists -- leaving it alone (it may have hand edits "
              f"of its own now). Pass --force to discard it and regenerate from raw + corrections.json.")
        return
    raw_path = os.path.join(DATA_DIR, f"{name}.csv")
    if not os.path.exists(raw_path):
        print(f"  {name}: no such file {os.path.basename(raw_path)} -- pass just the track name, e.g. --bake {name}")
        return
    rows, fieldnames = _read_valid_rows(raw_path)
    rows, summary = apply_corrections(rows, name)
    if summary is None:
        print(f"  {name}: no corrections/{name}.json found (or fewer than 2 anchors) -- nothing to bake")
        return
    with open(out_path, "w", newline='', encoding='utf-8') as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    print(f"  {name}: baked {summary} -> data/{name}_cleaned.csv")


def _interp_original_field(rows, times, t, field):
    """Linearly interpolate a numeric CSV field at time `t` from the two
    ORIGINAL (pre-correction) rows bracketing it -- used to give a dropped
    pin a plausible elevation/speed even though it was never actually
    logged."""
    def val(i):
        try:
            return float(rows[i][field])
        except (TypeError, ValueError):
            return 0.0
    for i in range(1, len(rows)):
        if times[i-1] <= t <= times[i]:
            frac = (t - times[i-1]) / max(times[i] - times[i-1], 1e-6)
            return val(i-1) + (val(i) - val(i-1)) * frac
    return val(0) if t <= times[0] else val(len(rows)-1)


def _format_time(ts_ms):
    dt = datetime.datetime.fromtimestamp(ts_ms / 1000, tz=datetime.timezone.utc)
    return dt.strftime('%Y-%m-%dT%H:%M:%S.') + f"{ts_ms % 1000:03d}Z"


def _synthetic_row(fieldnames, rows, times, t0_ms, t, lat, lon):
    """Build a full CSV row for a dropped pin, so it shows up as a real,
    visible point in the cleaned CSV -- not just an invisible guide that
    only nudges nearby points."""
    row = {k: '' for k in fieldnames}
    ts_ms = t0_ms + round(t * 1000)
    if 'time' in row:
        row['time'] = _format_time(ts_ms)
    if 'timestamp_ms' in row:
        row['timestamp_ms'] = str(ts_ms)
    row['lat'] = str(lat)
    row['lon'] = str(lon)
    if 'elevation' in row:
        row['elevation'] = str(round(_interp_original_field(rows, times, t, 'elevation'), 1))
    if 'speed' in row:
        row['speed'] = str(round(_interp_original_field(rows, times, t, 'speed'), 2))
    if 'provider' in row:
        row['provider'] = 'synthetic'
    return row


def apply_corrections(rows, name):
    """Apply route_editor.html output: drop deleted points outright, then
    straight-line-interpolate the rest between anchors (either an existing
    point, referenced by `idx`, or a dropped pin with an explicit `t`/`lat`/
    `lon`) to smooth out jitter while leaving timestamps/speed untouched.
    Dropped pins are materialized as their own rows (see _synthetic_row),
    not just used as invisible interpolation guides.

    Anchor/point times are relative seconds since the track's first row --
    the same convention route_editor.html uses for `pts[i][0]` -- so a
    dropped pin's `t` (the midpoint of its two neighbours at insertion time)
    lines up with this without needing to pass timestamps back and forth.
    """
    path = os.path.join(CORRECTIONS_DIR, f"{name}.json")
    if not os.path.exists(path):
        return rows, None
    payload = json.load(open(path, encoding="utf-8"))
    deleted = set(payload.get("deleted", []))
    anchor_specs = payload.get("anchors", [])
    t0_ms = int(rows[0]['timestamp_ms'])
    times = [(int(r['timestamp_ms']) - t0_ms) / 1000.0 for r in rows]

    if len(anchor_specs) < 2:
        summary = f"{len(deleted)} deleted, no smoothing (need 2+ anchors)" if deleted else None
        return [r for i, r in enumerate(rows) if i not in deleted], summary

    fieldnames = list(rows[0].keys())
    orig_lats = [float(r['lat']) for r in rows]
    orig_lons = [float(r['lon']) for r in rows]
    lats, lons = list(orig_lats), list(orig_lons)

    waypoints = []
    for spec in anchor_specs:
        if "idx" in spec:
            i = spec["idx"]
            waypoints.append((times[i], orig_lats[i], orig_lons[i]))
        else:
            waypoints.append((spec["t"], spec["lat"], spec["lon"]))

    # Only straighten a stretch if the ORIGINAL path there isn't drastically
    # longer than the straight line between its two bracketing anchors.
    # Without this, a gap between the last anchor you actually marked and
    # the mandatory last-point-of-the-track anchor -- which can be far apart
    # in time but close together in space on a loop track -- would silently
    # swallow the entire unedited middle of the track into one straight line.
    MAX_SMOOTH_RATIO = 3.0
    segments = []  # (t0, la0, lo0, t1, la1, lo1, smoothable)
    for (t0, la0, lo0), (t1, la1, lo1) in zip(waypoints, waypoints[1:]):
        straight = haversine_m(la0, lo0, la1, lo1)
        raw = sum(haversine_m(orig_lats[i-1], orig_lons[i-1], orig_lats[i], orig_lons[i])
                  for i in range(1, len(rows)) if t0 < times[i] <= t1)
        smoothable = straight < 1.0 or raw <= straight * MAX_SMOOTH_RATIO
        segments.append((t0, la0, lo0, t1, la1, lo1, smoothable))

    for i in range(len(rows)):
        if i in deleted:
            continue
        t = times[i]
        seg = next((s for s in segments if s[0] <= t <= s[3]), None)
        if seg is None or not seg[6]:
            continue  # before the first anchor, after the last, or too long a gap -- leave as logged
        t0, la0, lo0, t1, la1, lo1, _ = seg
        frac = (t - t0) / max(t1 - t0, 1e-6)
        lats[i] = la0 + (la1 - la0) * frac
        lons[i] = lo0 + (lo1 - lo0) * frac

    n_skipped = sum(1 for s in segments if not s[6])
    timed_rows = []
    for i, r in enumerate(rows):
        if i in deleted:
            continue
        r = dict(r)
        r['lat'] = str(lats[i])
        r['lon'] = str(lons[i])
        timed_rows.append((times[i], r))

    # Dropped pins become real rows too, inserted at their place in the
    # timeline, so they're actually visible -- not just an invisible nudge
    # applied to whichever logged points happened to be nearby.
    n_synth = 0
    for spec in anchor_specs:
        if "idx" in spec:
            continue
        n_synth += 1
        t = spec["t"]
        timed_rows.append((t, _synthetic_row(fieldnames, rows, times, t0_ms, t, spec["lat"], spec["lon"])))

    timed_rows.sort(key=lambda x: x[0])
    out_rows = [r for _, r in timed_rows]

    summary = f"{len(anchor_specs)} anchors ({n_synth} dropped pins), {len(deleted)} deleted"
    if n_skipped:
        summary += f", {n_skipped} gap(s) left unsmoothed (path there is >{MAX_SMOOTH_RATIO:g}x the straight line)"
    return out_rows, summary


def _points_and_annotations(rows):
    t0 = int(rows[0]['timestamp_ms'])
    pts, cum, prev, prev_t, skipped = [], 0.0, None, None, 0
    for row in rows:
        t_ms = int(row['timestamp_ms'])
        t = (t_ms - t0) / 1000.0
        lat, lon = float(row['lat']), float(row['lon'])
        speed = float(row['speed'] or 0)
        ele = float(row['elevation'] or 0)
        if prev is not None:
            step = haversine_m(prev[0], prev[1], lat, lon)
            dt = max((t_ms - prev_t) / 1000.0, 0.001)
            if step / dt <= MAX_PLAUSIBLE_MS:
                cum += step
            else:
                skipped += 1
        prev, prev_t = (lat, lon), t_ms
        pts.append([round(t, 1), round(lat, 6), round(lon, 6), round(cum, 4), round(speed, 2), round(ele, 1)])

    annos = []
    for row in rows:
        ann = (row.get('annotation') or '').strip()
        if not ann:
            continue
        t = (int(row['timestamp_ms']) - t0) / 1000.0
        bi = min(range(len(pts)), key=lambda i: abs(pts[i][0] - t))
        annos.append({"t": round(t, 1), "lat": float(row['lat']), "lon": float(row['lon']),
                      "dist": pts[bi][3], "text": ann})
    return pts, annos, cum, skipped


def build_editor_track(name):
    """Always <name>.csv as logged, ignoring any <name>_cleaned.csv override
    -- feeds route_editor.html, which should always start from what was
    actually recorded rather than an already-smoothed version of itself."""
    rows, _ = _read_valid_rows(os.path.join(DATA_DIR, f"{name}.csv"))
    pts, annos, _, _ = _points_and_annotations(rows)
    return {"points": pts, "annotations": annos}


def build_meta(tracks):
    meta = []
    for name in tracks:
        rows, _ = _read_valid_rows(os.path.join(DATA_DIR, f"{name}.csv"))
        first_time = rows[0].get('time', '') if rows else ''
        meta.append({"id": name, "label": name, "firstTime": first_time})
    return meta


if __name__ == "__main__":
    tracks = discover_tracks()
    if not tracks:
        print(f"No CSVs found in {DATA_DIR}. Drop a GPS log there (see README) and run this again.")
        sys.exit(1)

    if len(sys.argv) >= 2 and sys.argv[1] == "--bake":
        rest = sys.argv[2:]
        force = "--force" in rest
        rest = [a for a in rest if a != "--force"]
        arg = rest[0] if rest else "all"
        if arg.endswith(".json"):
            arg = arg[:-len(".json")]
        targets = tracks if arg == "all" else [arg]
        print("Baking <name>_cleaned.csv from corrections/<name>.json "
              + ("(--force: overwriting any existing cleaned files) ..." if force else "(existing cleaned files are left alone; add --force to overwrite) ..."))
        for name in targets:
            bake_cleaned(name, force=force)
        print("Done. Re-run without --bake to rebuild editor_data.json / meta.json.")
    else:
        print(f"Building editor_data.json / meta.json from {len(tracks)} track(s) in data/ ...")
        editor_tracks = {}
        for name in tracks:
            editor_tracks[name] = build_editor_track(name)
            print(f"  {name}: {len(editor_tracks[name]['points'])} pts, "
                  f"{len(editor_tracks[name]['annotations'])} annotation(s)")
        meta = build_meta(tracks)
        json.dump(editor_tracks, open(os.path.join(BASE, "editor_data.json"), "w"), separators=(",", ":"))
        json.dump(meta, open(os.path.join(BASE, "meta.json"), "w"), indent=2)
        print("Done. Open route_editor.html (after running render_html.py) to start editing.")
