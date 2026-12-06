"""Drop questions by 0-based index from dataset_vault.json, keeping a backup.
Refuses to run twice, because indexes shift after a drop."""
import json
import sys
from collections import Counter
from pathlib import Path

d = Path(__file__).parent
if len(sys.argv) < 3:
    raise SystemExit("usage: drop_indexes.py FILE IDX [IDX...]")
src = d / sys.argv[1]
bak = src.with_suffix(".orig.json")
if bak.exists():
    raise SystemExit("backup exists, already ran. Restore it first to rerun.")
drop = {int(x) for x in sys.argv[2:]}
data = json.loads(src.read_text(encoding="utf-8"))
bak.write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
kept = [q for i, q in enumerate(data) if i not in drop]
src.write_text(json.dumps(kept, indent=2, ensure_ascii=False), encoding="utf-8")
print("kept", len(kept), "dropped", len(data) - len(kept))
print("stratum:", dict(Counter(q["stratum"] for q in kept)))
print("query_type:", dict(Counter(q["query_type"] for q in kept)))