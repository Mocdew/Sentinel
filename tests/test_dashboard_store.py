"""Step 5.0: the dashboard database and the evidence connector."""
import pytest
from sqlalchemy import select

from amlengine.dashboard import connectors, db
from tests.dashboard_env import build_world


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    return build_world(tmp_path_factory.mktemp("store"))


def test_runs_load_once_with_findings_flags_and_queue(world):
    eng = db.connect(world.database_url)
    con = connectors.make("file_export", world.data_dir, world.schema_path)
    assert db.load_runs(eng, world.reports_dir, con) == ["run-test"]
    assert db.load_runs(eng, world.reports_dir, con) == []           # loading again adds nothing
    n = db.counts(eng)
    assert n["runs"] == 1 and n["findings"] > 0 and n["ml_flags"] == 1 and n["queue"] == 4
    with eng.connect() as cx:
        run = cx.execute(select(db.runs)).mappings().one()
        assert run["data_current"] and run["has_queue"] and run["profile_version"] == 1
        linked = cx.execute(select(db.findings.c.customer_id).where(db.findings.c.entity == "transactions")).scalars().all()
    assert linked and all(c and c.startswith("C") for c in linked)


def test_findings_from_another_dataset_are_not_linked_to_customers(world, tmp_path):
    from tests.dashboard_env import build_world as bw
    other = bw(tmp_path, seed=12)                     # same IDs, different people
    eng = db.connect(f"sqlite:///{tmp_path / 'x.db'}")
    db.load_runs(eng, world.reports_dir, connectors.make("file_export", other.data_dir, other.schema_path))
    with eng.connect() as cx:
        assert cx.execute(select(db.runs.c.data_current)).scalar_one() is False
        assert set(cx.execute(select(db.findings.c.customer_id)).scalars()) == {None}


def test_connector_gives_profile_accounts_and_transactions(world):
    con = connectors.make("file_export", world.data_dir, world.schema_path)
    cid = con.ds.tables["transactions"][0]["customer_id"]
    assert con.customer(cid)["customer_id"] == cid
    assert all(a["customer_id"] == cid for a in con.accounts(cid))
    tx = con.transactions(cid, limit=5)
    assert tx and all(t["customer_id"] == cid for t in tx)
    assert [t["timestamp"] for t in tx] == sorted((t["timestamp"] for t in tx), reverse=True)
    with pytest.raises(ValueError, match="unknown evidence connector"):
        connectors.make("core_banking", world.data_dir, world.schema_path)
