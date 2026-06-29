#!/usr/bin/env python3
"""Summarize continuation-page OMR reads from a results JSON."""
import json
import sys

rows = json.load(open(sys.argv[1] if len(sys.argv) > 1 else "results.json"))
cont = [r for r in rows if r.get("page_type") == "continuation"]
print(f"continuation pages: {len(cont)}")
print(f"{'pg':>3} {'item':>5} {'iconf':>5} {'sheet':>5} {'sconf':>5}  review")
for r in cont:
    print(f"{r['page']:>3} {str(r['item']):>5} {r['item_conf']:>5} "
          f"{str(r['sheet']):>5} {r['sheet_conf']:>5}  {';'.join(r['review'])}")

# fill detail for spot checks
print("\n-- fills (item / sheet) for first few marked pages --")
for r in cont:
    if r.get("item") or r.get("sheet"):
        print(f"p{r['page']}: item_fills={r.get('item_fills')}")
        print(f"      sheet_fills={r.get('sheet_fills')}")
