"""Step 4.1: reading sources, obligation sentences, and what changed."""
from pathlib import Path

import pytest

from amlengine.config import Profile
from amlengine.watcher import diff, obligations, parse
from amlengine.watcher.countries import to_code
from amlengine.watcher.sources import DEFAULT_WATCHER, WatcherConfig

FIX = Path(__file__).parent / "fixtures" / "watcher"
CFG = WatcherConfig.load(DEFAULT_WATCHER)


def read(stage, source_id):
    s = CFG.source(source_id)
    return parse.read(s, s.offline_path(FIX / stage).read_bytes())


def test_country_names_become_codes_and_prose_does_not():
    assert to_code("Democratic People's Republic of Korea (DPRK)") == "KP"
    assert to_code("Iran (Islamic Republic of)") == "IR"
    assert to_code("Turkey") == to_code("Türkiye") == "TR"
    assert to_code("Statement agreed by the Plenary in Paris, France") is None


def test_country_list_reads_only_its_own_section():
    cfa = read("v1", "fatf_call_for_action")
    im = read("v1", "fatf_increased_monitoring")
    assert cfa["items"] == ["IR", "KP", "MM"]          # not France from the prose, not Germany below
    assert im["items"] == ["BG", "CM", "HT"]


def test_layout_change_is_an_extraction_error_not_an_empty_list():
    s = CFG.source("fatf_call_for_action")
    with pytest.raises(parse.ExtractionError, match="no heading containing 'call for action'"):
        parse.read(s, (FIX / "broken" / "fatf_call_for_action.html").read_bytes())
    with pytest.raises(parse.ExtractionError, match="found 0 countries"):
        parse.country_list(b"<h2>Call for action</h2><p>Nothing listed yet.</p><h2>Other</h2>", "call for action")


def test_un_xml_maps_to_our_sanctions_schema():
    got = read("v1", "un_consolidated")["items"]
    assert sorted(got) == ["TSe.001", "TSi.001", "TSi.002", "TSi.003"]
    e = got["TSi.001"]
    assert e == {"entry_id": "TSi.001", "list_name": "UN-CONSOLIDATED", "full_name": "KORVAN DELTRAX",
                 "aliases": ["Deltrax Korvan"], "entity_type": "individual", "country": "IR",
                 "date_of_birth": "1966-04-11", "listed_date": "2019-05-02"}
    assert got["TSe.001"]["entity_type"] == "entity" and got["TSe.001"]["country"] == "KP"
    with pytest.raises(parse.ExtractionError, match="CONSOLIDATED_LIST"):
        parse.un_xml(b"<html/>")


def test_publications_from_rss_atom_and_html():
    assert sorted(read("v1", "fatf_publications")["items"]) == ["pub-001", "pub-002"]
    atom = b"""<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"><entry><id>a1</id>
      <title>T</title><link href="https://x.org/a1"/><summary>&lt;p&gt;Body text&lt;/p&gt;</summary></entry></feed>"""
    assert parse.publications(atom)["items"]["a1"]["text"] == "Body text"
    html = b"<article><h3><a href='/p/9'>New guidance</a></h3><time datetime='2026-11-01'>1 Nov</time></article>"
    item = parse.publications(html)["items"]["/p/9"]
    assert item["title"] == "New guidance" and item["date"] == "2026-11-01"


@pytest.mark.parametrize("text,value,unit", [
    ("Records must be kept for at least five years.", 5, "years"),
    ("Reports shall be filed within 14 calendar days.", 14, "days"),
    ("Wires of USD/EUR 1,000 or more must carry originator information.", 1000, "USD"),
    ("Transactions above 15,000 EUR require due diligence.", 15000, "USD"),
    ("A decision is required within thirty (30) days.", 30, "days"),
])
def test_obligation_numbers_are_extracted(text, value, unit):
    obs = obligations.extract(text, CFG.obligations["obligation_words"])
    assert [(o.value, o.unit) for o in obs] == [(value, unit)]


def test_sentences_without_an_obligation_word_are_ignored():
    assert obligations.extract("The report covered five years of work.", CFG.obligations["obligation_words"]) == []


def test_obligations_match_settings_by_words_and_unit():
    ob = obligations.extract("Financial institutions must keep all records for at least ten years.",
                             CFG.obligations["obligation_words"])[0]
    assert obligations.matches(ob, CFG.obligations["settings"]) == ["record_retention_years"]
    ob = obligations.extract("Providers must share originator data within 3 days.", CFG.obligations["obligation_words"])[0]
    assert obligations.matches(ob, CFG.obligations["settings"]) == []    # days, not USD: no wire setting


def test_country_changes_compare_with_the_live_profile_value():
    s = CFG.source("fatf_increased_monitoring")
    ch = diff.country_changes(s, read("v2", s.id), ["BG", "CM", "HT"])
    assert [(c.kind, c.key) for c in ch] == [("country_added", "VN"), ("country_removed", "CM")]
    assert ch[0].before == ["BG", "CM", "HT"] and ch[0].after == ["BG", "CM", "HT", "VN"]
    assert diff.country_changes(s, read("v1", s.id), ["BG", "CM", "HT"]) == []


def test_entry_changes_first_load_then_added_removed_amended():
    s = CFG.source("un_consolidated")
    v1, v2 = read("v1", s.id), read("v2", s.id)
    first = diff.entry_changes(s, v1, None)
    assert [(c.kind, c.after) for c in first] == [("list_loaded", 4)]
    ch = diff.entry_changes(s, v2, v1["items"])
    assert [(c.kind, c.key) for c in ch] == [("entry_added", "TSi.004"), ("entry_removed", "TSi.002"),
                                             ("entry_amended", "TSi.003")]
    assert ch[2].extra["fields"] == ["aliases"]


def test_publications_first_check_is_a_baseline_then_new_items_are_read():
    s = CFG.source("fatf_publications")
    profile = Profile.load()
    v1, v2 = read("v1", s.id), read("v2", s.id)
    changes, notes = diff.publication_changes(s, v1, None, CFG.obligations, profile)
    assert changes == [] and notes[0]["result"] == "baseline"
    changes, notes = diff.publication_changes(s, v2, v1, CFG.obligations, profile)
    assert [(c.kind, c.key, c.before, c.after) for c in changes] == [
        ("obligation", "record_retention_years", 5, 10), ("publication_unmatched", "pub-004", None, None)]
    assert "at least ten years" in changes[0].evidence
    assert {n["id"]: n["result"] for n in notes}["pub-005"] == "read, no numbered obligations found"
