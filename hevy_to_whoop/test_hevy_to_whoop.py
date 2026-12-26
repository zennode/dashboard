"""Run: python -m pytest -q"""

import json
import sys

import pytest

import hevy_to_whoop as H


def a_set(**kw):
    return {"type": "normal", "weight_kg": None, "reps": None, "distance_meters": None,
            "duration_seconds": None, "custom_metric": None, **kw}


def workout(id="aaaa1111-x", **kw):
    return {"id": id, "title": "Push", "start_time": "2026-12-20T12:00:00Z", "end_time": "2026-12-20T13:00:00Z",
            "exercises": [
                {"title": "Bench Press (Barbell)", "exercise_template_id": "B", "superset_id": None, "sets": [
                    a_set(type="warmup", reps=10, weight_kg=20),
                    a_set(reps=8, weight_kg=61.23496995)]},
                {"title": "House Press", "exercise_template_id": "C", "superset_id": 0,
                 "sets": [a_set(reps=12, weight_kg=0)]},
                {"title": "Plank", "exercise_template_id": "P", "superset_id": 0,
                 "sets": [a_set(duration_seconds=60, type="failure")]}], **kw}


TEMPLATES = {"B": {"id": "B", "is_custom": False}, "P": {"id": "P", "is_custom": False},
             "C": {"id": "C", "is_custom": True, "primary_muscle_group": "chest",
                   "secondary_muscle_groups": ["upper_back"]}}


def test_format():
    assert H.format_workout(workout(), {}) == """Push

Barbell Bench Press
Set 1: 10 reps @ 44.1 lb (warm-up)
Set 2: 8 reps @ 135 lb

House Press (superset 1)
Set 1: 12 reps

Plank (superset 1)
Set 1: 60 seconds (to failure)"""


def test_kg_without_warmups():
    text = H.format_workout(workout(), {}, "kg", warmups=False)
    assert "warm-up" not in text and "Set 1: 8 reps @ 61.2 kg" in text


def test_names():
    assert H.whoop_name("Squat (Bodyweight)", {}) == "Squat (Bodyweight)"
    assert H.whoop_name("Plank", {"Plank": "Front Plank"}) == "Front Plank"


def test_custom_exercises_until_named():
    assert H.custom_exercises([workout()], TEMPLATES, {}) == {"House Press": "chest, upper back"}
    assert H.custom_exercises([workout()], TEMPLATES, {"House Press": "Chest Press"}) == {}


@pytest.fixture
def run(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(H, "STATE", tmp_path / "state")
    monkeypatch.setenv("HEVY_API_KEY", "test")
    workouts = [workout(f"{i:04d}-x") for i in range(12)]

    def fake_get(path, key, page, pageSize):
        if path == "/v1/workouts":
            return {"page": page, "page_count": 2, "workouts": workouts[(page - 1) * pageSize:page * pageSize]}
        return {"page": 1, "page_count": 1, "exercise_templates": list(TEMPLATES.values())}

    monkeypatch.setattr(H, "hevy_get", fake_get)

    def go(*args):
        monkeypatch.setattr(sys, "argv", ["hevy_to_whoop.py", *args])
        H.main()
        return capsys.readouterr().out
    return go


def test_done_workouts_are_not_shown_again(run):
    assert run("--last", "12").count("=====\n") == 12
    run("done", "0003")
    out = run("--last", "12")
    assert out.count("=====\n") == 11 and "ID 0003" not in out and "House Press: chest" in out
    with pytest.raises(SystemExit):
        run("done", "00")  # ambiguous
    run("done", "all", "--last", "12")
    assert run("--last", "12").startswith("Nothing new")
    assert len(json.loads((H.STATE / "done.json").read_text())) == 12
