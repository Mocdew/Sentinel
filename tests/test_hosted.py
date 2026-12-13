"""The Vercel bundle (`amlengine api bundle`) and the hosted start-up: no database to set up, nothing real touched."""
import pytest

from amlengine.api.hosted import MARKER, create_hosted_app, make_bundle
from amlengine.config import ROOT

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

needs_build = pytest.mark.skipif(not (ROOT / "web" / "dist" / "index.html").exists()
                                 or not any((ROOT / "reports").glob("run-*/results.json")),
                                 reason="needs built screens in web/dist and model results in reports/")


@needs_build
def test_bundle_starts_hosted_on_a_temporary_copy(tmp_path):
    out = make_bundle(tmp_path / "bundle", build_web=False)
    for f in ("index.py", "requirements.txt", "vercel.json", ".python-version", MARKER, "web/dist/index.html"):
        assert (out / f).exists(), f
    for left_out in ("dashboard", "audit", "data/feedback"):
        assert not (out / left_out).exists(), left_out   # the real database, audit log and decisions stay home
    assert "fastapi==" in (out / "requirements.txt").read_text()

    (out / ".vercel").mkdir()
    (out / ".vercel" / "project.json").write_text("{}")
    make_bundle(out, build_web=False)
    assert (out / ".vercel" / "project.json").exists()   # a rebuild keeps the Vercel project link

    work = tmp_path / "work"
    app = create_hosted_app(out, work)
    assert (work / "sentinel.db").exists() and (work / "audit_log.jsonl").exists()
    c = TestClient(app, base_url="https://sentinel.example")
    assert c.get("/").status_code == 200
    facts = c.get("/api/public").json()
    assert facts["demo"] is True


def test_bundle_refuses_a_folder_it_did_not_make(tmp_path):
    (tmp_path / "x.txt").write_text("mine")
    with pytest.raises(ValueError, match="not made by this command"):
        make_bundle(tmp_path, build_web=False)
    with pytest.raises(ValueError, match="choose a folder"):
        make_bundle(ROOT, build_web=False)
