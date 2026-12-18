#!/usr/bin/env python3
"""Weekly overview of your favourite (starred) Moodle courses.

    pip install requests
    python moodle_overview.py --url https://moodle.example.edu

Options: --days 7, --token (paste a token, for single sign-on sites)
"""
import argparse, base64, getpass, hashlib, html, json, os, re, sys, time
from datetime import datetime
from pathlib import Path

import requests

HOME = Path.home() / ".moodle_overview"


TASK_TYPES = {"assign", "quiz", "lesson", "workshop", "feedback", "choice",
              "h5pactivity", "scorm", "forum"}


class MoodleError(Exception):
    pass


def save_private(path, data):
    HOME.mkdir(mode=0o700, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.chmod(tmp, 0o600)
    tmp.replace(path)


def load(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def default_url():
    """MOODLE_URL from the environment, else the one saved by setup.py."""
    if os.environ.get("MOODLE_URL"):
        return os.environ["MOODLE_URL"]
    try:
        return (HOME / "moodle_url").read_text(encoding="utf-8").strip() or None
    except FileNotFoundError:
        return None


def flatten(params, prefix=""):
    """{'courseids': [5]} -> {'courseids[0]': 5}, the format Moodle expects."""
    out = {}
    items = params.items() if isinstance(params, dict) else enumerate(params)
    for key, value in items:
        name = f"{prefix}[{key}]" if prefix else str(key)
        if isinstance(value, (dict, list)):
            out.update(flatten(value, name))
        else:
            out[name] = value
    return out


def post(url, data):
    r = requests.post(url, data=data, timeout=30)
    r.raise_for_status()
    try:
        return r.json()
    except ValueError:
        where = r.url.split("?")[0]
        raise MoodleError(f"Got a web page instead of data from {where}\n"
                          "Check that --url is only the Moodle start address "
                          "(no /login/index.php or /my/).")


def login(base, token_arg):
    cache = HOME / "token.json"
    tokens = load(cache)
    if token_arg is None and base in tokens:
        return tokens[base]
    if token_arg is not None:
        token = token_arg.strip()
        if "token=" in token:  # moodlemobile://token=BASE64 (SSO login)
            raw = token.split("token=", 1)[1]
            token = base64.b64decode(raw).decode().split(":::")[1]
    else:
        user = input("Username: ")
        reply = post(f"{base}/login/token.php", {
            "username": user, "password": getpass.getpass(),
            "service": "moodle_mobile_app"})
        if "token" not in reply:
            raise MoodleError(f"Login failed: {reply.get('error')}\n"
                              "If your site uses single sign-on, use --token.")
        token = reply["token"]
    tokens[base] = token
    save_private(cache, tokens)  # the password is never stored
    return token


def api(base, token, function, **params):
    data = flatten(params)
    data.update(wstoken=token, wsfunction=function, moodlewsrestformat="json")
    reply = post(f"{base}/webservice/rest/server.php", data)
    if isinstance(reply, dict) and "exception" in reply:
        if reply.get("errorcode") == "invalidtoken":
            (HOME / "token.json").unlink(missing_ok=True)
            sys.exit("Token expired or invalid. Run again to log in.")
        raise MoodleError(f"{function}: {reply.get('message')}")
    return reply


def clean(text):
    text = re.sub(r"<[^>]+>", " ", text or "")
    return " ".join(html.unescape(text).split())


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()[:16]


def when(ts):
    return datetime.fromtimestamp(ts).strftime("%a %d.%m. %H:%M") if ts else "no date"


def item(kind, name, when_ts=0, **parts):
    return {"kind": kind, "name": clean(name), "when": when_ts or 0,
            "parts": {k: digest(v) for k, v in parts.items()}}


def fetch_contents(call, course):
    found, extra = {}, []
    for section in call("core_course_get_contents", courseid=course["id"]):
        found[f"section:{section['id']}"] = item(
            "section", section["name"], title=section["name"],
            text=clean(section.get("summary")))
        for m in section.get("modules", []):
            dates = {d.get("dataid"): d.get("timestamp")
                     for d in m.get("dates", [])}
            due = dates.get("duedate") or dates.get("timeclose") or 0
            info = clean(m.get("availabilityinfo") or
                         section.get("availabilityinfo"))
            locked = m.get("uservisible") is False and bool(info)
            if m["modname"] in TASK_TYPES and (locked or due):
                extra.append({"name": m["name"], "due": due, "done": False,
                              "kind": "page", "unknown": False,
                              "locked": info if locked else ""})
            found[f"module:{m['id']}"] = item(
                m["modname"], m["name"], due,
                title=m["name"],
                text=clean(m.get("description")),
                files=sorted(str([c.get("filename"), c.get("filesize"),
                                  c.get("timemodified"),
                                  c.get("type") == "url" and c.get("fileurl")])
                             for c in m.get("contents", [])),
                dates=[d.get("timestamp") for d in m.get("dates", [])],
                visibility=[m.get("visible"), m.get("uservisible"), info])
    course["extra"] = extra
    return found


def fetch_forums(call, course):
    found = {}
    for forum in call("mod_forum_get_forums_by_courses", courseids=[course["id"]]):
        reply = call("mod_forum_get_forum_discussions",
                     forumid=forum["id"], perpage=50)
        for d in reply["discussions"]:
            found[f"post:{d['discussion']}"] = item(
                "post", f"{clean(forum['name'])}: {clean(d['name'])}",
                text=clean(d.get("message")), replies=d.get("numreplies"),
                activity=d.get("timemodified"))
    return found


def fetch_assignments(call, course):
    found, tasks = {}, []
    reply = call("mod_assign_get_assignments", courseids=[course["id"]])
    # A single locked or other-group assignment only causes a "module" warning;
    # the accessible ones are still returned. Other warnings are real failures.
    for w in reply.get("warnings", []):
        if w.get("item") != "module" and w.get("itemtype") != "module":
            raise MoodleError(w.get("message"))
    for c in reply["courses"]:
        for a in c["assignments"]:
            due, done, unknown = a.get("duedate", 0), False, False
            try:
                status = call("mod_assign_get_submission_status", assignid=a["id"])
                last = status.get("lastattempt", {})
                sub = (last.get("teamsubmission") if a.get("teamsubmission")
                       else last.get("submission")) or {}
                done = sub.get("status") == "submitted"
                due = last.get("extensionduedate") or due
            except (MoodleError, requests.RequestException):
                unknown = True
            found[f"assign:{a['id']}"] = item(
                "assign", a["name"], due,
                due=due, cutoff=a.get("cutoffdate"), text=clean(a.get("intro")))
            tasks.append({"name": a["name"], "due": due, "done": done, "kind": "assign",
                          "unknown": unknown, "opens": a.get("allowsubmissionsfromdate", 0)})
    return found, tasks


def fetch_quizzes(call, course):
    found, tasks = {}, []
    reply = call("mod_quiz_get_quizzes_by_courses", courseids=[course["id"]])
    for q in reply["quizzes"]:
        due, done, unknown = q.get("timeclose", 0), False, False
        try:
            attempts = call("mod_quiz_get_user_attempts",
                            quizid=q["id"], status="finished")["attempts"]
            done = bool(attempts)
        except (MoodleError, requests.RequestException):
            unknown = True
        found[f"quiz:{q['id']}"] = item(
            "quiz", q["name"], due,
            opens=q.get("timeopen"), due=due)
        tasks.append({"name": q["name"], "due": due, "done": done, "kind": "quiz",
                      "unknown": unknown, "opens": q.get("timeopen", 0)})
    return found, tasks


def fetch_events(call, since):
    events, last = [], 0
    while True:
        extra = {"aftereventid": last} if last else {}
        page = call("core_calendar_get_action_events_by_timesort",
                    timesortfrom=since, limitnum=50, **extra)["events"]
        events += page
        if len(page) < 50:
            return events
        last = page[-1]["id"]


def entry(kind, v, fields=()):
    return {"kind": kind, "type": v.get("kind", "item"), "when": v.get("when", 0),
            "name": v.get("name") or v.get("label", ""), "fields": list(fields)}


def diff(old, new):
    out = []
    for key, value in new.items():
        if key not in old:
            out.append(entry("NEW", value))
        elif old[key]["parts"] != value["parts"]:
            out.append(entry("CHANGED", value, [k for k, v in value["parts"].items()
                                                if old[key]["parts"].get(k) != v]))
    return out + [entry("REMOVED", v) for k, v in old.items() if k not in new]


TITLES = {"overdue": "OVERDUE (last 14 days)", "done": "DONE (due in the last 14 days)",
          "due": "DUE IN THE NEXT {days} DAYS", "later": "LATER",
          "nodate": "OPEN, NO DATE",
          "locked": "NOT YET AVAILABLE, NO DUE DATE VISIBLE"}


def print_report(r):
    print(f"Moodle overview, {when(r['generated'])}, {r['courses']} starred courses")
    if r["problems"]:
        print("\n!! INCOMPLETE, check these yourself !!")
        for x in r["problems"]:
            print(f"  {x['course'] or 'General'}: could not check {x['part']} ({x['error']})")
    for sec in r["sections"]:
        print(f"\n== {TITLES[sec['id']].format(days=r['days'])} ==")
        for t in sec["tasks"]:
            extra = [x for x in (t["kind"], "status unknown" if t["unknown"] else "",
                                 t["locked"], f"available after {when(t['opens'])}"
                                 if t["opens"] > r["generated"] else "") if x]
            note = f" ({'; '.join(extra)})" if extra else ""
            print(f"  [{'x' if t['done'] else ' '}] {when(t['due'])}  "
                  f"{t['course']}: {t['name']}{note}")
        if not sec["tasks"]:
            print("  nothing found")
    print("\n== CHANGES SINCE LAST RUN ==")
    for c in r["changes"]:
        print(f"\n{c['course']}")
        for x in c["items"]:
            print("  " + (f"{x['kind']}  {x['type']}: {x['name']} {x['fields'] or ''}"
                          if x["kind"] != "BASELINE" else "First check, saved as starting point."))
    if not r["changes"]:
        print("  no changes detected")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--url", default=default_url(),
                   help="Moodle address (default: MOODLE_URL or saved by setup.py)")
    p.add_argument("--days", type=int, default=7)
    p.add_argument("--token")
    p.add_argument("--json", action="store_true", help="output for notify.py")
    p.add_argument("--no-save", action="store_true",
                   help="do not update the snapshot (repeatable tests)")
    args = p.parse_args()
    if not args.url:
        sys.exit("No Moodle address. Use --url, set MOODLE_URL or run setup.py.")
    base = args.url.rstrip("/")
    if not base.startswith("https://"):
        sys.exit("Use an https:// address, otherwise your password is exposed.")

    token = login(base, args.token)
    call = lambda function, **kw: api(base, token, function, **kw)
    me = call("core_webservice_get_site_info")
    courses = [c for c in call("core_enrol_get_users_courses", userid=me["userid"])
               if c.get("isfavourite")]
    if not courses:
        sys.exit("No starred courses found. Star them under 'My courses'.")

    snapshot_file = HOME / f"snapshot_{digest([base, me['userid']])}.json"
    snapshot = load(snapshot_file)
    now = int(time.time())
    changes, tasks, problems = [], [], []

    for course in courses:
        cid, name = str(course["id"]), clean(course["fullname"])
        print(f"Checking {name} ...", file=sys.stderr, flush=True)
        old = snapshot.get(cid, {}).get("items", {})
        new = {}
        parts = [("contents", fetch_contents, ("section:", "module:")),
                 ("forums", fetch_forums, ("post:",)),
                 ("assignments", fetch_assignments, ("assign:",)),
                 ("quizzes", fetch_quizzes, ("quiz:",))]
        known = set(snapshot.get(cid, {}).get("checked", []))
        checked, compare_old, compare_new = set(known), {}, {}
        for part, fetch, prefixes in parts:
            previous = {k: v for k, v in old.items() if k.startswith(prefixes)}
            try:
                result = fetch(call, course)
            except (MoodleError, requests.RequestException, KeyError) as e:
                problems.append({"course": name, "part": part, "error": str(e)})
                new.update(previous)  # keep the old state, report nothing
                continue
            if part in ("assignments", "quizzes"):
                result, found_tasks = result
                tasks += [dict(t, course=name) for t in found_tasks]
            new.update(result)
            if part in known:  # first successful check is only a baseline
                compare_old.update(previous)
                compare_new.update(result)
            checked.add(part)
        for x in course.get("extra", []):
            same = [t for t in tasks if t["course"] == name and t["name"] == x["name"]]
            if not same:
                tasks.append(dict(x, course=name))
            elif x["locked"]:
                same[0]["locked"] = x["locked"]
        if not known:
            changes.append((name, [{"kind": "BASELINE", "type": "", "name": "", "when": 0, "fields": []}]))
        elif lines := diff(compare_old, compare_new):
            changes.append((name, lines))
        snapshot[cid] = {"name": name, "items": new, "checked": sorted(checked)}

    # Calendar: catches deadlines from other activity types.
    names = {c["id"]: clean(c["fullname"]) for c in courses}
    try:
        for e in fetch_events(call, now - 14 * 86400):
            cid = (e.get("course") or {}).get("id")
            if cid in names and not any(
                    t["course"] == names[cid] and t["due"] == e["timesort"]
                    for t in tasks):
                tasks.append({"course": names[cid], "name": e["name"],
                              "due": e["timesort"], "done": False, "kind": "event",
                              "unknown": False, "locked": ""})
    except (MoodleError, requests.RequestException, KeyError) as e:
        problems.append({"course": "", "part": "calendar", "error": str(e)})

    sections = []

    def show(sid, selected):
        rows = [{"course": t["course"], "name": clean(t["name"]), "due": t["due"],
                 "done": t["done"], "kind": t["kind"], "unknown": t["unknown"],
                 "opens": t.get("opens", 0), "locked": t.get("locked", "")}
                for t in sorted(selected, key=lambda t: t["due"])]
        sections.append({"id": sid, "tasks": rows})

    end = now + args.days * 86400
    show("overdue", [t for t in tasks if not t["done"]
         and now - 14 * 86400 <= t["due"] < now and t["due"]])
    show("done", [t for t in tasks if t["done"]
         and now - 14 * 86400 <= t["due"] < now])
    show("due", [t for t in tasks if now <= t["due"] <= end])
    show("later", [t for t in tasks if t["due"] > end and not t["done"]])
    show("nodate", [t for t in tasks if not t["due"] and not t["done"]
                    and not t.get("locked")])
    show("locked", [t for t in tasks if t.get("locked") and not t["due"]])
    report = {"version": 2, "days": args.days, "generated": now, "courses": len(courses),
              "problems": problems, "sections": sections,
              "changes": [{"course": c, "items": x} for c, x in changes]}
    if args.json:
        print(json.dumps(report), flush=True)
    else:
        print_report(report)
    if not args.no_save:
        save_private(snapshot_file, snapshot)


if __name__ == "__main__":
    try:
        main()
    except (MoodleError, requests.RequestException) as error:
        sys.exit(f"Error, nothing was checked: {error}")