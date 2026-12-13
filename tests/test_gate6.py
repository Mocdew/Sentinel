"""Step 6.6: Gate 6 passes, and fails when a role gets another role's action or a route is left out of its table.

Gate 5 runs on its own in test_gate5.py, and `npm run build` in the real gate; here the screens are a stand-in
built folder, so the tests need no Node.
"""
from amlengine.api import gate
from amlengine.dashboard import demo


def fake_web(tmp_path):
    dist = tmp_path / "web" / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "assets" / "index-abc.js").write_text("console.log('sentinel')\n")
    (dist / "index.html").write_text('<!doctype html><html><head><script type="module" src="/assets/index-abc.js">'
                                     '</script></head><body><div id="root"></div></body></html>\n')
    return tmp_path / "web"


def test_gate6_passes(tmp_path):
    result = gate.run_gate6(work=tmp_path / "work", web_dir=fake_web(tmp_path), build=False, include_gate5=False)
    assert [c for c in result["checks"] if not c["passed"]] == [], gate.render_gate6(result)
    assert len(result["checks"]) == 11


def test_gate6_catches_a_leaky_role_and_an_unlisted_route(tmp_path, monkeypatch):
    real = demo.build_world

    def leaky(tmp, seed=11):
        s = real(tmp, seed)
        s.roles["analyst"]["can"] = s.roles["analyst"]["can"] + ["proposals.view", "proposals.decide"]
        return s

    monkeypatch.setattr(gate, "build_world", leaky)
    monkeypatch.setattr(gate, "ROUTES", [r for r in gate.ROUTES if r[1] != "/api/trend"])
    result = gate.run_gate6(work=tmp_path / "work", web_dir=fake_web(tmp_path), build=False, include_gate5=False)
    failed = {c["check"] for c in result["checks"] if not c["passed"]}
    assert not result["passed"]
    assert "Every API route is in the gate's permission table" in failed
    assert "Each role is refused (403) every route outside its permissions, and reads its own (200)" in failed


def test_the_screens_check_fails_without_a_build(tmp_path):
    name, ok, detail = gate._screens(tmp_path / "web", False, None)
    assert not ok and "index.html" in detail


def test_the_screens_check_refuses_an_inline_script(tmp_path):
    web = fake_web(tmp_path)
    page = web / "dist" / "index.html"
    page.write_text(page.read_text().replace("<head>", "<head><script>document.title='x'</script>"))
    from amlengine.dashboard.settings import Settings
    name, ok, detail = gate._screens(web, False, Settings.load())
    assert not ok and "1 inline scripts" in detail
