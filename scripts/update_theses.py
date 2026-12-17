#!/usr/bin/env python3
"""Refresh diploma and doctoral thesis records from Nemertes and EADD."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
from difflib import SequenceMatcher
import html
import json
from pathlib import Path
import re
import time
import unicodedata
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

NEMERTES_API = "https://nemertes.library.upatras.gr/server/api/discover/search/objects"
EADD_SEARCH = "https://phdtheses.ekt.gr/eadd/simple-search"
EADD_ITEM = "https://phdtheses.ekt.gr/eadd/handle/10442/"
EADD_OAI = "https://www.didaktorika.gr/eadd-oai/request"
QUERIES = ("Κουλουρίδης", "Κουλουρίδη", "Koulouridis")
DEGREES = {"graduateThesis", "masterThesis", "doctoralThesis"}
SUPERVISOR_FIELDS = ("dc.contributor.advisor", "datacite.contributor.Supervisor")
COMMITTEE_FIELDS = ("dc.contributor.committee", "datacite.contributor.RelatedPerson")
PDF_VERIFIED_SUPERVISION = {
    "10889/14668",
    "10889/14681",
    "10889/16051",
}
CONFIRMED_SUPERVISION = {
    "10889/9066",
    "10889/12611",
}
MICROWIRELESS_ARCHIVE = "http://www.microcom.ece.upatras.gr/en/education/undergrad-projects.html"
EXTERNAL_UNDERGRADUATE_THESES = [
    {
        "id": "nemertes/25437",
        "title": "Diagnostic technique for pneumothorax detection using an antenna array",
        "authors": ["Aikaterini Mylona"],
        "date": "2023-07-07",
        "year": 2023,
        "degree": "graduateThesis",
        "role": "supervisor",
        "jointSupervision": False,
        "url": "https://hdl.handle.net/10889/25437",
        "source": "Nemertes",
    },
    {
        "id": "microwireless/pocero-fraile-2010",
        "title": "Investigation of Human Exposure to Radiation from Cellular Base-Station Antennas in a Realistic Urban Environment",
        "authors": ["Lidia Pocero-Fraile"],
        "date": "2010",
        "year": 2010,
        "degree": "graduateThesis",
        "role": "supervisor",
        "jointSupervision": False,
        "url": MICROWIRELESS_ARCHIVE,
        "source": "MicroWireless archive",
    },
    {
        "id": "microwireless/salias-2015",
        "title": "Design and Realization of a Low Cost High Frequency Network Analyser",
        "authors": ["Panagiotis Salias"],
        "date": "2015",
        "year": 2015,
        "degree": "graduateThesis",
        "role": "supervisor",
        "jointSupervision": False,
        "url": MICROWIRELESS_ARCHIVE,
        "source": "MicroWireless archive",
    },
]


def normalize(value: str) -> str:
    value = unicodedata.normalize("NFKC", value).lower()
    value = "".join(
        character
        for character in unicodedata.normalize("NFD", value)
        if unicodedata.category(character) != "Mn"
    )
    return "".join(character for character in value if character.isalnum())


def is_target(value: str) -> bool:
    normalized = normalize(value)
    has_surname = "κουλουριδης" in normalized or "koulouridis" in normalized
    has_name = "σταυρος" in normalized or "stavros" in normalized
    return has_surname and has_name


def fetch(url: str) -> bytes:
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "AcademicProfile/1.0 (mailto:koulouridis@upatras.gr)"},
    )
    last_error = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                return response.read()
        except Exception as error:
            last_error = error
            if attempt < 2:
                time.sleep(2**attempt)
    raise RuntimeError(f"Request failed: {url}: {last_error}")


def fetch_json(url: str) -> dict:
    return json.loads(fetch(url))


def values(metadata: dict, field: str) -> list[str]:
    return [entry["value"] for entry in metadata.get(field, []) if entry.get("value")]


def clean_date(value: str) -> str:
    if re.match(r"^\d{4}-\d{2}-\d{2}T", value):
        return value[:10]
    return value


def has_latin(value: str) -> bool:
    latin = len(re.findall(r"[A-Za-z]", value))
    greek = len(re.findall(r"[Α-ω]", value))
    return latin > greek


def preferred_value(primary: list[str], alternative: list[str] | None = None) -> str:
    choices = primary + (alternative or [])
    for choice in choices:
        if has_latin(choice):
            return choice
    return choices[0] if choices else ""


def display_name(value: str) -> str:
    parts = [part.strip() for part in value.split(",", 1)]
    return " ".join(reversed(parts)) if len(parts) == 2 else value.strip()


def thesis_year(date: str) -> int:
    match = re.match(r"^(\d{4})", date)
    return int(match.group(1)) if match else 0


def nemertes_items() -> list[dict]:
    items: dict[str, dict] = {}
    for query in QUERIES:
        page = 0
        while True:
            parameters = urllib.parse.urlencode({"query": query, "size": 100, "page": page})
            result = fetch_json(f"{NEMERTES_API}?{parameters}")["_embedded"]["searchResult"]
            for entry in result.get("_embedded", {}).get("objects", []):
                item = entry["_embedded"]["indexableObject"]
                items[item["id"]] = item
            page += 1
            if page >= result["page"]["totalPages"]:
                break
    return list(items.values())


def nemertes_record(item: dict) -> dict | None:
    metadata = item.get("metadata", {})
    degree = (values(metadata, "dc.degree") or [""])[0]
    if degree not in DEGREES:
        return None

    supervisors = [
        value
        for field in SUPERVISOR_FIELDS
        for value in values(metadata, field)
    ]
    committees = [
        value
        for field in COMMITTEE_FIELDS
        for value in values(metadata, field)
    ]
    supervisor = any(is_target(value) for value in supervisors)
    committee = degree == "doctoralThesis" and any(is_target(value) for value in committees)
    pdf_verified = item.get("handle") in PDF_VERIFIED_SUPERVISION
    confirmed_supervision = item.get("handle") in CONFIRMED_SUPERVISION
    if not supervisor and not committee and not pdf_verified and not confirmed_supervision:
        return None

    role = "supervisor" if supervisor or pdf_verified or confirmed_supervision else "committee"
    primary_authors = values(metadata, "dc.contributor.author")
    translated_authors = values(metadata, "dc.contributor.other")
    author_choices = translated_authors if translated_authors else primary_authors
    authors = [display_name(value) for value in author_choices]
    date = clean_date(
        (
            values(metadata, "dc.date.issued")
            or values(metadata, "dc.date.copyright")
            or values(metadata, "dc.date.accessioned")
            or [""]
        )[0]
    )
    titles = values(metadata, "dc.title") + values(metadata, "dc.title.alternative")
    record = {
        "id": item.get("handle"),
        "title": preferred_value(values(metadata, "dc.title"), values(metadata, "dc.title.alternative")),
        "authors": authors,
        "date": date,
        "year": thesis_year(date),
        "degree": degree,
        "role": role,
        "jointSupervision": role == "supervisor" and len(supervisors) > 1,
        "url": f"https://hdl.handle.net/{item.get('handle')}",
        "source": "Nemertes",
        "_titles": {normalize(title) for title in titles if title},
    }
    if pdf_verified and not supervisor:
        record["note"] = "Supervisor confirmed in the thesis PDF; the repository metadata has no supervisor field."
    return record


def nemertes_theses() -> list[dict]:
    records = [nemertes_record(item) for item in nemertes_items()]
    return [record for record in records if record]


def clean_html(value: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", value)).split())


def eadd_ids() -> set[str]:
    identifiers: set[str] = set()
    for query in QUERIES:
        start = 0
        while True:
            parameters = urllib.parse.urlencode({"query": query, "rpp": 100, "start": start})
            page = fetch(f"{EADD_SEARCH}?{parameters}").decode("utf-8")
            found = set(re.findall(r"href=[\"']/eadd/handle/10442/(\d+)[\"']", page))
            previous = len(identifiers)
            identifiers.update(found)
            if len(found) < 100 or len(identifiers) == previous:
                break
            start += 100
    return identifiers


def eadd_record(identifier: str) -> dict | None:
    page = fetch(f"{EADD_ITEM}{identifier}").decode("utf-8")
    match = re.search(
        r'<div id="contentb">\s*Εξεταστική επιτροπή\s*</div>.*?'
        r'<td class="metadataFieldValue">(.*?)</td>',
        page,
        re.DOTALL,
    )
    committee = []
    if match:
        committee = [clean_html(value) for value in re.split(r"<br\s*/?>", match.group(1))]
    positions = [index for index, value in enumerate(committee) if is_target(value)]
    if not positions:
        return None

    parameters = urllib.parse.urlencode(
        {"verb": "GetRecord", "identifier": f"oai:10442/{identifier}", "metadataPrefix": "oai_dc"}
    )
    root = ET.fromstring(fetch(f"{EADD_OAI}?{parameters}"))
    fields: dict[str, list[str]] = {}
    for element in root.iter():
        name = element.tag.split("}")[-1]
        if name in {"title", "creator", "date", "identifier"} and element.text:
            fields.setdefault(name, []).append(element.text.strip())

    titles = fields.get("title", [])
    date = clean_date((fields.get("date") or [""])[0])
    doi = next((value for value in fields.get("identifier", []) if value.startswith("10.12681/eadd/")), "")
    return {
        "id": f"eadd/{identifier}",
        "title": preferred_value(titles),
        "authors": [display_name(preferred_value(fields.get("creator", [])))],
        "date": date,
        "year": thesis_year(date),
        "degree": "doctoralThesis",
        "role": "supervisor" if positions[0] == 0 else "committee",
        "jointSupervision": False,
        "url": f"https://doi.org/{doi}" if doi else f"{EADD_ITEM}{identifier}",
        "source": "EADD",
        "_titles": {normalize(title) for title in titles if title},
    }


def eadd_theses() -> list[dict]:
    records = [eadd_record(identifier) for identifier in sorted(eadd_ids())]
    return [record for record in records if record]


def title_similarity(first: dict, second: dict) -> float:
    return max(
        (
            SequenceMatcher(None, first_title, second_title).ratio()
            for first_title in first["_titles"]
            for second_title in second["_titles"]
        ),
        default=0,
    )


def merge_doctorates(nemertes: list[dict], eadd: list[dict]) -> list[dict]:
    merged = [record for record in nemertes if record["degree"] == "doctoralThesis"]
    for registry_record in eadd:
        best = None
        best_score = 0.0
        for repository_record in merged:
            if abs(repository_record["year"] - registry_record["year"]) > 1:
                continue
            score = title_similarity(repository_record, registry_record)
            if score > best_score:
                best = repository_record
                best_score = score
        if best is None or best_score < 0.88:
            merged.append(registry_record)
            continue

        if best["role"] != "supervisor" and registry_record["role"] == "supervisor":
            best["role"] = "supervisor"
        best["jointSupervision"] = best["jointSupervision"] or registry_record["jointSupervision"]
        best["_titles"].update(registry_record["_titles"])
        best["repositoryUrl"] = best["url"]
        best["url"] = registry_record["url"]
        best["source"] = "EADD and Nemertes"
        best["title"] = registry_record["title"]
        best["authors"] = registry_record["authors"]
        best["date"] = registry_record["date"]
        best["year"] = registry_record["year"]
    return merged


def public_record(record: dict) -> dict:
    return {key: value for key, value in record.items() if not key.startswith("_")}


def build_dataset() -> dict:
    nemertes = nemertes_theses()
    doctorates = merge_doctorates(nemertes, eadd_theses())
    groups = {
        "undergraduateTheses": [record for record in nemertes if record["degree"] == "graduateThesis"] + EXTERNAL_UNDERGRADUATE_THESES,
        "postgraduateTheses": [record for record in nemertes if record["degree"] == "masterThesis"],
        "doctoralDirection": [record for record in doctorates if record["role"] == "supervisor"],
        "doctoralCommittees": [record for record in doctorates if record["role"] == "committee"],
    }
    return {
        "source": "Nemertes and EADD",
        "sourceUrls": [
            "https://nemertes.library.upatras.gr/",
            "https://phdtheses.ekt.gr/eadd/",
        ],
        "retrievedAt": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        **{
            name: [public_record(record) for record in sorted(records, key=lambda record: (record["date"], record["id"]), reverse=True)]
            for name, records in groups.items()
        },
    }


def role_label(record: dict) -> str:
    if record["degree"] == "graduateThesis":
        return "Diploma thesis"
    if record["degree"] == "masterThesis":
        return "Postgraduate thesis"
    if record["role"] == "committee":
        return "Examination committee"
    return "Advisor"


def render_records(records: list[dict], list_name: str) -> str:
    lines = [f'<ol class="doctorate-list" data-thesis-list="{list_name}">']
    for record in records:
        year = record["year"] or "Undated"
        authors = html.escape(" · ".join(record["authors"]) or "Unknown author")
        title = html.escape(record["title"])
        url = html.escape(record["url"], quote=True)
        role = role_label(record)
        if list_name == "doctoralDirection":
            role = f"Greece · {role}"
        lines.extend(
            [
                "<li>",
                f'<span>{year} · {html.escape(role)}</span>',
                "<div>",
                f"<h4>{authors}</h4>",
                f'<p><em><a href="{url}" rel="noopener noreferrer" target="_blank">{title} <span aria-hidden="true">↗</span></a></em></p>',
                "</div>",
                "</li>",
            ]
        )
    lines.append("</ol>")
    return "\n".join(lines)


def replace_block(document: str, marker: str, content: str) -> str:
    pattern = re.compile(
        rf"<!-- BEGIN {re.escape(marker)} -->.*?<!-- END {re.escape(marker)} -->",
        re.DOTALL,
    )
    replacement = f"<!-- BEGIN {marker} -->\n{content}\n<!-- END {marker} -->"
    updated, count = pattern.subn(lambda _: replacement, document)
    if count != 1:
        raise RuntimeError(f"Expected one HTML marker {marker}, found {count}")
    return updated


def count_label(count: int, singular: str, plural: str) -> str:
    return f"{count} {singular if count == 1 else plural}"


def update_index(path: Path, dataset: dict) -> None:
    document = path.read_text(encoding="utf-8")
    for marker, key in (
        ("UNDERGRADUATE THESES", "undergraduateTheses"),
        ("POSTGRADUATE THESES", "postgraduateTheses"),
        ("DOCTORAL DIRECTION", "doctoralDirection"),
        ("DOCTORAL COMMITTEES", "doctoralCommittees"),
    ):
        document = replace_block(document, marker, render_records(dataset[key], key))
    for marker, key, singular, plural in (
        ("UNDERGRADUATE COUNT", "undergraduateTheses", "thesis", "theses"),
        ("POSTGRADUATE COUNT", "postgraduateTheses", "thesis", "theses"),
        ("COMMITTEE COUNT", "doctoralCommittees", "dissertation", "dissertations"),
    ):
        document = replace_block(document, marker, count_label(len(dataset[key]), singular, plural))
    path.write_text(document, encoding="utf-8")


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=root / "data" / "theses.json")
    parser.add_argument("--index", type=Path, default=root / "index.html")
    args = parser.parse_args()

    dataset = build_dataset()
    if not dataset["undergraduateTheses"] or not dataset["doctoralDirection"]:
        raise RuntimeError("Thesis sources returned incomplete data; existing files were left unchanged")

    args.output.parent.mkdir(parents=True, exist_ok=True)
    temporary = args.output.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(dataset, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(args.output)
    update_index(args.index, dataset)
    print(
        f"Updated {args.output} and {args.index}: "
        f"{len(dataset['undergraduateTheses'])} undergraduate, "
        f"{len(dataset['postgraduateTheses'])} postgraduate, "
        f"{len(dataset['doctoralDirection'])} doctoral direction, "
        f"{len(dataset['doctoralCommittees'])} examination committees."
    )


if __name__ == "__main__":
    main()
