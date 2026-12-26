"""Turn Hevy workouts into text for WHOOP's Strength Trainer. See README.md.

    python hevy_to_whoop.py            show workouts not yet copied to WHOOP
    python hevy_to_whoop.py done ID    mark one as copied (or: done all)
"""

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

API = "https://api.hevyapp.com"
STATE = Path(__file__).parent / "state"
LB_PER_KG = 2.2046226218


def load(name, default):
    path = STATE / name
    return json.loads(path.read_text()) if path.exists() else default


def save(name, data):
    STATE.mkdir(exist_ok=True)
    tmp = STATE / (name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True))
    tmp.replace(STATE / name)


def hevy_get(path, key, **params):
    url = f"{API}{path}?{urllib.parse.urlencode(params)}"
    request = urllib.request.Request(url, headers={"api-key": key, "User-Agent": "hevy-to-whoop"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            sys.exit("Hevy rejected the API key. Check HEVY_API_KEY (it needs Hevy Pro).")
        sys.exit(f"Hevy returned HTTP {e.code} for {path}.")
    except urllib.error.URLError as e:
        sys.exit(f"Couldn't reach Hevy: {e.reason}")


def fetch_workouts(key, count):
    """The newest `count` workouts, newest first."""
    found, page = [], 1
    while len(found) < count:
        data = hevy_get("/v1/workouts", key, page=page, pageSize=10)
        found += data.get("workouts", [])
        if page >= data.get("page_count", 1):
            break
        page += 1
    return found[:count]


def fetch_templates(key):
    found, page = {}, 1
    while True:
        data = hevy_get("/v1/exercise_templates", key, page=page, pageSize=100)
        found.update({t["id"]: t for t in data.get("exercise_templates", [])})
        if page >= data.get("page_count", 1):
            return found
        page += 1


def whoop_name(title, names):
    """Your own name from state/names.json, else 'Bench Press (Barbell)' -> 'Barbell Bench Press'."""
    if title in names:
        return names[title]
    match = re.fullmatch(r"(.+?) \((Barbell|Dumbbell|Cable|Machine|Smith Machine|Kettlebell|Band)\)", title)
    return f"{match[2]} {match[1]}" if match else title


def number(value):
    return f"{value:.1f}".rstrip("0").rstrip(".")


def describe_set(s, unit):
    parts = []
    if s.get("reps") is not None:
        parts.append(f"{number(s['reps'])} reps")
    if s.get("duration_seconds") is not None:
        parts.append(f"{number(s['duration_seconds'])} seconds")
    if s.get("distance_meters") is not None:
        parts.append(f"{number(s['distance_meters'])} meters")
    if s.get("custom_metric") is not None:
        parts.append(f"{number(s['custom_metric'])} floors/steps")
    text = ", ".join(parts) or "no reps logged"
    if s.get("weight_kg"):
        weight = s["weight_kg"] * (LB_PER_KG if unit == "lb" else 1)
        text += f" @ {number(weight)} {unit}"
    label = {"warmup": "warm-up", "dropset": "drop set", "failure": "to failure"}.get(s.get("type"))
    return f"{text} ({label})" if label else text


def local_time(iso):
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone()


def format_workout(workout, names, unit="lb", warmups=True):
    lines = [workout.get("title") or "Workout"]
    supersets = {}
    for exercise in workout["exercises"]:
        sets = [s for s in exercise["sets"] if warmups or s.get("type") != "warmup"]
        if not sets:
            continue
        heading = whoop_name(exercise["title"], names)
        group = exercise.get("superset_id")
        if group is not None:
            heading += f" (superset {supersets.setdefault(group, len(supersets) + 1)})"
        lines += ["", heading]
        lines += [f"Set {i}: {describe_set(s, unit)}" for i, s in enumerate(sets, 1)]
    return "\n".join(lines)


def custom_exercises(workouts, templates, names):
    """Exercises you created in Hevy, which WHOOP is unlikely to know, with their muscle groups."""
    found = {}
    for exercise in (e for w in workouts for e in w["exercises"]):
        template = templates.get(exercise["exercise_template_id"], {})
        if template.get("is_custom") and exercise["title"] not in names:
            muscles = [template.get("primary_muscle_group"), *(template.get("secondary_muscle_groups") or [])]
            found[exercise["title"]] = ", ".join(m.replace("_", " ") for m in muscles if m)
    return found


def main():
    parser = argparse.ArgumentParser(description="Turn Hevy workouts into text for WHOOP's Strength Trainer.")
    parser.add_argument("command", nargs="?", choices=["show", "done"], default="show")
    parser.add_argument("id", nargs="?", help="workout ID (its first characters are enough), or 'all'")
    parser.add_argument("--last", type=int, default=10, help="how many recent workouts to check (default 10)")
    parser.add_argument("--unit", choices=["lb", "kg"], default="lb")
    parser.add_argument("--no-warmups", action="store_true", help="leave warm-up sets out")
    args = parser.parse_args()
    if args.command == "done" and not args.id:
        parser.error("done needs a workout ID, or 'all'")

    key = os.environ.get("HEVY_API_KEY")
    if not key:
        sys.exit("Set HEVY_API_KEY first. Create a key at https://developers.hevy.com/api-key (needs Hevy Pro).")

    done = load("done.json", [])
    pending = [w for w in fetch_workouts(key, args.last) if w["id"] not in done]

    if args.command == "done":
        chosen = [w for w in pending if args.id == "all" or w["id"].startswith(args.id)]
        if not chosen:
            sys.exit(f"No uncopied workout matches {args.id!r}.")
        if args.id != "all" and len(chosen) > 1:
            sys.exit(f"{args.id!r} matches {len(chosen)} workouts. Use more of the ID.")
        save("done.json", done + [w["id"] for w in chosen])
        print(f"Marked {len(chosen)} as copied to WHOOP.")
        return

    if not pending:
        print(f"Nothing new in your last {args.last} Hevy workouts.")
        return
    names = load("names.json", {})
    for workout in reversed(pending):  # oldest first
        start, end = local_time(workout["start_time"]), local_time(workout["end_time"])
        print(f"===== {start:%a %b %d %Y, %H:%M} to {end:%H:%M}   ID {workout['id'][:8]} =====")
        print(format_workout(workout, names, args.unit, not args.no_warmups), end="\n\n")
    custom = custom_exercises(pending, fetch_templates(key), names)
    if custom:
        print("Your own Hevy exercises. If WHOOP doesn't have them, use Add Custom Exercise:")
        for title, muscles in custom.items():
            print(f"  - {title}: {muscles or 'no muscle group set'}")


if __name__ == "__main__":
    main()
