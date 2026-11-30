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


def test_run_data_dir_follows_moved_data_only_when_hashes_match(tmp_path):
    from amlengine.data import file_sha256
    new = tmp_path / "data"
    new.mkdir()
    (new / "customers.csv").write_text("customer_id\nC1\n")
    run_data = {"path": str(tmp_path / "data" / "synthetic"),
                "file_hashes": {"customers.csv": file_sha256(new / "customers.csv")}}
    assert gate._run_data_dir(run_data, new) == new          # same data, moved
    (new / "customers.csv").write_text("customer_id\nC2\n")
    assert gate._run_data_dir(run_data, new) is None         # different data: refuse
    assert gate._run_data_dir({"path": str(new)}, tmp_path) == new  # recorded path still there
