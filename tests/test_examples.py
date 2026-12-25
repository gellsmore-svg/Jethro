import runpy
from pathlib import Path


def test_the_changed_understanding_example_shows_what_it_says():
    path = Path(__file__).resolve().parents[1] / "examples" / "changed_understanding.py"
    seen = runpy.run_path(str(path))["main"]()
    assert seen["tasks_reached"] == ["task-check", "task-summary"]
    assert seen["evidence_kept"] == ["ed/note/n-1@1", "ed/note/n-2@1"]
    assert seen["task-check"] == {"publish": "under_reconsideration", "archive": "uncertain"}
    assert seen["task-summary"] == {"publish": "under_reconsideration", "archive": "realised"}
    assert len(seen["why_the_summary_is_being_reconsidered_for_publishing"]) == 2
