#!/usr/bin/env python3
"""Refresh selected publications and coauthorship data from OpenAlex.

Uses only the Python standard library so the same script can run locally or in
GitHub Actions. The website continues to serve the last committed JSON file if
an update is unavailable.
"""

from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import datetime, timezone
import json
from pathlib import Path
import time
import urllib.parse
import urllib.request

AUTHOR_ID = "A5080284284"
AUTHOR_URL = f"https://openalex.org/{AUTHOR_ID}"
API_URL = "https://api.openalex.org/works"
CONTACT_EMAIL = "koulouridis@upatras.gr"
# Curated exclusions keep the visualization focused on research entities and
# external collaboration networks rather than former doctoral researchers.
EXCLUDED_COLLABORATORS = {"Panagiotis Petroutsos"}
# The radial is curated by research entity rather than by an automatically
# changing top-N list. Monthly updates refresh these nine people's counts and
# examples without adding unassigned collaborators to an institutional branch.
ENTITY_COLLABORATORS = {
    "John L. Volakis": "rfcom",
    "Satheesh Bojja Venkatakrishnan": "rfcom",
    "Sotirios K. Goudos": "auth",
    "Achilles D. Boursianis": "auth",
    "Sofia Bakogianni": "qmul",
    "Lionel Pichon": "geeps",
    "Antoine M. Diet": "geeps",
    "Derek J. Hansford": "ohio-state",
    "Shuoliang Ding": "beihang",
}
SELECT = (
    "id,doi,title,display_name,publication_year,publication_date,"
    "cited_by_count,type,primary_location,authorships"
)


def fetch_works() -> list[dict]:
    """Retrieve every OpenAlex work associated with the verified author ID."""
    works: list[dict] = []
    cursor = "*"
    while cursor:
        params = {
            "filter": f"author.id:{AUTHOR_ID}",
            "per-page": "200",
            "cursor": cursor,
            "select": SELECT,
            "mailto": CONTACT_EMAIL,
        }
        request = urllib.request.Request(
            f"{API_URL}?{urllib.parse.urlencode(params)}",
            headers={"User-Agent": f"AcademicProfile/1.0 (mailto:{CONTACT_EMAIL})"},
        )
        last_error = None
        for attempt in range(3):
            try:
                with urllib.request.urlopen(request, timeout=60) as response:
                    payload = json.load(response)
                break
            except Exception as error:  # network errors are reported after retries
                last_error = error
                if attempt < 2:
                    time.sleep(2 ** attempt)
        else:
            raise RuntimeError(f"OpenAlex request failed: {last_error}")

        batch = payload.get("results", [])
        works.extend(batch)
        cursor = payload.get("meta", {}).get("next_cursor")
        if not batch or cursor == params["cursor"]:
            break
    return works


def publication(work: dict) -> dict:
    location = work.get("primary_location") or {}
    source = location.get("source") or {}
    doi = work.get("doi")
    return {
        "id": work.get("id"),
        "title": work.get("title") or work.get("display_name") or "Untitled",
        "date": work.get("publication_date"),
        "year": work.get("publication_year"),
        "citedBy": work.get("cited_by_count") or 0,
        "type": work.get("type"),
        "venue": source.get("display_name"),
        "doi": doi,
        "url": doi or work.get("id"),
        "authors": [
            (authorship.get("author") or {}).get("display_name")
            for authorship in work.get("authorships", [])
            if (authorship.get("author") or {}).get("display_name")
        ],
    }


def build_dataset(works: list[dict]) -> dict:
    valid_works = [work for work in works if work.get("title") or work.get("display_name")]
    recent = sorted(
        valid_works,
        key=lambda work: (work.get("publication_date") or "", work.get("id") or ""),
        reverse=True,
    )[:6]
    cited = sorted(
        valid_works,
        key=lambda work: (work.get("cited_by_count") or 0, work.get("publication_year") or 0),
        reverse=True,
    )[:6]

    collaborators: dict[str, dict] = {}
    for work in valid_works:
        for authorship in work.get("authorships", []):
            author = authorship.get("author") or {}
            author_id = author.get("id")
            name = author.get("display_name")
            if not name or author_id == AUTHOR_URL or name in EXCLUDED_COLLABORATORS or name == "Stavros Koulouridis":
                continue
            # OpenAlex occasionally splits one person's works across duplicate
            # author IDs. Grouping by verified display name keeps the curated
            # person's shared-work total intact across monthly refreshes.
            key = name if name in ENTITY_COLLABORATORS else (author_id or name)
            record = collaborators.setdefault(
                key,
                {"id": author_id, "name": name, "sharedCount": 0, "sharedWorks": []},
            )
            record["sharedCount"] += 1
            record["sharedWorks"].append(publication(work))

    collaborator_list = sorted(
        (
            record
            for record in collaborators.values()
            if record["name"] in ENTITY_COLLABORATORS
        ),
        key=lambda record: (ENTITY_COLLABORATORS[record["name"]], -record["sharedCount"], record["name"]),
    )
    for record in collaborator_list:
        record["entity"] = ENTITY_COLLABORATORS[record["name"]]
        record["sharedWorks"] = sorted(
            record["sharedWorks"],
            key=lambda work: (work.get("date") or "", work.get("citedBy") or 0),
            reverse=True,
        )[:3]

    return {
        "source": "OpenAlex",
        "sourceUrl": AUTHOR_URL,
        "authorId": AUTHOR_ID,
        "retrievedAt": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "indexedWorks": len(valid_works),
        "recent": [publication(work) for work in recent],
        "mostCited": [publication(work) for work in cited],
        "collaborators": collaborator_list,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, help="Use a previously downloaded OpenAlex response")
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "data" / "publications.json",
    )
    args = parser.parse_args()

    if args.input:
        payload = json.loads(args.input.read_text(encoding="utf-8"))
        works = payload.get("results", payload) if isinstance(payload, dict) else payload
    else:
        works = fetch_works()
    if not works:
        raise RuntimeError("No OpenAlex works were returned; existing data was left unchanged")

    dataset = build_dataset(works)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    temporary = args.output.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(dataset, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(args.output)
    print(
        f"Updated {args.output}: {dataset['indexedWorks']} indexed works, "
        f"{len(dataset['recent'])} recent, {len(dataset['mostCited'])} most cited, "
        f"{len(dataset['collaborators'])} collaborators."
    )


if __name__ == "__main__":
    main()
