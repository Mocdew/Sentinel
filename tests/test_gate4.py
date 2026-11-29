"""Step 4.4: Gate 4 passes end to end on the invented test sources, and touches nothing real."""
from amlengine.config import DEFAULT_POLICIES, DEFAULT_PROFILE, DEFAULT_SCHEMA
from amlengine.data import file_sha256
from amlengine.watcher.gate import render_gate4, run_gate
from amlengine.watcher.sources import DEFAULT_WATCHER


def test_gate4_passes_and_leaves_the_real_profile_alone(tmp_path):
    before = file_sha256(DEFAULT_PROFILE)
    result = run_gate(profile_path=DEFAULT_PROFILE, policies_dir=DEFAULT_POLICIES, schema_path=DEFAULT_SCHEMA,
                      watcher_path=DEFAULT_WATCHER, work=tmp_path)
    failed = [c for c in result["checks"] if not c["passed"]]
    assert failed == [], render_gate4(result)
    assert file_sha256(DEFAULT_PROFILE) == before
    assert "GATE 4 PASSED" in render_gate4(result)
