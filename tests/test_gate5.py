"""Step 5.6: Gate 5 passes, and fails when a role is given another role's action."""
import pytest

from amlengine.dashboard import demo, gate


def test_gate5_passes(tmp_path):
    result = gate.run_gate5(work=tmp_path)
    assert [c for c in result["checks"] if not c["passed"]] == [], gate.render_gate5(result)


def test_gate5_catches_a_role_with_too_much_access(tmp_path, monkeypatch):
    real = demo.build_world

    def leaky(tmp, seed=11):
        s = real(tmp, seed)
        s.roles["analyst"]["can"] = s.roles["analyst"]["can"] + ["proposals.view", "proposals.decide"]
        return s

    monkeypatch.setattr(gate, "build_world", leaky)
    result = gate.run_gate5(work=tmp_path)
    failed = {c["check"] for c in result["checks"] if not c["passed"]}
    assert not result["passed"]
    assert "Compliance analyst sees only their screen" in failed
    assert "No role can do another role's actions (12 attempts refused)" in failed
