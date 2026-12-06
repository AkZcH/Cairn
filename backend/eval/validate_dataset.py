"""Validate dataset_vault.json labels against the ingested index.
Prints only counts and question INDEXES, never question text or headings."""
import argparse
import asyncio
import json
import re
from collections import Counter
from pathlib import Path

from app.db import get_pool


def norm_path(p):
    return (p or "").removeprefix("\\\\?\\").replace("\\", "/").casefold()


def norm_heading(h):
    return h.lstrip("#").strip()


def stratum_of(n):
    return "large" if n >= 60 else "medium" if n >= 7 else "small"


STOP = {"the", "and", "for", "with", "that", "this", "what", "when", "which",
        "how", "does", "are", "from", "into", "your", "about", "why", "should"}


def words(s):
    return {w for w in re.findall(r"[a-z0-9]+", s.lower()) if len(w) > 3 and w not in STOP}

def squash(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())

def locate(item, docs, norm_path_fn, squash_fn):
    """For a flagged question: where does the evidence text actually live?
    Returns one of: 'same_note_other_heading', 'other_note', 'nowhere'."""
    ev = squash_fn(item.get("evidence", ""))[:40]
    if not ev:
        return "no_evidence"
    want = {norm_path_fn(l["path"]) for l in item["relevant"]}
    in_note = False
    elsewhere = False
    for key, chunks in docs.items():
        found = any(ev in squash_fn(c) for c in chunks)
        if not found:
            continue
        if any(key == w or key.endswith("/" + w) for w in want):
            in_note = True
        else:
            elsewhere = True
    if in_note:
        return "same_note_other_heading"
    if elsewhere:
        return "other_note"
    return "nowhere"


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--email", required=True)
    ap.add_argument("--dataset", default="dataset_vault.json")
    args = ap.parse_args()

    pool = await get_pool()
    rows = await pool.fetch(
        """SELECT d.id, d.source_path, c.content FROM chunks c
           JOIN documents d ON d.id = c.document_id
           WHERE d.user_id = (SELECT id FROM users WHERE email = $1)""",
        args.email,
    )
    docs = {}
    for r in rows:
        key = norm_path(r["source_path"])
        docs.setdefault(key, []).append(r["content"])

    data = json.loads((Path(__file__).parent / args.dataset).read_text(encoding="utf-8"))
    problems = {}
    seen_targets = Counter()
    type_counts, stratum_counts = Counter(), Counter()

    def flag(i, code):
        problems.setdefault(i, []).append(code)

    for i, item in enumerate(data):
        type_counts[item.get("query_type")] += 1
        stratum_counts[item.get("stratum")] += 1
        sizes = []
        heading_words = set()
        for lab in item["relevant"]:
            want = norm_path(lab["path"])
            hits = [k for k in docs if k == want or k.endswith("/" + want)]
            if len(hits) != 1:
                flag(i, "path_not_found" if not hits else "path_ambiguous")
                continue
            chunks = docs[hits[0]]
            sizes.append(len(chunks))
            h = norm_heading(lab["heading"])
            heading_words |= words(h)
            match = [c for c in chunks if norm_heading(c.split("\n", 1)[0]) == h]
            if not match:
                flag(i, "heading_not_found")
            else:
                ev = squash(item.get("evidence", ""))[:40]
                if ev and not any(ev in squash(c) for c in match):
                    flag(i, "evidence_not_in_section")
            seen_targets[(hits[0], h)] += 1
        if sizes and item.get("stratum") != stratum_of(max(sizes)):
            flag(i, "stratum_mismatch")
            print(f"stratum {i}: labeled {item.get('stratum')}, true {stratum_of(max(sizes))}, chunks {max(sizes)}")
        q = item["question"]
        if item.get("query_type") == "keyword":
            n = len(q.split())
            if not 2 <= n <= 5 or q.strip().endswith("?"):
                flag(i, "keyword_shape")
            if heading_words and heading_words <= words(q):
                flag(i, "copies_heading")
        elif item.get("query_type") == "paraphrase":
            if len(heading_words & words(q)) > 2:
                flag(i, "heading_overlap")

    for (path, h), n in seen_targets.items():
        if n > 1:
            for i, item in enumerate(data):
                if any(norm_path(l["path"]) in path and norm_heading(l["heading"]) == h for l in item["relevant"]):
                    flag(i, "duplicate_target")

    print(f"questions: {len(data)}")
    print("stratum:", dict(stratum_counts))
    print("query_type:", dict(type_counts))
    codes = Counter(c for v in problems.values() for c in set(v))
    print("problem counts:", dict(codes) or "none")
    print("questions with problems (index: codes):")
    for i in sorted(problems):
        extra = ""
        if "evidence_not_in_section" in problems[i]:
            extra = " -> " + locate(data[i], docs, norm_path, squash)
        print(f"  {i}: {sorted(set(problems[i]))}{extra}")


asyncio.run(main())