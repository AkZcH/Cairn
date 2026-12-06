"""Append dataset_vault_new.json to dataset_vault.json, skipping duplicate targets.
Keeps a backup and refuses to run twice."""
import json
from collections import Counter
from pathlib import Path

d = Path(__file__).parent
base, new = d / "dataset_vault.json", d / "dataset_vault_new.json"
bak = d / "dataset_vault.premerge.json"
if bak.exists():
    raise SystemExit("premerge backup exists, already merged. Restore it first to rerun.")

data = json.loads(base.read_text(encoding="utf-8"))
extra = json.loads(new.read_text(encoding="utf-8"))
bak.write_text(base.read_text(encoding="utf-8"), encoding="utf-8")


def targets(q):
    return {(l["path"].casefold(), l["heading"].casefold()) for l in q["relevant"]}


seen = set()
for q in data:
    seen |= targets(q)

added = skipped = 0
for q in extra:
    if targets(q) <= seen:
        skipped += 1
        continue
    data.append(q)
    seen |= targets(q)
    added += 1

base.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
print("added", added, "skipped", skipped, "total", len(data))
print("stratum:", dict(Counter(q["stratum"] for q in data)))
print("query_type:", dict(Counter(q["query_type"] for q in data)))