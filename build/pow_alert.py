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
PER_DAY = 6                                    # rows shown per day; the rest are counted in one line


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
            out.append(dict(base, date=d0, kind="today", score=round(r["s"]), lv=lv, lvname=nm, snow=f'{fell:.0f}" in the last 3 days'))
        for x in r.get("pf") or []:
            if not (isinstance(x, list) and len(x) == 2 and isinstance(x[0], int) and 1 <= x[0] <= 6 and isinstance(x[1], (int, float)) and x[1] >= 90): continue
            j, sc = x
            coming = sum(d[0] for d in days[max(0, j - 2):j + 1] if isinstance(d, list) and d and isinstance(d[0], (int, float)))
            lv, nm = level(sc)
            out.append(dict(base, date=d0 + dt.timedelta(days=j), kind="forecast", score=round(sc), lv=lv, lvname=nm, snow=f'{coming:.0f}" forecast by then'))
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
    e, flakes = html.escape, lambda n: "\u2744" * n
    best = max(al, key=lambda a: (str(a["date"]) in fresh, a["lv"], a["indy"], a["score"], -a["date"].toordinal()))
    when = lambda d: "today" if d == d0 else d.strftime("%a %b %-d")
    more = len({(a["name"], a["date"]) for a in al}) - 1
    subject = ("TEST \u00b7 " if test else "") + f'{flakes(best["lv"])} POW ALERT: {best["name"]}, {best["lvname"].lower()} {when(best["date"])}' + (f" (+{more} more)" if more else "")
    td = 'style="padding:6px 10px 6px 0;border-bottom:1px solid #d5dbe3;vertical-align:top"'
    h = ['<div style="font-family:Arial,Helvetica,sans-serif;font-size:15px;line-height:1.45;color:#111;max-width:620px">']
    if test: h.append('<p style="margin:0 0 12px;padding:8px 10px;border:2px dashed #111"><b>TEST, made-up numbers.</b> This is what a pow alert email will look like. Nothing here is real.</p>')
    h.append(f'<p style="margin:0 0 4px;font-size:20px"><b>{flakes(best["lv"])} POW ALERT</b></p>')
    h.append(f'<p style="margin:0 0 14px">Best bet: <b>{e(best["name"])}</b>, {e(best["lvname"].lower())} {e(when(best["date"]))} (score {best["score"]}).</p>')
    for day in sorted({a["date"] for a in al}):
        rows = [a for a in al if a["date"] == day]
        head = ("Today, " if day == d0 else "") + day.strftime("%A %b %-d") + (" \u00b7 NEW" if str(day) in fresh else " \u00b7 already sent, still on") + ("" if day == d0 else " \u00b7 forecast")
        h.append(f'<p style="margin:14px 0 2px"><b>{e(head)}</b></p><table cellspacing="0" cellpadding="0" style="border-collapse:collapse;font-size:15px;width:100%">')
        h.append(f'<tr><th align="left" width="30%" {td}>Resort</th><th align="left" width="23%" {td}>Level</th><th align="left" width="9%" {td}>Score</th><th align="left" width="26%" {td}>Snow</th><th align="left" width="12%" {td}>Open now</th></tr>')
        for a in rows[:PER_DAY]:
            pct = f'{round(a["pct"])}%' if isinstance(a["pct"], (int, float)) else "\u2013"
            h.append(f'<tr><td {td}><b>{e(a["name"])}</b> {e(a["st"])}{" \u00b7 Indy" if a["indy"] else ""}</td><td {td}>{flakes(a["lv"])} {e(a["lvname"])}</td><td {td}>{a["score"]}</td><td {td}>{e(a["snow"])}</td><td {td}>{pct}</td></tr>')
        h.append("</table>")
        if len(rows) > PER_DAY: h.append(f'<p style="margin:4px 0 0;color:#555">and {len(rows) - PER_DAY} more that day on the page</p>')
    h.append(f'<p style="margin:16px 0 6px"><a href="{PAGE}">Open the snow page</a></p>')
    h.append('<p style="margin:0;color:#555;font-size:13px">A pow alert is a Ski day score of 90 or more. \u2744 pow, \u2744\u2744 deep pow, \u2744\u2744\u2744 epic pow day. Forecast days are predictions and ignore how many trails are open, so check "Open now". Indy = Indy Pass resort. This is an automatic email from the snow report. It is sent only when a day\'s alert is new or gets stronger.</p></div>')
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
                                                           snow=f'{snow}" forecast by then' if n else f'{snow}" in the last 3 days')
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
