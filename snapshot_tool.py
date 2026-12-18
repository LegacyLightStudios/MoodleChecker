#!/usr/bin/env python3
"""Edit the saved snapshot to test change detection.

    python snapshot_tool.py

After saving, run the normal command (gatherer | notify). The email should then show:
  forgotten item  -> NEW        altered item -> CHANGED
  added fake item -> REMOVED    reset course -> first check (baseline)
Every run of the gatherer saves a fresh snapshot, so edit again for the next test.
"""
import shutil, sys

from moodle_overview import HOME, load, save_private


def label(snapshot, cid):
    # The name is saved by the gatherer; older snapshots get it after the next run.
    return snapshot[cid].get("name") or f"course {cid}"


def show_items(items):
    keys = list(items)
    for number, key in enumerate(keys, 1):
        v = items[key]
        print(f"  {number:3}) [{v.get('kind', '?')}] {v.get('name') or v.get('label', key)}")
    return keys


def numbers(words, keys):
    picked = [keys[int(w) - 1] for w in words if w.isdigit() and 0 < int(w) <= len(keys)]
    if len(picked) != len(words):
        print("  (some numbers were not valid and were skipped)")
    return picked


def edit_course(snapshot, cid, changed):
    while True:
        course = snapshot[cid]
        print(f"\n{label(snapshot, cid)}")
        keys = show_items(course["items"])
        print("\n  f 1 2  forget (shows as NEW)    c 3  alter (shows as CHANGED)\n"
              "  a      add fake entry (REMOVED) r  reset whole course (first check)\n"
              "  b      back")
        cmd, *args = input("> ").split()
        if cmd == "f":
            for key in numbers(args, keys):
                del course["items"][key]
                changed.append(f"forgot {key}")
        elif cmd == "c":
            for key in numbers(args, keys):
                parts = course["items"][key]["parts"]
                if parts:
                    parts[next(iter(parts))] = "altered-by-test"
                    changed.append(f"altered {key}")
        elif cmd == "a":
            name = input("Name of the fake entry: ") or "Test entry"
            course["items"][f"assign:fake-{len(course['items'])}"] = {
                "kind": "assign", "name": name, "when": 0, "parts": {"due": "x"}}
            changed.append("added fake")
        elif cmd == "r":
            del snapshot[cid]
            changed.append(f"reset {cid}")
            return
        elif cmd == "b":
            return


def main():
    files = sorted(HOME.glob("snapshot_*.json"))
    if not files:
        sys.exit("No snapshot found. Run moodle_overview.py once first.")
    path = files[0]
    if len(files) > 1:
        for n, f in enumerate(files, 1):
            print(f"  {n}) {f.name}")
        path = files[int(input("Which one? ")) - 1]
    snapshot, changed = load(path), []
    while True:
        print("\nCourses in the snapshot:")
        ids = list(snapshot)
        for n, cid in enumerate(ids, 1):
            print(f"  {n}) {label(snapshot, cid)}: {len(snapshot[cid]['items'])} entries")
        cmd = input("Number to edit, w = save and quit, q = quit without saving: ").strip()
        if cmd == "q":
            return
        if cmd == "w":
            shutil.copy(path, path.with_suffix(".bak"))  # backup of the previous state
            save_private(path, snapshot)
            print(f"Saved ({len(changed)} edits), backup: {path.with_suffix('.bak').name}")
            return
        if cmd.isdigit() and 0 < int(cmd) <= len(ids):
            edit_course(snapshot, ids[int(cmd) - 1], changed)


if __name__ == "__main__":
    main()