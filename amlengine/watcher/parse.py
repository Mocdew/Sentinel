"""Reading each kind of source into plain items.

  country_list  FATF list pages -> ISO country codes
  un_xml        the UN consolidated list download -> sanctions entries (our sanctions_entries schema)
  publications  an RSS/Atom feed or an HTML listing -> publications (id, title, link, date, text)

A reader that can't find what it expects raises ExtractionError. The watcher turns
that into an alert: a page whose layout changed must never look like "no change".
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET

from .countries import to_code

HEADINGS = ["h1", "h2", "h3", "h4", "h5", "h6"]


class ExtractionError(Exception):
    pass


def _soup(content: bytes):
    from bs4 import BeautifulSoup
    return BeautifulSoup(content, "html.parser")


def _text(el) -> str:
    return re.sub(r"\s+", " ", el.get_text(" ", strip=True)).strip()


# ---------------------------------------------------------------- country lists
def country_list(content: bytes, section: str | None = None, min_items: int = 1) -> dict:
    """Country codes listed on a FATF page.

    Only headings, list items, table cells and short paragraphs whose whole text is a
    country name count, so a country mentioned in a sentence is not read as a listing.
    With `section`, only the part of the page under the heading containing that phrase
    is read, up to the next heading of the same or a higher level.
    """
    soup = _soup(content)
    if section:
        start = next((h for h in soup.find_all(HEADINGS) if section.lower() in _text(h).lower()), None)
        if start is None:
            raise ExtractionError(f"no heading containing '{section}' on the page (has the layout changed?)")
        level = int(start.name[1])
        elements = []
        for el in start.find_all_next():
            if el.name in HEADINGS and int(el.name[1]) <= level:
                break
            elements.append(el)
    else:
        elements = soup.find_all(True)
    found: dict[str, str] = {}
    for el in elements:
        if el.name in HEADINGS or el.name in ("li", "td", "th", "strong", "b", "dt") or \
                (el.name == "p" and len(_text(el)) <= 80):
            text = _text(el)
            code = to_code(text) if text else None
            if code and code not in found:
                found[code] = text
    if len(found) < min_items:
        where = f"under '{section}'" if section else "on the page"
        raise ExtractionError(f"found {len(found)} countries {where}; expected at least {min_items}")
    return {"items": sorted(found), "names": found}


# ------------------------------------------------------------------ UN list XML
def _t(el, path: str) -> str:
    x = el.find(path)
    return (x.text or "").strip() if x is not None and x.text else ""


def un_xml(content: bytes, list_name: str = "UN-CONSOLIDATED", min_items: int = 1) -> dict:
    """The UN Security Council consolidated list (scsanctions.un.org XML) as sanctions entries."""
    try:
        root = ET.fromstring(content)
    except ET.ParseError as e:
        raise ExtractionError(f"not valid XML: {e}") from e
    if root.tag != "CONSOLIDATED_LIST":
        raise ExtractionError(f"expected a CONSOLIDATED_LIST document, found <{root.tag}>")
    entries: dict[str, dict] = {}
    for kind, tag, alias_tag in (("individual", "INDIVIDUALS/INDIVIDUAL", "INDIVIDUAL_ALIAS"),
                                 ("entity", "ENTITIES/ENTITY", "ENTITY_ALIAS")):
        for el in root.findall(tag):
            ref = _t(el, "REFERENCE_NUMBER") or _t(el, "DATAID")
            name = " ".join(p for p in (_t(el, f) for f in ("FIRST_NAME", "SECOND_NAME", "THIRD_NAME", "FOURTH_NAME")) if p)
            if not ref or not name:
                raise ExtractionError("an entry has no reference number or name (has the format changed?)")
            aliases = sorted({_t(a, "ALIAS_NAME") for a in el.findall(alias_tag) if _t(a, "ALIAS_NAME")})
            country = ""
            for path in ("NATIONALITY/VALUE", "INDIVIDUAL_ADDRESS/COUNTRY", "ENTITY_ADDRESS/COUNTRY"):
                code = to_code(_t(el, path))
                if code:
                    country = code
                    break
            dob = ""
            for d in el.findall("INDIVIDUAL_DATE_OF_BIRTH"):
                if re.fullmatch(r"\d{4}-\d{2}-\d{2}", _t(d, "DATE")[:10]):
                    dob = _t(d, "DATE")[:10]
                    break
            entries[ref] = {"entry_id": ref, "list_name": list_name, "full_name": name, "aliases": aliases,
                            "entity_type": kind, "country": country, "date_of_birth": dob,
                            "listed_date": _t(el, "LISTED_ON")[:10]}
    if len(entries) < min_items:
        raise ExtractionError(f"found {len(entries)} entries; expected at least {min_items}")
    return {"items": entries, "generated_on": root.get("dateGenerated", "")}


# ---------------------------------------------------------------- publications
def _strip_html(text: str) -> str:
    if "<" in text:
        text = _soup(text.encode()).get_text(" ")
    return re.sub(r"\s+", " ", text).strip()


def publications(content: bytes, min_items: int = 1) -> dict:
    """Items from an RSS 2.0 or Atom feed, or from an HTML listing (<article> blocks)."""
    head = content.lstrip()[:200].lower()
    items: dict[str, dict] = {}
    if head.startswith(b"<?xml") or head.startswith(b"<rss") or head.startswith(b"<feed"):
        try:
            root = ET.fromstring(content)
        except ET.ParseError as e:
            raise ExtractionError(f"feed is not valid XML: {e}") from e
        atom = "{http://www.w3.org/2005/Atom}"
        if root.tag == "rss":
            for it in root.findall("channel/item"):
                link = _t(it, "link")
                key = _t(it, "guid") or link or _t(it, "title")
                items[key] = {"id": key, "title": _t(it, "title"), "link": link, "date": _t(it, "pubDate"),
                              "text": _strip_html(_t(it, "description"))}
        elif root.tag == f"{atom}feed":
            for it in root.findall(f"{atom}entry"):
                link_el = it.find(f"{atom}link")
                link = link_el.get("href", "") if link_el is not None else ""
                key = _t(it, f"{atom}id") or link
                body = _t(it, f"{atom}summary") or _t(it, f"{atom}content")
                items[key] = {"id": key, "title": _t(it, f"{atom}title"), "link": link,
                              "date": _t(it, f"{atom}updated"), "text": _strip_html(body)}
        else:
            raise ExtractionError(f"unknown feed type <{root.tag}>")
    else:
        for art in _soup(content).find_all("article"):
            a = art.find("a", href=True)
            title_el = art.find(HEADINGS) or a
            if not title_el:
                continue
            link = a["href"] if a else ""
            key = link or _text(title_el)
            when = art.find("time")
            items[key] = {"id": key, "title": _text(title_el), "link": link,
                          "date": (when.get("datetime") or _text(when)) if when else "", "text": _text(art)}
    if len(items) < min_items:
        raise ExtractionError(f"found {len(items)} publications; expected at least {min_items}")
    return {"items": items}


def read(source, content: bytes) -> dict:
    if source.parser == "country_list":
        return country_list(content, source.section, source.min_items)
    if source.parser == "un_xml":
        return un_xml(content, source.feeds.get("list", "UN-CONSOLIDATED"), source.min_items)
    if source.parser == "publications":
        return publications(content, source.min_items)
    raise ExtractionError(f"no reader for parser '{source.parser}'")
