#!/usr/bin/env python3
"""Pow alert email for the snow report.

  pow_alert.py check   reads data.json; if a day's pow alert is new or stronger than what was already emailed, writes
                       subject.txt, email.html, attachment.txt and email_noimg.html to the out folder and prints SEND as the last line.
                       Otherwise prints NONE.
  pow_alert.py mark    run after the email went out: records what was emailed (build/pow_sent.json) and publishes that file.
  pow_alert.py demo    writes a sample email with made-up numbers (clearly marked as a test). Records nothing.

A pow alert is a Ski day score of 90 or more (90-94 pow, 95-99 deep pow, 100 epic pow day): today's score for open
resorts, or the predicted score for one of the next six days (data.json "pf"; predictions leave trails open out).
Full Indy Pass resorts only, no discount-only partners (the owner's choice). One email at most per run. A day is emailed again only if its strongest alert goes up a level.
The email is a planner: a top banner, then one block per resort with its own animated banner (pow_banner.py) and a strip of
today and the next six days, pow days dark and the others pale, so it is as plain when the pow is NOT coming as when it is.
Resort names come from the web: they are escaped and treated as plain text.
"""
import datetime as dt, hashlib, html, json, os, subprocess, sys
from zoneinfo import ZoneInfo

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA, STATE = os.path.join(REPO, "data.json"), os.path.join(REPO, "build", "pow_sent.json")
OUT = "/home/user/weekly-reports/run-pow"
PAGE = "https://jonathanmpeter.github.io/snow-report/"
LEVELS = [(100, 3, "Epic pow day"), (95, 2, "Deep pow"), (90, 1, "Pow")]
MAX_ROWS = 6                                   # resorts shown (each has an animated banner); the rest are one "+N more" link


def level(score):
    for floor, lv, name in LEVELS:
        if score >= floor: return lv, name
    return 0, ""


def alerts(data):
    """[{date, kind 'today'|'forecast', name, st, indy, score, lv, lvname, snow (text), pct}]"""
    d0, out = dt.date.fromisoformat(data["days"][0]), []
    for r in data["resorts"]:
        days = r.get("d") or []
        if r.get("i") != 1: continue                                                                 # full Indy Pass resorts only (2 = discount-only partner: left out)
        base = dict(name=str(r.get("n", ""))[:60], st=str(r.get("st", ""))[:2], indy=True, disc=False, pct=r.get("pct"))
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
    """Dates whose strongest alert (Indy Pass resorts only, see alerts) is above what was already emailed."""
    top = {}
    for a in al:
        t = top.setdefault(str(a["date"]), {"lv": 0, "indy": 0})
        t["lv"] = max(t["lv"], a["lv"])
        if a["indy"]: t["indy"] = max(t["indy"], a["lv"])
    fresh = {k: t for k, t in top.items() if t["lv"] > sent.get(k, {}).get("lv", 0) or t["indy"] > sent.get(k, {}).get("indy", 0)}
    return top, fresh


TITLE = "Let's go skiing with JP!"               # the words on the email's top banner (the owner's)


def plan(al, fresh, d0):
    """The resorts in the order shown (soonest pow first), each resort's strongest day, and the best one overall."""
    by = {}
    for a in al: by.setdefault(a["name"], []).append(a)
    order = sorted(by.values(), key=lambda rows: (min(a["date"] for a in rows), -max(a["score"] for a in rows), rows[0]["name"]))
    lead = lambda rows: max(rows, key=lambda a: (a["lv"], -a["date"].toordinal()))                   # the sooner day on a tie
    best = max((lead(rows) for rows in order), key=lambda a: (str(a["date"]) in fresh, a["lv"], a["score"], -a["date"].toordinal()))
    return order, lead, best


def out_in(n): return "today" if n == 0 else "tomorrow" if n == 1 else f"in {n} days"


def make_banners(al, fresh, d0):
    """Draws the animated banners: {"top": path, resort name: path}. Whatever cannot be drawn is simply left out, and the email says it in text instead."""
    got = {}
    order, lead, best = plan(al, fresh, d0)
    top = os.path.join(REPO, "build", f'jp{max(a["lv"] for a in al)}.gif')                          # the top banners are ready-made, one per level
    if os.path.exists(top): got["top"] = top
    try:
        import pow_banner
        os.makedirs(OUT, exist_ok=True)
        for k, rows in enumerate(order[:MAX_ROWS]):
            t = lead(rows); n = (t["date"] - d0).days
            got[t["name"]] = pow_banner.resort_banner(os.path.join(OUT, f"resort{k}.gif"), t["lv"], t["lvname"].upper(), t["name"], "TODAY" if n == 0 else t["date"].strftime("%a").upper(), "now" if n == 0 else out_in(n))
    except Exception as ex:
        print("banners not drawn:", repr(ex)[:200])
    return got


def render(al, fresh, d0, test=False, banners=None):
    """One block per resort: an animated banner (level, resort, day, how far off) or the same in text, then a strip of today + 6 days. Pow days are dark
    (darker per level, with snowflakes and the score); every other day is a pale, empty box. Returns subject, body, and the image files in cid order."""
    e, flakes, banners, files = html.escape, lambda n: "\u2744" * n, banners or {}, []
    look = {1: ("#2a62ad", "#2a62ad"), 2: ("#143a78", "#8cc2ff"), 3: ("#040d24", "#8cc2ff")}          # level: (fill, edge)
    order, lead, best = plan(al, fresh, d0)
    n0 = (best["date"] - d0).days
    subject = (("TEST \u00b7 " if test else "") + f'{flakes(best["lv"])} POW ALERT: {best["name"]}, {best["lvname"].lower()} {out_in(n0)}'
               + ("" if n0 < 2 else f' ({best["date"].strftime("%a")})') + (f" +{len(order) - 1} more" if len(order) > 1 else ""))
    def img(path, alt, lv, gap):
        files.append(path); edge = {1: "", 2: "border:1px solid #8cc2ff;", 3: "border:3px solid #8cc2ff;"}[lv]
        return f'<img src="cid:att{len(files) - 1}" width="460" alt="{e(alt)}" style="display:block;width:100%;max-width:460px;height:auto;box-sizing:border-box;{edge}border-radius:8px;margin:0 0 {gap}px">'
    h = ['<div style="font-family:Arial,Helvetica,sans-serif;max-width:460px;color:#111">']
    h.append(img(banners["top"], TITLE, max(a["lv"] for a in al), 12) if "top" in banners else f'<div style="font-size:19px;font-weight:bold;padding:0 0 10px">\u2744 {e(TITLE)}</div>')
    if test: h.append('<div style="font-size:12px;color:#555;padding:0 0 6px">TEST \u00b7 made-up numbers</div>')
    for rows in order[:MAX_ROWS]:
        top, on = lead(rows), {(a["date"] - d0).days: a for a in rows}
        n = (top["date"] - d0).days
        what = f'{flakes(top["lv"])} {top["lvname"]} {out_in(n)}' + ("" if n < 2 else ", " + top["date"].strftime("%A"))
        pct = f' \u00b7 {round(top["pct"])}% open' if isinstance(top["pct"], (int, float)) else ""
        if top["name"] in banners: h.append(img(banners[top["name"]], f'{top["name"]}: {what}', top["lv"], 3))
        else: h.append(f'<div style="font-size:17px;font-weight:bold;line-height:1.25">{e(top["name"])}</div><div style="font-size:14px;line-height:1.3;padding:0 0 4px"><b>{e(what)}</b></div>')
        h.append('<table cellspacing="0" cellpadding="0" style="border-collapse:separate;border-spacing:2px 0;width:100%;table-layout:fixed;margin:0 0 3px -2px"><tr>')
        for j in range(7):
            day = d0 + dt.timedelta(days=j); wd = "TODAY" if j == 0 else day.strftime("%a").upper(); away = "now" if j == 0 else f"{j} day" + ("" if j == 1 else "s")
            a = on.get(j)
            if a:
                bg, edge = look[a["lv"]]
                h.append(f'<td bgcolor="{bg}" align="center" style="background:{bg};color:#ffffff;border:2px solid {edge};border-radius:6px;padding:5px 0;width:14.28%">'
                         f'<div style="font-size:11px;font-weight:bold;color:#ffffff">{wd}</div><div style="font-size:12px;line-height:1.5;color:#ffffff;white-space:nowrap">{flakes(a["lv"])}</div>'
                         f'<div style="font-size:15px;font-weight:bold;color:#ffffff">{a["score"]}</div><div style="font-size:10px;color:#d5e3f7">{away}</div></td>')
            else:
                h.append(f'<td bgcolor="#f1f3f6" align="center" style="background:#f1f3f6;color:#6b7380;border:2px solid #f1f3f6;border-radius:6px;padding:5px 0;width:14.28%">'
                         f'<div style="font-size:11px;color:#6b7380">{wd}</div><div style="font-size:12px;line-height:1.5;color:#6b7380">&nbsp;</div>'
                         f'<div style="font-size:15px;color:#b3bac3">\u2013</div><div style="font-size:10px;color:#6b7380">{away}</div></td>')
        h.append(f'</tr></table><div style="font-size:13px;color:#333;padding:0 0 14px">{e(top["snow"])}{pct}</div>')
    rest = len(order) - min(len(order), MAX_ROWS)
    h.append(f'<div style="font-size:14px"><a href="{PAGE}" style="color:#1a56b0">{"+" + str(rest) + " more on the snow page" if rest else "Snow page"}</a></div></div>')
    return subject, "\n".join(h), files


def write(al, fresh, d0, test=False):
    """subject.txt; email.html with its pictures listed in attachment.txt (one file reference per line, in the order the email uses them: cid:att0, att1, ...);
    and email_noimg.html, the same email in text only, for when pictures cannot be attached."""
    os.makedirs(OUT, exist_ok=True)
    subject, body, files = render(al, fresh, d0, test, make_banners(al, fresh, d0))
    plain = render(al, fresh, d0, test)[1]
    w = lambda name, text: open(os.path.join(OUT, name), "w").write(text + "\n")
    w("subject.txt", subject); w("email.html", body); w("email_noimg.html", plain)
    w("attachment.txt", "\n".join(f"sha256:{hashlib.sha256(open(f, 'rb').read()).hexdigest()}:{f}" for f in files))
    return subject


def load_state():
    try: s = json.load(open(STATE))
    except Exception: s = {}
    return s if isinstance(s, dict) else {}


def main(mode):
    pending = os.path.join(OUT, "pending.json")
    if mode == "demo":
        d0 = dt.datetime.now(ZoneInfo("America/New_York")).date(); D = lambda n: d0 + dt.timedelta(days=n)
        mk = lambda name, st, n, sc, snow, pct: dict(name=name, st=st, indy=True, disc=False, pct=pct, date=D(n), kind="forecast" if n else "today", score=sc, lv=level(sc)[0], lvname=level(sc)[1],
                                                     snow=f'{snow}" forecast' if n else f'{snow}" last 3 days')
        al = [mk("Jay Peak", "VT", 0, 96, 14, 85), mk("Jay Peak", "VT", 1, 91, 14, 85), mk("Saddleback", "ME", 3, 100, 19, 62), mk("Saddleback", "ME", 4, 93, 19, 62), mk("Magic Mountain", "VT", 5, 92, 8, 40)]
        print(write(al, {str(a["date"]) for a in al}, d0, test=True)); return
    if mode == "mark":
        try: p = json.load(open(pending))
        except Exception: print("nothing to record"); return
        s = load_state()
        for k, t in p.items(): s[k] = {"lv": max(t["lv"], s.get(k, {}).get("lv", 0)), "indy": max(t["indy"], s.get(k, {}).get("indy", 0))}
        cut = str(dt.datetime.now(ZoneInfo("America/New_York")).date() - dt.timedelta(days=3)); s = {k: v for k, v in sorted(s.items()) if k >= cut}          # forget days gone by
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
    subject = write(al, fresh, d0)
    json.dump(top, open(pending, "w"))
    print(subject); print("SEND")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "check")
