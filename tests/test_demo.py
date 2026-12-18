import json
from pathlib import Path

from crm_sync.demo import build_demo


def test_public_snapshot_is_generated_from_synthetic_matcher_inputs():
    generated = build_demo()
    published = json.loads((Path(__file__).parent.parent / "demo" / "data.json").read_text())
    assert published == json.loads(json.dumps(generated))
    assert published["synthetic"] is True
    assert {p["kind"] for p in published["proposals"]} == {"reparent", "chow_create", "duplicate", "create", "needs_review"}
    assert all(p["title"].startswith("Demo ") for p in published["proposals"])
    assert all(row["location"]["url"].startswith("https://operator.example/") for row in published["locations"])
