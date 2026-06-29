#!/usr/bin/env python3
"""Inspect page_class distribution and review reasons across a results JSON."""
import json
import sys
from collections import Counter

rows = json.load(open(sys.argv[1] if len(sys.argv) > 1 else "results.json"))

print("== page_class x page_type ==")
for k, v in sorted(Counter((r.get("page_class"), r.get("page_type")) for r in rows).items()):
    print(f"  {str(k):>40}  {v}")

print("\n== version/statement pages: top QR present? ==")
for r in rows:
    if r.get("page_class") in ("version", "statement"):
        print(f"  {r['file'][:18]:>18} p{r['page']:>2}  class={r['page_class']:>9} "
              f"top_id={str(r['top_id'])[:14]:>14} bottom={str(r['bottom_code'])[:22]:>22} "
              f"review={';'.join(r['review'])}")

print("\n== review-reason tally ==")
reasons = Counter()
for r in rows:
    for x in r["review"]:
        reasons[x.split(":")[0]] += 1
for k, v in reasons.most_common():
    print(f"  {k:>22}  {v}")
