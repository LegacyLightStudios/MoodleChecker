#!/usr/bin/env python3
"""Reads the JSON from moodle_overview.py on stdin and sends it.

Settings: ~/.moodle_overview/notify.json, e.g.
{"language": "en",
 "email": {"api_key": "re_...", "to": "you@example.com"}}
"language" (top level of the file) is "en" (default) or "de" and only affects text the scripts write
themselves; names and texts from Moodle stay as they are.
Keys without a channel (e.g. an old "fcm" block) are ignored; see CHANNELS below.
Use `python notify.py --preview` to build the email from the last run.
"""
import json, sys
from datetime import datetime
from html import escape
from pathlib import Path

import requests

HOME = Path.home() / ".moodle_overview"

TR = {
    "en": {
        "weekdays": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
        "days_long": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"],
        "overdue": "OVERDUE (last 14 days)", "done": "DONE (due in the last 14 days)",
        "due": "DUE IN THE NEXT {days} DAYS", "later": "LATER", "nodate": "OPEN, NO DATE",
        "locked": "NOT YET AVAILABLE, NO DUE DATE VISIBLE",
        "title": "Moodle overview", "incomplete": " (INCOMPLETE)",
        "failed_title": "Moodle check FAILED",
        "failed": "Nothing was checked. Run moodle_overview.py by hand to see why.",
        "courses": "{n} starred courses", "no_date": "no date",
        "problem_head": "Incomplete.", "problem_text": "Check these in Moodle yourself:",
        "problem_line": "{course}: could not check {part} ({error})", "general": "General",
        "parts": {"contents": "course content", "forums": "forums", "assignments": "assignments",
                  "quizzes": "quizzes", "calendar": "calendar"},
        "nothing": "Nothing due and no changes.", "changes": "Changes since last run",
        "changes_up": "CHANGES",
        "NEW": "NEW", "CHANGED": "CHANGED", "REMOVED": "REMOVED",
        "baseline": "First check, saved as starting point.",
        "from_due": "due {x}", "from_closes": "closes {x}", "opens": "available after {x}",
        "unknown": "status unknown", "page": "from course page", "quiz": "quiz",
        "types": {"assign": "Assignment", "quiz": "Quiz", "section": "Section",
                  "post": "Forum post", "resource": "File", "folder": "Folder",
                  "url": "Link", "page": "Page", "forum": "Forum", "label": "Text",
                  "item": "Item"},
        "fields": {"title": "title", "text": "description", "files": "files",
                   "dates": "dates", "visibility": "visibility/availability",
                   "due": "due date", "cutoff": "cut-off date", "opens": "opening date",
                   "replies": "replies", "activity": "activity"},
    },
    "de": {
        "weekdays": ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"],
        "days_long": ["Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"],
        "overdue": "ÜBERFÄLLIG (letzte 14 Tage)", "done": "ERLEDIGT (Frist in den letzten 14 Tagen)",
        "due": "FÄLLIG IN DEN NÄCHSTEN {days} TAGEN", "later": "SPÄTER",
        "nodate": "OFFEN, OHNE DATUM",
        "locked": "NOCH NICHT VERFÜGBAR, KEIN ABGABETERMIN SICHTBAR",
        "title": "Moodle-Übersicht", "incomplete": " (UNVOLLSTÄNDIG)",
        "failed_title": "Moodle-Prüfung FEHLGESCHLAGEN",
        "failed": "Es wurde nichts geprüft. Starte moodle_overview.py von Hand, um den Grund zu sehen.",
        "courses": "{n} favorisierte Kurse", "no_date": "kein Datum",
        "problem_head": "Unvollständig.", "problem_text": "Bitte prüfe das selbst in Moodle:",
        "problem_line": "{course}: {part} konnte nicht geprüft werden ({error})",
        "general": "Allgemein",
        "parts": {"contents": "Kursinhalte", "forums": "Foren", "assignments": "Aufgaben",
                  "quizzes": "Tests", "calendar": "Kalender"},
        "nothing": "Nichts fällig und keine Änderungen.", "changes": "Änderungen seit dem letzten Lauf",
        "changes_up": "ÄNDERUNGEN",
        "NEW": "NEU", "CHANGED": "GEÄNDERT", "REMOVED": "ENTFERNT",
        "baseline": "Erste Prüfung, als Ausgangspunkt gespeichert.",
        "from_due": "fällig {x}", "from_closes": "endet {x}", "opens": "verfügbar ab {x}",
        "unknown": "Status unbekannt", "page": "von der Kursseite", "quiz": "Test",
        "types": {"assign": "Aufgabe", "quiz": "Test", "section": "Abschnitt",
                  "post": "Forenbeitrag", "resource": "Datei", "folder": "Ordner",
                  "url": "Link", "page": "Seite", "forum": "Forum", "label": "Text",
                  "item": "Eintrag"},
        "fields": {"title": "Titel", "text": "Beschreibung", "files": "Dateien",
                   "dates": "Termine", "visibility": "Sichtbarkeit/Verfügbarkeit",
                   "due": "Abgabetermin", "cutoff": "Sperrdatum", "opens": "Öffnungszeit",
                   "replies": "Antworten", "activity": "Aktivität"},
    },
}
ACCENT = {"overdue": "#c0392b", "due": "#d68910", "done": "#7f8c8d",
          "locked": "#5b6b8c", "later": "#2e6da4", "nodate": "#2e6da4"}
BADGE = {"NEW": "#1e8449", "CHANGED": "#d68910", "REMOVED": "#c0392b"}


def fmt(ts, L, sep=" "):
    if not ts:
        return L["no_date"]
    d = datetime.fromtimestamp(ts)
    return f"{L['weekdays'][d.weekday()]} {d:%d.%m.}{sep}{d:%H:%M}"


def short_course(name):
    return name.split(" - ", 1)[-1].split(" (")[0]


def notes(t, r, L, sep="; "):
    out = [L[t["kind"]] if t["kind"] in ("page", "quiz") else "",
           L["unknown"] if t["unknown"] else "", t["locked"],
           L["opens"].format(x=fmt(t["opens"], L)) if t["opens"] > r["generated"] else ""]
    return sep.join(x for x in out if x)


def problem(p, L):
    return L["problem_line"].format(course=p["course"] or L["general"],
                                    part=L["parts"].get(p["part"], p["part"]), error=p["error"])


def change(c, L):
    """-> (kind, text) for one change entry."""
    if c["kind"] == "BASELINE":
        return "BASELINE", L["baseline"]
    text = f"{L['types'].get(c['type'], c['type'])}: {c['name']}"
    if c["when"] and c["type"] in ("assign", "quiz"):
        key = "from_due" if c["type"] == "assign" else "from_closes"
        text += f" ({L[key].format(x=fmt(c['when'], L))})"
    if c["fields"]:
        text += " [" + ", ".join(L["fields"].get(f, f) for f in c["fields"]) + "]"
    return c["kind"], text


def render(r, short, L):
    out = []
    if r["problems"]:
        out += ["!! " + L["problem_head"].upper().rstrip(".") + " !!"] + [problem(p, L) for p in r["problems"]] + [""]
    for s in r["sections"]:
        if s["tasks"] and (not short or s["id"] in ("overdue", "due")):
            out.append(L[s["id"]].format(days=r["days"]))
            for t in s["tasks"]:
                n = notes(t, r, L)
                out.append(f"{'[x]' if t['done'] else '[ ]'} {fmt(t['due'], L)} "
                           f"{short_course(t['course'])}: {t['name']}" + (f" ({n})" if n else ""))
            out.append("")
    if r["changes"]:
        out.append(L["changes_up"])
        for c in r["changes"]:
            out.append(c["course"])
            for x in c["items"]:
                kind, text = change(x, L)
                out.append("  " + (f"{L.get(kind, kind)}  " if kind != "BASELINE" else "") + text)
    return "\n".join(out) or L["nothing"]


def pill(text, color):
    return (f'<span style="background:{color};color:#fff;font-size:11px;font-weight:bold;'
            f'padding:2px 7px;border-radius:9px;white-space:nowrap">{escape(text)}</span>')


def render_html(r, L):
    e = escape
    d = datetime.fromtimestamp(r["generated"])
    stamp = f"{L['days_long'][d.weekday()]}, {d:%d.%m.%Y}"
    body = [f'<h1 style="margin:0 0 4px;font-size:22px">{e(L["title"])}</h1>'
            f'<div style="color:#888;font-size:13px;margin-bottom:18px">{e(stamp)}'
            f' &middot; {e(L["courses"].format(n=r["courses"]))}</div>']
    if r["problems"]:
        items = "".join(f"<li>{e(problem(p, L))}</li>" for p in r["problems"])
        body.append('<div style="background:#fdecea;border-left:4px solid #c0392b;'
                    'padding:10px 14px;margin-bottom:18px;border-radius:4px">'
                    f'<b>{e(L["problem_head"])}</b> {e(L["problem_text"])}'
                    f'<ul style="margin:6px 0 0;padding-left:18px">{items}</ul></div>')
    shown = False
    for sec in r["sections"]:
        if not sec["tasks"]:
            continue
        shown = True
        color = ACCENT.get(sec["id"], "#555")
        rows = []
        for t in sec["tasks"]:
            due = fmt(t["due"], L, "<br>") if t["due"] else e(L["no_date"])
            style = "color:#999;text-decoration:line-through;" if t["done"] else ""
            mark = "&#10003; " if t["done"] else ""
            n = notes(t, r, L)
            note = f'<div style="color:#888;font-size:12px">{e(n)}</div>' if n else ""
            rows.append(
                '<tr><td style="padding:7px 10px 7px 0;font-size:13px;color:#555;'
                f'white-space:nowrap;vertical-align:top">{due}</td>'
                f'<td style="padding:7px 0;vertical-align:top;{style}">{mark}<b>{e(t["name"])}</b>'
                f'<div style="color:#888;font-size:12px">{e(short_course(t["course"]))}</div>{note}</td></tr>')
        body.append(
            f'<h2 style="margin:22px 0 6px;font-size:15px;color:{color};'
            f'border-bottom:2px solid {color};padding-bottom:4px">{e(L[sec["id"]].format(days=r["days"]))}</h2>'
            f'<table style="border-collapse:collapse;width:100%">{"".join(rows)}</table>')
    if r["changes"]:
        body.append('<h2 style="margin:26px 0 6px;font-size:15px;color:#333;'
                    f'border-bottom:2px solid #333;padding-bottom:4px">{e(L["changes"])}</h2>')
        for c in r["changes"]:
            body.append(f'<div style="margin:10px 0 3px;font-weight:bold">{e(c["course"])}</div>')
            for x in c["items"]:
                kind, text = change(x, L)
                badge = pill(L[kind], BADGE[kind]) + " " if kind in BADGE else ""
                color = "" if badge else "color:#666;"
                body.append(f'<div style="margin:3px 0;font-size:14px;{color}">{badge}{e(text)}</div>')
    elif not shown:
        body.append(f'<p>{e(L["nothing"])}</p>')
    return ('<html><body style="margin:0;padding:16px;background:#f2f3f5">'
            '<div style="max-width:640px;margin:0 auto;background:#fff;color:#222;padding:24px;'
            'border-radius:8px;font-family:-apple-system,Segoe UI,Helvetica,Arial,sans-serif;'
            f'font-size:15px;line-height:1.4">{"".join(body)}</div></body></html>')


# Every channel is a function (cfg, title, content) that raises an exception on
# failure. `content` holds the finished texts: "html" (rich email, may be None),
# "text" (full plain text) and "short" (compact text, meant for push messages).
# A channel runs when its key exists in notify.json. To add one (e.g. FCM): write
# the function, add a line to CHANNELS and add its block to notify.json.
def send_email(cfg, title, content):
    import resend  # pip install resend
    c = cfg["email"]
    resend.api_key = c["api_key"]
    resend.Emails.send({  # raises an exception with Resend's reason on failure
        "from": c.get("from", "Moodle <onboarding@resend.dev>"),
        "to": [c["to"]], "subject": title, "text": content["text"],
        **({"html": content["html"]} if content["html"] else {})})


CHANNELS = [("email", send_email)]


def main():
    cfg = json.loads((HOME / "notify.json").read_text(encoding="utf-8")) \
        if (HOME / "notify.json").exists() else {}
    lang = cfg.get("language") or (cfg.get("email") or {}).get("language") or "en"
    if lang not in TR:
        print(f'Unknown language "{lang}", using "en". Choose: {", ".join(TR)}', file=sys.stderr)
    L = TR.get(lang, TR["en"])
    if "--preview" in sys.argv:  # build the email from the last run, send nothing
        if not (HOME / "last_report.json").exists():
            sys.exit("No report yet. Run the gatherer piped into notify.py once first.")
        out = HOME / "preview.html"
        report = json.loads((HOME / "last_report.json").read_text(encoding="utf-8"))
        out.write_text(render_html(report, L), encoding="utf-8")
        print(f"Preview of the report from {datetime.fromtimestamp(report['generated']):%d.%m.%Y %H:%M}"
              " (the last run)")
        print(f"Open in your browser: {out}")
        sys.exit(0)
    raw = sys.stdin.read()
    try:
        report = json.loads(raw)
        (HOME / "last_report.json").write_text(raw, encoding="utf-8")
        title = L["title"] + (L["incomplete"] if report["problems"] else "")
        content = {"html": render_html(report, L), "text": render(report, False, L),
                   "short": render(report, True, L)}
    except ValueError:
        title = L["failed_title"]
        content = {"html": None, "text": L["failed"], "short": L["failed"]}
    failed = False
    for key, send in CHANNELS:
        if key in cfg:
            try:
                send(cfg, title, content)
            except Exception as e:  # one broken channel must not stop the others
                print(f"{key} failed: {e}", file=sys.stderr)
                failed = True
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()