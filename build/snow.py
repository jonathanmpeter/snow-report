#!/usr/bin/env python3
"""Northeast snow report data pull. Prints a ranked table (and writes snow.json).
Sources: onthesnow.com state pages (resort-reported depth, open terrain, recent snow, 8-day snow forecast)
and api.met.no (about 9-10 days of temperature + precipitation at mid-mountain height).
Usage: python3 snow.py [outdir]"""
import json, math, re, subprocess, sys, datetime as dt
from concurrent.futures import ThreadPoolExecutor
from zoneinfo import ZoneInfo

HOME = (41.281, -73.498)          # Ridgefield, CT (for rough drive time)
MIN_RUNS = 20                     # ignore tiny hills
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
STATES = {"vermont": "VT", "new-hampshire": "NH", "maine": "ME", "new-york": "NY", "massachusetts": "MA"}
TZ = ZoneInfo("America/New_York")
GEO = {}   # slug -> [lat, lon, base_m, summit_m, [[report date, cm of snow], ...]], looked up from each resort's OnTheSnow page

def curl(url, ua=UA, tries=3):
    for _ in range(tries):
        p = subprocess.run(["curl", "-sS", "-m", "40", "-L", "--compressed", "-A", ua, url], capture_output=True)
        if p.returncode == 0 and len(p.stdout) > 500:
            return p.stdout.decode("utf-8", "replace")
    return ""

def next_payload(html):
    chunks = re.findall(r'self\.__next_f\.push\(\[1,("(?:[^"\\]|\\.)*")\]\)', html)
    return "".join(json.loads(c) for c in chunks)

def ots_state(region):
    s, out, dec = next_payload(curl(f"https://www.onthesnow.com/{region}/skireport")), {}, json.JSONDecoder()
    for m in re.finditer(r'\{"uuid":"\d+","title":', s):
        try: o, _ = dec.raw_decode(s[m.start():])
        except Exception: continue
        if "snow" in o and "forecast" in o: out[o["slug"]] = o
    return out

# Indy Pass resorts in these five states, as listed on OnTheSnow's Indy Pass page. Used when that page cannot be read.
INDY_FALLBACK = """big-squaw-mountain-ski-resort black-mountain-of-maine camden-snow-bowl lost-valley mt-abram-ski-resort saddleback-inc
berkshire-east bousquet-ski-area black-mountain cannon-mountain dartmouth-skiway king-pine pats-peak ragged-mountain-resort tenney-mountain
waterville-valley whaleback-mountain belleayre buffalo-ski-club-ski-area catamount-ski-ride-area dry-hill-ski-area gore-mountain greek-peak
hunt-hollow-ski-club maple-ski-ridge peekn-peak snow-ridge swain titus-mountain west-mountain whiteface-mountain-resort bolton-valley
burke-mountain jay-peak magic-mountain smugglers-notch-resort suicide-six""".split()
INDY_DISCOUNT = {"whiteface-mountain-resort", "gore-mountain", "belleayre"}   # partner mountains: discounted tickets, not free days

def indy_slugs():
    s, found, dec = next_payload(curl("https://www.onthesnow.com/indy-pass/skireport")), set(), json.JSONDecoder()
    for m in re.finditer(r'\{"uuid":"\d+","title":', s):
        try: o, _ = dec.raw_decode(s[m.start():])
        except Exception: continue
        if isinstance(o.get("region"), str) and o["region"] in STATES and re.fullmatch(r"[a-z0-9-]+", o.get("slug") or ""): found.add(o["slug"])
    return found if len(found) >= 15 else set(INDY_FALLBACK)

def geo_lookup(region, slug):
    s = next_payload(curl(f"https://www.onthesnow.com/{region}/{slug}/skireport"))
    try:
        lat = re.search(r'"latitude":(-?[\d.]+)', s).group(1); lon = re.search(r'"longitude":(-?[\d.]+)', s).group(1)
        e = re.search(r'"elevation":\{"summit":([\d.]+|null),"verticalDrop":[^,]+,"base":([\d.]+|null)\}', s)
        try: recent = sorted([str(x["date"])[:10], x.get("snow") or 0] for x in json.loads(re.search(r'"recent":(\[[^\]]*\])', s).group(1)))
        except Exception: recent = []    # daily snowfall the resort reported: [report date, cm], oldest first
        return [lat, lon, "" if e.group(2) == "null" else e.group(2), "" if e.group(1) == "null" else e.group(1), recent]
    except Exception:
        return None

def inch(cm): return None if cm is None else cm / 2.54
def f(c): return c * 9 / 5 + 32

def forecast(lat, lon, alt):
    """Daily snow (in), rain (in), high/low (F) at the given height, from api.met.no."""
    url = f"https://api.met.no/weatherapi/locationforecast/2.0/complete?lat={float(lat):.4f}&lon={float(lon):.4f}"
    if alt: url += f"&altitude={int(alt)}"
    raw = curl(url, ua="ne-snow-report/1.0")
    if not raw: return None
    days, covered = {}, None
    for e in json.loads(raw)["properties"]["timeseries"]:
        t = dt.datetime.fromisoformat(e["time"].replace("Z", "+00:00")); d = e["data"]
        if covered and t < covered: continue
        now = d["instant"]["details"]["air_temperature"]
        wind = max(d["instant"]["details"].get("wind_speed", 0) * 2.237, d["instant"]["details"].get("wind_speed_of_gust", 0) * 2.237 * 0.6)
        if "next_1_hours" in d: hrs, det = 1, d["next_1_hours"]["details"]; lo = hi = now
        elif "next_6_hours" in d:
            hrs, det = 6, d["next_6_hours"]["details"]
            lo, hi = det.get("air_temperature_min", now), det.get("air_temperature_max", now)
        else: continue
        covered = t + dt.timedelta(hours=hrs)
        mm, tm = det.get("precipitation_amount", 0) or 0, (lo + hi) / 2
        snow_frac = 1 if tm <= 0 else 0 if tm >= 2 else (2 - tm) / 2
        ratio = 1.5 if tm <= -9 else 1.2 if tm <= -4 else 1.0 if tm <= 0 else 0.8   # cm of snow per mm of water
        day = days.setdefault(t.astimezone(TZ).date(), {"snow": 0, "rain": 0, "hi": -99, "lo": 99, "hrs": 0, "wind": 0})
        day["snow"] += mm * snow_frac * ratio / 2.54; day["rain"] += mm * (1 - snow_frac) / 25.4
        day["wind"] = max(day["wind"], wind)
        day["hi"], day["lo"], day["hrs"] = max(day["hi"], f(hi)), min(day["lo"], f(lo)), day["hrs"] + hrs
    return [dict(date=k, **v) for k, v in sorted(days.items()) if v["hrs"] >= 12]

def analyse(slug, o, st, indy=0):
    g = geo_lookup(o["region"], slug) or GEO.get(slug)
    if not g: return None
    GEO[slug] = g
    lat, lon, base_m, summit_m = g[:4]
    mid = (float(base_m) + float(summit_m)) / 2 if base_m and summit_m else None
    days = forecast(lat, lon, mid)
    if not days: return None
    sn = o["snow"]; depths = [inch(sn.get(k)) for k in ("base", "middle", "summit") if sn.get(k)]
    runs, lifts = o["runs"], o["lifts"]
    pct = runs.get("openPercent") or (100 * runs["open"] / runs["total"] if runs.get("open") and runs.get("total") else 0)
    snow, rain = sum(d["snow"] for d in days), sum(d["rain"] for d in days)
    # a "wreck" day = meaningful rain, or a real thaw at mid-mountain (it then refreezes into ice)
    wreck = [i for i, d in enumerate(days) if d["rain"] >= 0.1 or d["hi"] >= 40]
    early = [i for i in wreck if i < 6]                      # later ones are low-confidence and after most trips
    fresh = sum(d["snow"] for d in days[(early[-1] + 1) if early else 0:])
    depth = sum(depths) / len(depths) if depths else 0
    last72 = inch(sn.get("last72") or 0)
    l24, l48 = inch(sn.get("last24") or 0), inch(sn.get("last48") or 0)
    rec = {x[0]: inch(x[1]) for x in (g[4] if len(g) > 4 else []) if isinstance(x, list) and len(x) == 2}   # report date -> inches
    if not rec:                                                                                     # no daily history: only the last 3 report days are known
        try: u = dt.date.fromisoformat((o.get("updatedAt") or "")[:10])
        except Exception: u = None
        if u: rec = {str(u): l24, str(u - dt.timedelta(days=1)): max(0, l48 - l24), str(u - dt.timedelta(days=2)): max(0, last72 - max(l48, l24))}
    d0 = days[0]["date"]                                                                            # first forecast day (today, on a morning run)
    past = [round(rec[k], 1) if (k := str(d0 - dt.timedelta(days=b))) in rec else None for b in range(7, 0, -1)]   # each report on its own date; None = no report
    rep0 = round(rec[str(d0)], 1) if str(d0) in rec else None                                       # the report dated the first forecast day, if posted yet
    week = {str(d["date"]) for d in days[:7]}                                                       # the page shows 7 days back + 7 ahead
    ots7 = inch(sum(x["snow"] or 0 for x in o["forecast"] if x.get("date") in week))
    weighted = sum(d["snow"] * (1 if i < 4 else 0.5) for i, d in enumerate(days))   # near-term snow counts double
    penalty = sum((1 if i < 6 else 0.5) * (60 * d["rain"] + (4 * min(1.5, (d["hi"] - 32) / 10) if d["hi"] >= 36 else 0)) for i, d in enumerate(days))
    score = (40 * min(weighted, 16) / 16 * (1 - 0.6 * (snow - fresh) / snow if snow else 1) + 15 * min(depth, 30) / 30
             + 20 * min(pct, 60) / 60 + 10 * min(last72, 8) / 8 - min(35, penalty))
    R = 3959; la1, lo1, la2, lo2 = map(math.radians, (*HOME, float(lat), float(lon)))
    miles = 2 * R * math.asin(math.sqrt(math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2))
    return dict(name=o["title_short"], st=st, slug=slug, path=f'{o["region"]}/{slug}', open=o["status"]["openFlag"] == 1, score=round(score),
                drive_h=round(miles * 1.3 / 58 * 2) / 2, snow_fc=round(snow, 1), ots_fc=round(inch(sum(x["snow"] or 0 for x in o["forecast"])), 1),
                rain=round(rain, 2), thaw_days=sum(1 for d in days if d["hi"] >= 36), wreck_days=[str(days[i]["date"]) for i in wreck],
                fresh_after=round(fresh, 1), depth=("-".join(str(round(x)) for x in sorted({depths[0], depths[-1]})) if depths else "?"),
                last72=round(last72, 1), runs=f'{runs.get("open") or 0}/{runs.get("total") or "?"}', pct=round(pct),
                lifts=f'{lifts.get("open") or 0}/{lifts.get("total") or "?"}', updated=(o.get("updatedAt") or "")[:10],
                days=[dict(date=str(d["date"]), snow=round(d["snow"], 1), rain=round(d["rain"], 2), hi=round(d["hi"]), lo=round(d["lo"]), wind=round(d["wind"])) for d in days],
                lat=float(lat), lon=float(lon), base_in=round(depths[0]) if depths else None, top_in=round(depths[-1]) if depths else None,
                indy=indy, small=(runs.get("total") or 0) < MIN_RUNS, past=past, rep0=rep0, fc7=round(sum(d["snow"] for d in days[:7]), 1), ots7=round(ots7, 1))

def main():
    out = sys.argv[1] if len(sys.argv) > 1 else "."
    try: GEO.update(json.load(open(f"{out}/geo.json")))
    except Exception: pass
    jobs, skipped, indy = [], [], indy_slugs()
    for region, st in STATES.items():
        res = ots_state(region)
        if not res: skipped.append(f"{st}: state page failed")
        for slug, o in res.items():
            tag = 2 if slug in INDY_DISCOUNT and slug in indy else 1 if slug in indy else 0
            if (o["runs"].get("total") or 0) >= MIN_RUNS or tag: jobs.append((slug, o, st, tag))   # small hills only if they take the Indy Pass
    with ThreadPoolExecutor(4) as ex: rows = list(ex.map(lambda j: analyse(*j), jobs))
    skipped += [j[1]["title_short"] for j, r in zip(jobs, rows) if not r]
    rows = sorted([r for r in rows if r], key=lambda r: -r["score"])
    json.dump(rows, open(f"{out}/snow.json", "w"), indent=1); json.dump(GEO, open(f"{out}/geo.json", "w"))
    # compact copy for the report web page (only the fields the page shows)
    page = {"updated": max(r["updated"] for r in rows), "days": [d["date"] for d in rows[0]["days"][:7]], "resorts": [
        {"n": r["name"], "st": r["st"], "o": int(r["open"]), "s": r["score"], "dr": r["drive_h"], "fc": r["fc7"], "ots": r["ots7"], "p": r["past"], "p0": r["rep0"], "i": r["indy"], "sm": int(r["small"]),
         "b": r["base_in"], "t": r["top_in"], "pct": r["pct"], "lat": round(r["lat"], 3), "lon": round(r["lon"], 3), "u": r["path"],
         "d": [[d["snow"], d["rain"], d["hi"], d["lo"], d["wind"]] for d in r["days"][:7]]} for r in rows]}
    json.dump(page, open(f"{out}/data.json", "w"), separators=(",", ":"))
    rows = [r for r in rows if not r["small"]]            # the printed ranking keeps to ski areas with 20+ trails
    span = rows[0]["days"]; print(f"Forecast window: {span[0]['date']} to {span[-1]['date']} ({len(span)} days). Temps/snow at mid-mountain. Inches, deg F.")
    print("[Indy] after a name = the resort takes the Indy Pass; [Indy, discount only] = partner mountain, discounted tickets rather than free days.")
    print("Score | Resort (state, ~drive hrs) | snow fcst (met.no / OnTheSnow 8d) | rain | thaw days | fresh snow after last thaw/rain | depth | last 72h | runs open | lifts")
    for group, title in ((True, "OPEN"), (False, "NOT OPEN / LIMITED (not ranked)")):
        print(f"\n== {title} ==")
        for r in [r for r in rows if r["open"] == group]:
            print(f'{r["score"]:>3} | {r["name"]}{" [Indy]" if r["indy"] == 1 else " [Indy, discount only]" if r["indy"] == 2 else ""} ({r["st"]}, ~{r["drive_h"]}h) | {r["snow_fc"]}" / {r["ots_fc"]}" | {r["rain"]}" | {r["thaw_days"]} | {r["fresh_after"]}" | {r["depth"]}" | {r["last72"]}" | {r["runs"]} ({r["pct"]}%) | {r["lifts"]}')
    print("\n== DAY BY DAY, top 20 open (date: snow in / rain in, high/low F; * = rain or thaw day) ==")
    for r in [r for r in rows if r["open"]][:20]:
        print(f'{r["name"]}: ' + "; ".join(f'{d["date"][5:]}{"*" if d["date"] in r["wreck_days"] else ""}: {d["snow"]}/{d["rain"]}, {d["hi"]}/{d["lo"]}' for d in r["days"]))
    if skipped: print("\nSkipped (no data):", ", ".join(skipped))

if __name__ == "__main__":
    main()
