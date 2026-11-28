"""Sanctions name matching: each clean-up rule, known match and non-match pairs, and the planted variants."""
from datetime import date

import pytest

from amlengine.config import DataModel, Phase3Config, Profile
from amlengine.data import Dataset
from amlengine.ml import names
from amlengine.ml.names import adjust, clean, explain_name, name_similarity, skeleton

CFG = Phase3Config.load()


@pytest.mark.parametrize("raw,want", [
    ("JOHN SMITH", "john smith"),                         # case
    ("José Müller-Lüdenscheidt", "jose muller ludenscheidt"),  # accents and punctuation
    ("Dr. Amina  Okafor", "amina okafor"),                # honorific, repeated spaces
    ("Sheikh Omar Haddad", "omar haddad"),
    ("Kovstan Trading Ltd.", "kovstan trading"),          # company suffix
    ("Raxvos Holdings LLC", "raxvos holdings"),
    ("Ltd", "ltd"),                                       # a suffix alone stays
    ("Smith & Sons Co", "smith and sons"),
])
def test_clean_up_rules(raw, want):
    assert clean(raw) == want


@pytest.mark.parametrize("a,b", [("mikhail", "mihail"), ("yusuf", "jusuf"), ("philip", "filip"),
                                 ("aleksandr", "alexandr"), ("schmidt", "shmidt"), ("walter", "valter"),
                                 ("anna", "ana")])
def test_skeleton_folds_transliteration(a, b):
    assert skeleton(a) == skeleton(b)


@pytest.mark.parametrize("party,listed,why", [
    ("Kuvstan Drarax", "Kovstan Drarax", "One-letter difference in the first name"),
    ("Kovstan Drarrax", "Kovstan Drarax", "One-letter difference in the surname"),
    ("Yusuf Kovalchuk", "Jusuf Kowalchuk", "spelt differently"),
    ("Drarax Kovstan", "Kovstan Drarax", "in a different order"),
    ("Veklim Shadra", "Veklim Quoeth Shadra", "the middle name 'Quoeth' is missing"),
    ("DR. kovstan  DRARAX", "Kovstan Drarax", "Exactly the same"),
])
def test_known_matches(party, listed, why):
    assert name_similarity(clean(party), clean(listed)) >= 0.9
    assert why in explain_name(party, listed, False)


@pytest.mark.parametrize("a,b", [("Amina Okafor", "Kovstan Drarax"), ("John Smith", "Jane Smythe-Jones"),
                                 ("Kovstan", "Kovstan Drarax Veklim"),     # one shared word is not a match
                                 ("Grace Mensah", "Grace Novak")])
def test_known_non_matches(a, b):
    assert name_similarity(clean(a), clean(b)) < 0.9


def test_date_of_birth_and_country_move_the_score():
    a = CFG.get("names.adjust")
    d, other = date(1970, 5, 1), date(1985, 5, 1)
    assert adjust(0.9, d, d, "FR", "FR", a)[0] == pytest.approx(0.97)
    s, notes = adjust(1.0, other, d, "FR", "FR", a)
    assert s == pytest.approx(0.77) and notes[0].startswith("different date of birth")
    assert adjust(1.0, None, d, "XX", "FR", a) == (pytest.approx(0.95), ["no date of birth recorded to compare",
                                                                         "different country (XX against FR)"])


@pytest.fixture(scope="module")
def generated(tmp_path_factory):
    from amlengine.generator import generate
    out = tmp_path_factory.mktemp("names")
    generate(out, Profile.load(), DataModel.load(), seed=7, as_of=date(2026, 11, 28), n_customers=400)
    return out


def test_planted_variants_found_and_namesakes_reported(generated):
    from amlengine.ml.truth import load_truth
    ds = Dataset.load(generated, DataModel.load())
    truth = load_truth(generated, CFG)
    cands = names.score_all(ds, CFG, truth.as_of)
    thr = names.choose_threshold(cands, truth, CFG.get("names.tune_windows"), CFG)
    by = {(c["entity"], c["record_id"]): c for c in cands}
    variants = truth.labels_where(typologies=["sanctions_name_variant"])
    hit = [lb for lb in variants if by.get((lb["entity"], lb["record_ids"]), {}).get("score", 0) >= thr]
    assert any(lb["label_id"] == "L039" for lb in hit)
    assert len(hit) / len(variants) >= 0.95
    test = [lb for lb in variants if lb["split"] == "test"]
    assert all(lb in hit for lb in test)
    # namesakes with a different date of birth stay below the line; the cost is the rest, which is reported
    for lb in truth.labels_where(typologies=["decoy_namesake"]):
        c = by[(lb["entity"], lb["record_ids"])]
        assert c["name_score"] == 1.0
        if "date of birth" in lb["description"]:
            assert c["score"] < thr
    flags = names.to_flags(cands, thr, "names-test", *CFG.window("test", truth.as_of))
    assert flags and all(len(f.reasons) >= 3 and "a person must review it" in f.reasons[0] for f in flags)


def test_name_matching_never_changes_san01(generated, tmp_path):
    """SAN-01 results are the rule's alone: the same with or without name-match flags in the run."""
    import json
    from amlengine.config import DEFAULT_POLICIES, DEFAULT_PROFILE, DEFAULT_SCHEMA
    from amlengine.ml.flags import write_flags
    from amlengine.ml.truth import load_truth
    from amlengine.runner import run_assessment
    _, paths = run_assessment(data_dir=generated, policies_dir=DEFAULT_POLICIES, profile_path=DEFAULT_PROFILE,
                              schema_path=DEFAULT_SCHEMA, out_root=tmp_path, audit_path=tmp_path / "a.jsonl",
                              include_drafts=True, run_id="run-n", actor="t")
    before = paths["results"].read_bytes()
    ds = Dataset.load(generated, DataModel.load())
    flags, *_ = names.run(ds, CFG, load_truth(generated, CFG))
    write_flags(paths["results"].parent, "name_match", flags)
    assert paths["results"].read_bytes() == before
    san = [f for f in json.loads(before)["findings"] if f["policy_id"] == "SAN-01"]
    assert san and all(f["finding_type"] == "breach" for f in san)
