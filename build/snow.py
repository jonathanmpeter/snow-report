#!/usr/bin/env python3
"""Northeast snow report data pull. Prints a ranked table (and writes snow.json).
Sources: onthesnow.com state pages (resort-reported depth, open terrain, recent snow, 8-day snow forecast),
api.met.no (about 9-10 days of temperature + precipitation at mid-mountain height) and
api.open-meteo.com (the past ten days' highs and lows at mid-mountain, for the thaw checks in the score).
Usage: python3 snow.py [outdir]"""
import json, math, os, re, subprocess, sys, time, datetime as dt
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
    days, covered, frep = {}, None, {}
    for e in json.loads(raw)["properties"]["timeseries"]:
        t = dt.datetime.fromisoformat(e["time"].replace("Z", "+00:00")); d = e["data"]
        if covered and t < covered: continue
        now = d["instant"]["details"]["air_temperature"]
        wind = max(d["instant"]["details"].get("wind_speed", 0) * 2.237, d["instant"]["details"].get("wind_speed_of_gust", 0) * 2.237 * 0.6)
        gust = (d["instant"]["details"].get("wind_speed_of_gust") or d["instant"]["details"].get("wind_speed", 0) * 1.7) * 2.237   # mph; met.no has no gust figure for the US, so this is an estimate (used only if Open-Meteo fails)
        if "next_1_hours" in d: hrs, det = 1, d["next_1_hours"]["details"]; lo = hi = now
        elif "next_6_hours" in d:
            hrs, det = 6, d["next_6_hours"]["details"]
            lo, hi = det.get("air_temperature_min", now), det.get("air_temperature_max", now)
        else: continue
        covered = t + dt.timedelta(hours=hrs)
        mm, tm = det.get("precipitation_amount", 0) or 0, (lo + hi) / 2
        snow_frac = 1 if tm <= 0 else 0 if tm >= 2 else (2 - tm) / 2
        ratio = 1.5 if tm <= -9 else 1.2 if tm <= -4 else 1.0 if tm <= 0 else 0.8   # cm of snow per mm of water
        day = days.setdefault(t.astimezone(TZ).date(), {"snow": 0, "rain": 0, "hi": -99, "lo": 99, "hrs": 0, "wind": 0, "dhi": None, "gust": None, "drain": 0})
        h0 = t.astimezone(TZ).hour
        if h0 < 16 and h0 + hrs > 8:                                   # skiing hours, 8 am to 4 pm
            day["dhi"] = max(f(hi), day["dhi"] if day["dhi"] is not None else -99); day["gust"] = max(gust, day["gust"] or 0)
            day["drain"] += mm * (1 - snow_frac) / 25.4
        day["snow"] += mm * snow_frac * ratio / 2.54; day["rain"] += mm * (1 - snow_frac) / 25.4
        rd = str((t.astimezone(TZ) + dt.timedelta(hours=18)).date())    # snow from 6 am one day to 6 am the next shows up in that next morning's report
        frep[rd] = frep.get(rd, 0) + mm * snow_frac * ratio / 2.54
        day["wind"] = max(day["wind"], wind)
        day["hi"], day["lo"], day["hrs"] = max(day["hi"], f(hi)), min(day["lo"], f(lo)), day["hrs"] + hrs
    return [dict(date=k, **v) for k, v in sorted(days.items()) if v["hrs"] >= 12], frep

def analyse(slug, o, st, indy=0):
    g = geo_lookup(o["region"], slug) or GEO.get(slug)
    if not g: return None
    GEO[slug] = g
    lat, lon, base_m, summit_m = g[:4]
    mid = (float(base_m) + float(summit_m)) / 2 if base_m and summit_m else None
    got = forecast(lat, lon, mid)
    if not got or not got[0]: return None
    days, frep = got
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
    t0 = days[0]                                                                                    # the ski day being scored: the first forecast day
    today = dict(hi=t0["dhi"] if t0["dhi"] is not None else t0["hi"], gust=t0["gust"] if t0["gust"] is not None else t0["wind"] * 1.5, rain=t0["drain"] if t0["dhi"] is not None else t0["rain"], lo=t0["lo"])
    R = 3959; la1, lo1, la2, lo2 = map(math.radians, (*HOME, float(lat), float(lon)))
    miles = 2 * R * math.asin(math.sqrt(math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2))
    return dict(name=o["title_short"], st=st, slug=slug, path=f'{o["region"]}/{slug}', open=o["status"]["openFlag"] == 1, score=0, rec=rec, today=today, mid=mid, pct_raw=pct, frep=frep,
                fx=[dict(date=str(d["date"]), hi=d["hi"], lo=d["lo"], dhi=d["dhi"] if d["dhi"] is not None else d["hi"], gust=d["gust"] if d["gust"] is not None else d["wind"] * 1.5, rain=d["drain"] if d["dhi"] is not None else d["rain"]) for d in days[:7]],
                drive_h=round(miles * 1.3 / 58 * 2) / 2, snow_fc=round(snow, 1), ots_fc=round(inch(sum(x["snow"] or 0 for x in o["forecast"])), 1),
                rain=round(rain, 2), thaw_days=sum(1 for d in days if d["hi"] >= 36), wreck_days=[str(days[i]["date"]) for i in wreck],
                fresh_after=round(fresh, 1), depth=("-".join(str(round(x)) for x in sorted({depths[0], depths[-1]})) if depths else "?"),
                last72=round(last72, 1), runs=f'{runs.get("open") or 0}/{runs.get("total") or "?"}', pct=round(pct),
                lifts=f'{lifts.get("open") or 0}/{lifts.get("total") or "?"}', updated=(o.get("updatedAt") or "")[:10],
                days=[dict(date=str(d["date"]), snow=round(d["snow"], 1), rain=round(d["rain"], 2), hi=round(d["hi"]), lo=round(d["lo"]), wind=round(d["wind"])) for d in days],
                lat=float(lat), lon=float(lon), base_in=round(depths[0]) if depths else None, top_in=round(depths[-1]) if depths else None,
                indy=indy, small=(runs.get("total") or 0) < MIN_RUNS, past=past, rep0=rep0, fc7=round(sum(d["snow"] for d in days[:7]), 1), ots7=round(ots7, 1))

def past_temps(rows, d0):
    """From api.open-meteo.com, at mid-mountain: {path: {date: [high F, low F]}} for the ten days before d0, and {path: {date: strongest gust in mph, 8 am - 4 pm}} for d0 and the six days after.
    If that fails, temperatures fall back to what earlier runs saved in data.json (their past highs plus their forecast for days now past) and gusts to an estimate."""
    out = {r["path"]: {} for r in rows}; gusts = {}
    for cand in (os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data.json"), "/home/user/snow-report/data.json"):
        try: prev = json.load(open(cand))
        except Exception: continue
        p0 = dt.date.fromisoformat(prev["days"][0])
        for r in prev["resorts"]:
            if r.get("u") not in out: continue
            for i, v in enumerate(r.get("h") or []):
                if v: out[r["u"]].setdefault(str(p0 - dt.timedelta(days=len(r["h"]) - i)), v)
            for i, d in enumerate(r.get("d") or []): out[r["u"]].setdefault(str(p0 + dt.timedelta(days=i)), [d[2], d[3]])
    live = 0
    for i in range(0, len(rows), 40):
        part = rows[i:i + 40]
        url = ("https://api.open-meteo.com/v1/forecast?latitude=" + ",".join(f'{r["lat"]:.4f}' for r in part) + "&longitude=" + ",".join(f'{r["lon"]:.4f}' for r in part)
               + "&elevation=" + ",".join(str(int(r["mid"])) if r["mid"] else "nan" for r in part)
               + "&daily=temperature_2m_max,temperature_2m_min&hourly=wind_gusts_10m&past_days=10&forecast_days=7&temperature_unit=fahrenheit&wind_speed_unit=mph&timezone=America%2FNew_York")
        for attempt in range(2):      # one retry for a dropped connection; if the service is over its daily limit, use the fallbacks below instead
            try:
                got = json.loads(curl(url, ua="ne-snow-report/1.0"))
                if isinstance(got, dict): got = [got]
                assert len(got) == len(part) and "daily" in got[0], str(got)[:200]
                for r, g in zip(part, got):
                    for day, hi, lo in zip(g["daily"]["time"], g["daily"]["temperature_2m_max"], g["daily"]["temperature_2m_min"]):
                        if hi is not None and lo is not None: out[r["path"]][day] = [round(hi), round(lo)]
                    gd = gusts.setdefault(r["path"], {})
                    for tm, v in zip(g["hourly"]["time"], g["hourly"]["wind_gusts_10m"]):
                        if v is not None and tm[:10] >= str(d0) and 8 <= int(tm[11:13]) < 16: gd[tm[:10]] = max(gd.get(tm[:10], 0), v)
                live += len(part); break
            except Exception as e:
                print(f"open-meteo attempt {attempt + 1} failed: {e!r}"[:300], file=sys.stderr); time.sleep(4)
    keep = {str(d0 - dt.timedelta(days=b)) for b in range(1, 11)}
    return {k: {day: v for day, v in m.items() if day in keep} for k, m in out.items()}, gusts, live

def ski_day_score(r, temps, d0, ahead=0):
    """The user's "Ski day score": fresh snow + surface + trails open + daytime high + gusts, max 100, then the limits.
    ahead=0 scores today and stores it on the row. ahead=1..6 predicts a coming day from the forecast and returns the number:
    snow the forecast puts in each morning's report, forecast highs, lows, gusts and rain, and - at the user's request - trails open left out
    (full trail points, no trails-open limits), since nobody can forecast how much terrain will be open."""
    rec, fx = r["rec"], {x["date"]: x for x in r["fx"]}
    D = d0 + dt.timedelta(days=ahead); t = r["today"] if ahead == 0 else fx.get(str(D))
    if t is None: return None
    day = lambda b: str(D - dt.timedelta(days=b))                                              # b days before the ski day
    hilo = lambda k: temps.get(k) or ([fx[k]["hi"], fx[k]["lo"]] if k in fx else None)         # measured for past days, forecast from today on
    snow_on = lambda k: (rec[k] or 0) if k in rec else r["frep"].get(k, 0) if k >= str(d0) else 0   # a morning's report: the resort's own, or what the forecast would put in it
    hot = [b for b in range(1, 11) if hilo(day(b)) and hilo(day(b))[0] > 35]                   # days before the ski day with a high above 35 F (1 = the day before)
    thawed_after = lambda b: any(h <= b for h in hot)                                          # snow reported b days before, then a thaw on that day or later
    L = 0 if ahead or day(0) in rec else 1                                                     # latest report: that morning's (today's only once posted)
    got = lambda b: 0 if thawed_after(b) else snow_on(day(b))
    s3 = sum(got(b) for b in range(L, L + 3)); s47 = sum(got(b) for b in range(L + 3, L + 7))
    bonus = 5 if s3 > 0 and got(L) >= s3 / 2 else 0
    snow = min(40, 3 * s3 + min(10, s47) + bonus)
    # surface: the latest thaw that then refroze, and how much snow has been reported on top of it
    refroze, on_top, thaw_day = False, None, None
    if hot:
        b = min(hot); lows = [hilo(day(x))[1] for x in range(1, b) if hilo(day(x))] + [t["lo"]]
        if any(lo <= 32 for lo in lows):
            on_top = sum(snow_on(day(x)) for x in range(0, b)); thaw_day = day(b); refroze = on_top < 4
    surface = 0 if refroze else 25
    pct = 100 if ahead else (r["pct_raw"] if r["open"] else 0)
    trails = 0 if pct <= 25 else (pct - 25) * 0.3 if pct <= 75 else 15 + (min(pct, 100) - 75) * 0.4
    hi, g = round(t["dhi"] if ahead else t["hi"]), round(t["gust"])
    temp = 10 if hi <= 32 else 5 if hi <= 36 else 2 if hi <= 40 else 0
    wind = 10 if g <= 25 else 0 if g >= 45 else 10 - 0.5 * (g - 25)
    rain = t["rain"] >= 0.02
    caps = [(30, "rain") if rain else None, (44, "trails25") if pct < 25 else None, (45, "refreeze") if refroze else None, (50, "gusts") if g > 45 else None,
            (59, "trails50") if 25 <= pct < 50 else None, (79, "trails75") if 50 <= pct < 75 else None]
    caps = sorted(c for c in caps if c)
    total = min(100, snow + surface + trails + temp + wind)
    score = min(total, caps[0][0]) if caps else total
    if ahead: return round(score)
    r["score"] = round(score)
    r["parts"] = dict(snow=round(snow, 1), surface=surface, trails=round(trails, 1), temp=temp, wind=round(wind, 1), total=round(total, 1), cap=caps[0][0] if caps and caps[0][0] < total else None,
                      why=caps[0][1] if caps and caps[0][0] < total else None, hi=hi, gust=g, rain=round(t["rain"], 2), s3=round(s3, 1), s47=round(s47, 1), bonus=bonus,
                      thaw=thaw_day, on_top=None if on_top is None else round(on_top, 1), last_hot=day(min(hot)) if hot else None)
    r["hist"] = [temps.get(day(b)) for b in range(10, 0, -1)]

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
    rows = [r for r in rows if r]
    d0 = dt.date.fromisoformat(rows[0]["days"][0]["date"])
    temps, gusts, live = past_temps(rows, d0); n_all = len(rows)
    for r in rows:
        for x in r["fx"]:                                            # real gust forecasts where we have them, in place of the estimate
            if x["date"] in gusts.get(r["path"], {}): x["gust"] = gusts[r["path"]][x["date"]]
        if str(d0) in gusts.get(r["path"], {}): r["today"]["gust"] = gusts[r["path"]][str(d0)]
        ski_day_score(r, temps[r["path"]], d0)
        ahead = [(j, ski_day_score(r, temps[r["path"]], d0, j)) for j in range(1, 7)]
        r["pred"] = [[j, sc] for j, sc in ahead if sc is not None]       # predicted score for each of the next six days (trails open left out)
        r["pow_next"] = [[j, sc] for j, sc in r["pred"] if sc >= 90]
    rows.sort(key=lambda r: (-r["score"], -r["parts"]["total"], -r["parts"]["snow"], r["name"]))
    json.dump(rows, open(f"{out}/snow.json", "w"), indent=1); json.dump(GEO, open(f"{out}/geo.json", "w"))
    # compact copy for the report web page (only the fields the page shows)
    page = {"updated": max(r["updated"] for r in rows), "days": [d["date"] for d in rows[0]["days"][:7]], "resorts": [
        {"n": r["name"], "st": r["st"], "o": int(r["open"]), "s": r["score"], "dr": r["drive_h"], "fc": r["fc7"], "ots": r["ots7"], "p": r["past"], "p0": r["rep0"], "i": r["indy"], "sm": int(r["small"]),
         "b": r["base_in"], "t": r["top_in"], "pct": r["pct"], "lat": round(r["lat"], 3), "lon": round(r["lon"], 3), "u": r["path"],
         "d": [[d["snow"], d["rain"], d["hi"], d["lo"], d["wind"]] for d in r["days"][:7]], "h": r["hist"], "pf": r["pow_next"],
         "k": [r["parts"][x] for x in ("snow", "surface", "trails", "temp", "wind", "cap", "why", "hi", "gust", "thaw", "on_top")]} for r in rows]}
    json.dump(page, open(f"{out}/data.json", "w"), separators=(",", ":"))
    rows = [r for r in rows if not r["small"]]            # the printed ranking keeps to ski areas with 20+ trails
    span = rows[0]["days"]; print(f"Forecast window: {span[0]['date']} to {span[-1]['date']} ({len(span)} days). Temps/snow at mid-mountain. Inches, deg F.")
    print("[Indy] after a name = the resort takes the Indy Pass; [Indy, discount only] = partner mountain, discounted tickets rather than free days.")
    print(f"Score = the user's Ski day score for {d0} (today): fresh snow (max 40) + surface (25 or 0) + trails open (max 25) + daytime high (max 10) + wind gusts (max 10), then a limit if one applies.")
    print(f"Past temperatures (for the thaw checks) and today's gusts: live for {live} of {n_all} resorts" + ("" if live == n_all else " (weather service unavailable for the rest: past temperatures from what earlier runs saved, gusts estimated from the average wind)") + ".")
    print("Score [snow+surface+trails+temp+wind; limit] | Resort (state, ~drive hrs) | today: daytime high, gusts, rain 8am-4pm | last thaw (high above 35F) and snow reported since | snow fcst next days (met.no / OnTheSnow 8d) | rain fcst | thaw days ahead | depth | last 72h | runs open | lifts")
    for group, title in ((True, "OPEN"), (False, "NOT OPEN / LIMITED (not ranked)")):
        print(f"\n== {title} ==")
        for r in [r for r in rows if r["open"] == group]:
            k = r["parts"]; why = {"rain": "rain while skiing", "trails25": "under 25% of trails open", "refreeze": "thaw and refreeze, under 4 in. on top", "gusts": "gusts over 45 mph", "trails50": "25-49% of trails open", "trails75": "50-74% of trails open"}
            print(f'{r["score"]:>3} [{k["snow"]:g}+{k["surface"]}+{k["trails"]:g}+{k["temp"]}+{k["wind"]:g}{"; limited to " + str(k["cap"]) + ": " + why[k["why"]] if k["cap"] else ""}] | {r["name"]}{" [Indy]" if r["indy"] == 1 else " [Indy, discount only]" if r["indy"] == 2 else ""} ({r["st"]}, ~{r["drive_h"]}h) | {k["hi"]}F, {k["gust"]} mph, {k["rain"]}" | {(k["last_hot"] + (", " + str(k["on_top"]) + " in. since" if k["on_top"] is not None else ", not refrozen")) if k["last_hot"] else "none in 10 days"} | {r["snow_fc"]}" / {r["ots_fc"]}" | {r["rain"]}" | {r["thaw_days"]} | {r["depth"]}" | {r["last72"]}" | {r["runs"]} ({r["pct"]}%) | {r["lifts"]}')
    print("\n== POW ALERTS (the reader's name for a Ski day score of 90 or more: 90-94 pow, 95-99 deep pow, 100 epic pow day) ==")
    now = [r for r in rows if r["open"] and r["score"] >= 90]
    print("Today: " + ("; ".join(f'{r["name"]} {r["score"]}' for r in now) or "none"))
    nxt = [r for r in rows if r["pow_next"]]
    print("Predicted for coming days (forecast only; trails open is left out of predictions, so a resort with little open can still appear): "
          + ("; ".join(f'{r["name"]}: ' + ", ".join(f'{(d0 + dt.timedelta(days=j)).strftime("%a %b %-d")} {sc}' for j, sc in r["pow_next"]) for r in nxt) or "none"))
    print("\n== DAY BY DAY, top 20 open (date: snow in / rain in, high/low F; * = rain or thaw day) ==")
    for r in [r for r in rows if r["open"]][:20]:
        print(f'{r["name"]}: ' + "; ".join(f'{d["date"][5:]}{"*" if d["date"] in r["wreck_days"] else ""}: {d["snow"]}/{d["rain"]}, {d["hi"]}/{d["lo"]}' for d in r["days"]))
    if skipped: print("\nSkipped (no data):", ", ".join(skipped))

if __name__ == "__main__":
    main()
