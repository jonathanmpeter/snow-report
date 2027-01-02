#!/usr/bin/env python3
"""Pow alert email for the snow report.

  pow_alert.py check   reads data.json; if a day's pow alert is new or stronger than what was already emailed, writes
                       subject.txt and email.html to the out folder and prints SEND as the last line. Otherwise prints NONE.
  pow_alert.py mark    run after the email went out: records what was emailed (build/pow_sent.json) and publishes that file.
  pow_alert.py demo    writes a sample email with made-up numbers (clearly marked as a test). Records nothing.

A pow alert is a Ski day score of 90 or more (90-94 pow, 95-99 deep pow, 100 epic pow day): today's score for open
resorts, or the predicted score for one of the next six days (data.json "pf"; predictions leave trails open out).
One email at most per run. A day is emailed again only if its strongest alert, or its strongest Indy Pass alert, goes up a level.
Resort names come from the web: they are escaped and treated as plain text.
"""
import datetime as dt, html, json, os, subprocess, sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA, STATE = os.path.join(REPO, "data.json"), os.path.join(REPO, "build", "pow_sent.json")
OUT = "/home/user/weekly-reports/run-pow"
PAGE = "https://jonathanmpeter.github.io/snow-report/"
LEVELS = [(100, 3, "Epic pow day"), (95, 2, "Deep pow"), (90, 1, "Pow")]
PER_DAY, MAX_ROWS = 4, 8                       # rows shown per day and in all; the rest are one "+N more" link


def level(score):
    for floor, lv, name in LEVELS:
        if score >= floor: return lv, name
    return 0, ""


def alerts(data):
    """[{date, kind 'today'|'forecast', name, st, indy, score, lv, lvname, snow (text), pct}]"""
    d0, out = dt.date.fromisoformat(data["days"][0]), []
    for r in data["resorts"]:
        days = r.get("d") or []
        base = dict(name=str(r.get("n", ""))[:60], st=str(r.get("st", ""))[:2], indy=bool(r.get("i")), pct=r.get("pct"))
        if r.get("o") and isinstance(r.get("s"), (int, float)) and r["s"] >= 90:
            seq = [v for v in (list(r.get("p") or []) + ([r["p0"]] if r.get("p0") is not None else []))][-3:]
            fell = sum(v for v in seq if isinstance(v, (int, float)))
            lv, nm = level(r["s"])
            out.append(dict(base, date=d0, kind="today", score=round(r["s"]), lv=lv, lvname=nm, snow=f'{fell:.0f}" last 3 days'))
        for x in r.get("pf") or []:
            if not (isinstance(x, list) and len(x) == 2 and isinstance(x[0], int) and 1 <= x[0] <= 6 and isinstance(x[1], (int, float)) and x[1] >= 90): continue
            j, sc = x
            coming = sum(d[0] for d in days[max(0, j - 2):j + 1] if isinstance(d, list) and d and isinstance(d[0], (int, float)))
            lv, nm = level(sc)
            out.append(dict(base, date=d0 + dt.timedelta(days=j), kind="forecast", score=round(sc), lv=lv, lvname=nm, snow=f'{coming:.0f}" forecast'))
    return sorted(out, key=lambda a: (a["date"], not a["indy"], -a["score"], a["name"]))


def news(al, sent):
    """Dates whose strongest alert (overall, or among Indy Pass resorts) is above what was already emailed."""
    top = {}
    for a in al:
        t = top.setdefault(str(a["date"]), {"lv": 0, "indy": 0})
        t["lv"] = max(t["lv"], a["lv"])
        if a["indy"]: t["indy"] = max(t["indy"], a["lv"])
    fresh = {k: t for k, t in top.items() if t["lv"] > sent.get(k, {}).get("lv", 0) or t["indy"] > sent.get(k, {}).get("indy", 0)}
    return top, fresh


def render(al, fresh, d0, test=False):
    """Looks like the pow rows on the snow page: one dark row per resort and day, darker with a brighter edge at each level. Nothing else but a link."""
    e, flakes = html.escape, lambda n: "\u2744" * n
    best = max(al, key=lambda a: (str(a["date"]) in fresh, a["lv"], a["indy"], a["score"], -a["date"].toordinal()))
    when = lambda d: "today" if d == d0 else d.strftime("%a %b %-d")
    more = len({(a["name"], a["date"]) for a in al}) - 1
    subject = ("TEST \u00b7 " if test else "") + f'{flakes(best["lv"])} POW ALERT: {best["name"]}, {best["lvname"].lower()} {when(best["date"])}' + (f" (+{more} more)" if more else "")
    look = {1: ("#2a62ad", "#2a62ad"), 2: ("#143a78", "#8cc2ff"), 3: ("#040d24", "#8cc2ff")}          # level: (row, edge)
    shown, per = [], {}
    for a in al:                                                                                      # already in order: day, Indy first, best score
        if per.get(a["date"], 0) < PER_DAY and len(shown) < MAX_ROWS: shown.append(a); per[a["date"]] = per.get(a["date"], 0) + 1
    h = ['<table cellspacing="0" cellpadding="0" style="border-collapse:separate;border-spacing:0 3px;font-family:Arial,Helvetica,sans-serif;width:100%;max-width:460px">']
    if test: h.append('<tr><td colspan="2" style="font-size:12px;color:#555;padding:0 0 2px">TEST \u00b7 made-up numbers</td></tr>')
    for a in shown:
        bg, edge = look[a["lv"]]; bw = {1: 0, 2: 1, 3: 3}[a["lv"]]
        pct = f' \u00b7 {round(a["pct"])}% open' if isinstance(a["pct"], (int, float)) else ""
        day = ("TODAY", a["date"].strftime("%b %-d")) if a["date"] == d0 else (a["date"].strftime("%a").upper(), a["date"].strftime("%b %-d"))
        cell = f'background:{bg};color:#ffffff;padding:{9 - bw}px 12px;border-top:{bw}px solid {edge};border-bottom:{bw}px solid {edge}'
        h.append(f'<tr><td bgcolor="{bg}" style="{cell};border-left:{bw}px solid {edge};border-radius:8px 0 0 8px">'
                 f'<div style="font-size:12px;font-weight:bold;letter-spacing:.06em;color:#ffffff">{flakes(a["lv"])} {e(a["lvname"].upper())}</div>'
                 f'<div style="font-size:18px;font-weight:bold;line-height:1.25;color:#ffffff">{e(a["name"])}{' <span style="font-size:12px;font-weight:normal">\u00b7 Indy</span>' if a["indy"] else ""}</div>'
                 f'<div style="font-size:13px;color:#d5e3f7">Score {a["score"]} \u00b7 {e(a["snow"])}{pct}</div></td>'
                 f'<td bgcolor="{bg}" align="right" width="78" style="{cell};border-right:{bw}px solid {edge};border-radius:0 8px 8px 0;white-space:nowrap">'
                 f'<div style="font-size:18px;font-weight:bold;line-height:1.2;color:#ffffff">{day[0]}</div><div style="font-size:13px;color:#d5e3f7">{day[1]}</div></td></tr>')
    rest = len(al) - len(shown)
    h.append(f'<tr><td colspan="2" style="font-size:14px;padding:5px 0 0"><a href="{PAGE}" style="color:#1a56b0">{"+" + str(rest) + " more on the snow page" if rest else "Snow page"}</a></td></tr></table>')
    return subject, "\n".join(h)


def write(subject, body):
    os.makedirs(OUT, exist_ok=True)
    open(os.path.join(OUT, "subject.txt"), "w").write(subject + "\n"); open(os.path.join(OUT, "email.html"), "w").write(body + "\n")


def load_state():
    try: s = json.load(open(STATE))
    except Exception: s = {}
    return s if isinstance(s, dict) else {}


def main(mode):
    pending = os.path.join(OUT, "pending.json")
    if mode == "demo":
        d0 = dt.date.today(); D = lambda n: d0 + dt.timedelta(days=n)
        mk = lambda name, st, indy, n, sc, snow, pct: dict(name=name, st=st, indy=indy, pct=pct, date=D(n), kind="forecast" if n else "today", score=sc, lv=level(sc)[0], lvname=level(sc)[1],
                                                           snow=f'{snow}" forecast' if n else f'{snow}" last 3 days')
        al = [mk("Killington", "VT", False, 0, 91, 9, 82), mk("Saddleback", "ME", True, 2, 100, 19, 18), mk("Jay Peak", "VT", True, 2, 96, 14, 30), mk("Stowe", "VT", False, 3, 96, 16, 30), mk("Stowe", "VT", False, 4, 92, 14, 30)]
        subject, body = render(al, {str(a["date"]) for a in al}, d0, test=True); write(subject, body); print(subject); return
    if mode == "mark":
        try: p = json.load(open(pending))
        except Exception: print("nothing to record"); return
        s = load_state()
        for k, t in p.items(): s[k] = {"lv": max(t["lv"], s.get(k, {}).get("lv", 0)), "indy": max(t["indy"], s.get(k, {}).get("indy", 0))}
        cut = str(dt.date.today() - dt.timedelta(days=3)); s = {k: v for k, v in sorted(s.items()) if k >= cut}          # forget days gone by
        json.dump(s, open(STATE, "w"), indent=1); os.remove(pending)
        git = lambda *a: subprocess.run(["git", "-C", REPO, *a], capture_output=True, text=True)
        git("add", "build/pow_sent.json")
        c = git("commit", "-q", "-m", "Record the pow alert email that went out\n\nCo-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01PsbUATjFbfyuhpMX4yX2Mr", "--", "build/pow_sent.json")
        p = git("push", "-q", "origin", "main")
        print("recorded" + ("" if p.returncode == 0 else " here, but not published: " + (p.stderr or c.stderr)[:200])); return
    data = json.load(open(DATA)); d0 = dt.date.fromisoformat(data["days"][0])
    al = alerts(data); top, fresh = news(al, load_state())
    if os.path.exists(pending): os.remove(pending)
    print(f"alerts now: {len(al)} (resort-days) on {len(top)} day(s); new or stronger: {sorted(fresh)}")
    if not fresh: print("NONE"); return
    subject, body = render(al, fresh, d0); write(subject, body)
    json.dump(top, open(pending, "w"))
    print(subject); print("SEND")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "check")
