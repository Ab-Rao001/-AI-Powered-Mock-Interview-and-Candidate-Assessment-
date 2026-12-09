"""Download the public datasets used for training (into ml/data/, which is git-ignored).

  python ml/fetch_data.py            # everything that is missing
  python ml/fetch_data.py syllabus   # only the study-material corpus

* SciEntsBank (CC-BY-4.0): human-graded short answers, via the Hugging Face dataset viewer API.
* ResumeAtlas (MIT): CVs with job categories.
* Syllabus material (CC BY-SA 4.0, Wikipedia): plain-text extracts of standard CS and Pakistan
  Affairs / public-administration syllabus topics. Used only to build training prompts for
  syllabus-based question generation; each record keeps its source URL for attribution.
"""
import json
import sys
import time
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.services.research import user_agent  # noqa: E402  (includes HTTP_CONTACT, required by Wikipedia)

DATA = Path(__file__).resolve().parent / "data"

# Subject -> Wikipedia article titles. Typical topics of BS Computer Science papers and of
# FPSC/PPSC/CSS Pakistan Affairs, public administration, economics and general knowledge papers.
SYLLABUS = {
    "Database Systems": ["Database normalization", "SQL", "Join (SQL)", "ACID", "Database index", "Database transaction",
                         "Relational model", "Entity–relationship model", "Stored procedure", "NoSQL"],
    "Operating Systems": ["Process (computing)", "Scheduling (computing)", "Deadlock (computer science)", "Virtual memory",
                          "Memory paging", "Thread (computing)", "Semaphore (programming)", "File system", "Context switch"],
    "Computer Networks": ["OSI model", "Transmission Control Protocol", "User Datagram Protocol", "Internet Protocol",
                          "Domain Name System", "HTTP", "Routing", "Subnet", "Network address translation", "Transport Layer Security"],
    "Data Structures and Algorithms": ["Stack (abstract data type)", "Queue (abstract data type)", "Linked list", "Binary search tree",
                                       "Hash table", "Sorting algorithm", "Big O notation", "Breadth-first search",
                                       "Dynamic programming", "Heap (data structure)"],
    "Object-Oriented Programming": ["Object-oriented programming", "Inheritance (object-oriented programming)",
                                    "Polymorphism (computer science)", "Encapsulation (computer programming)",
                                    "Abstraction (computer science)", "Software design pattern", "SOLID"],
    "Software Engineering": ["Agile software development", "Scrum (software development)", "Unit testing", "Version control",
                             "Continuous integration", "Code review", "Requirements engineering", "Software testing"],
    "Web Development": ["HTML", "CSS", "JavaScript", "REST", "Document Object Model", "Web accessibility",
                        "Cross-site scripting", "SQL injection", "React (software)"],
    "Pakistan Affairs": ["Pakistan Movement", "Lahore Resolution", "Two-nation theory", "Objectives Resolution",
                         "Constitution of Pakistan", "Eighteenth Amendment to the Constitution of Pakistan", "Indus Waters Treaty",
                         "China–Pakistan Economic Corridor", "Simla Agreement", "National Finance Commission Award",
                         "Council of Common Interests"],
    "Government and Public Administration": ["Parliament of Pakistan", "Senate of Pakistan", "National Assembly of Pakistan",
                                             "Supreme Court of Pakistan", "Election Commission of Pakistan",
                                             "Federal Public Service Commission", "Civil Services of Pakistan",
                                             "Local government in Pakistan", "Public administration", "Separation of powers"],
    "Economics": ["Inflation", "Gross domestic product", "Fiscal policy", "Monetary policy", "Balance of payments",
                  "State Bank of Pakistan", "Foreign exchange reserves", "Taxation in Pakistan"],
    "General Knowledge": ["United Nations", "World Trade Organization", "International Monetary Fund", "Climate change",
                          "Renewable energy", "Organisation of Islamic Cooperation", "Shanghai Cooperation Organisation"],
}


class DownloadError(Exception):
    pass


def _get(client: httpx.Client, url: str, **params) -> httpx.Response:
    """GET with retries: the Hugging Face viewer API and Wikipedia both have brief outages."""
    for attempt in range(10):
        try:
            response = client.get(url, params=params, timeout=60)
            if response.status_code < 500 and response.status_code != 429:
                response.raise_for_status()
                return response
        except httpx.HTTPStatusError:
            raise
        except httpx.HTTPError:
            pass
        time.sleep(min(60, 3 * 2 ** attempt))
    raise DownloadError(f"{url} {params.get('split') or params.get('titles') or ''}".strip())


def scientsbank(client: httpx.Client) -> None:
    out = DATA / "scientsbank"
    out.mkdir(parents=True, exist_ok=True)
    for split in ("train", "test_ua", "test_uq", "test_ud"):
        path = out / f"{split.replace('_', '-')}.jsonl"
        if path.exists():
            continue
        rows, offset = [], 0
        while True:
            data = _get(client, "https://datasets-server.huggingface.co/rows", dataset="nkazi/SciEntsBank",
                        config="default", split=split, offset=offset, length=100).json()
            batch = [r["row"] for r in data["rows"]]
            rows += batch
            offset += len(batch)
            if not batch or offset >= data["num_rows_total"]:
                break
        with open(path, "w", encoding="utf-8") as handle:
            for r in rows:
                handle.write(json.dumps({k: r[k] for k in ("question", "reference_answer", "student_answer", "label")}) + "\n")
        print(f"SciEntsBank {split}: {len(rows)} rows", flush=True)


def resume_atlas(client: httpx.Client) -> None:
    path = DATA / "resume_atlas" / "train.csv"
    if path.exists():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    response = client.get("https://huggingface.co/datasets/ahmedheakl/resume-atlas/resolve/main/train.csv",
                          follow_redirects=True, timeout=300)
    response.raise_for_status()
    path.write_bytes(response.content)
    print(f"ResumeAtlas: {len(response.content) / 1e6:.1f} MB", flush=True)


def syllabus(client: httpx.Client) -> None:
    path = DATA / "syllabus" / "material.jsonl"
    if path.exists():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = []
    for subject, titles in SYLLABUS.items():
        for title in titles:
            data = _get(client, "https://en.wikipedia.org/w/api.php", action="query", prop="extracts|info", inprop="url",
                        explaintext=1, exsectionformat="plain", exchars=3000, redirects=1, titles=title, format="json").json()
            page = next(iter(data.get("query", {}).get("pages", {}).values()), {})
            text = (page.get("extract") or "").strip()
            if len(text) < 300:
                print(f"  skipped (no text): {title}", flush=True)
                continue
            rows.append({"subject": subject, "topic": page.get("title", title), "url": page.get("fullurl", ""), "text": text})
            time.sleep(0.2)  # be polite to the API
        print(f"Syllabus {subject}: {sum(r['subject'] == subject for r in rows)} topics", flush=True)
    with open(path, "w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")


def main() -> None:
    wanted = set(sys.argv[1:]) or {"scientsbank", "resume_atlas", "syllabus"}
    failed = []
    with httpx.Client(headers={"User-Agent": user_agent()}) as client:
        for name, fetch in (("scientsbank", scientsbank), ("resume_atlas", resume_atlas), ("syllabus", syllabus)):
            if name in wanted:
                try:
                    fetch(client)
                except (DownloadError, httpx.HTTPError) as exc:
                    failed.append(name)
                    print(f"{name}: download failed ({exc}). Run this script again to retry; finished files are kept.", flush=True)
    if failed:
        sys.exit(f"Incomplete: {', '.join(failed)}")
    print("Data ready in", DATA)


if __name__ == "__main__":
    main()
