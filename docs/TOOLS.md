# Tools

Four small command-line helpers support calibration and QA. They import
`layout.py` / `extract.py`, so they always reflect the live geometry and
algorithms. None are needed to *run* the pipeline — `extract.py` is
self-contained — but they make onboarding a model and debugging reads tractable.

All four run in-process (`--workers 1` semantics) and take a PDF path; the real
PDFs they were built against are **not** included (proof of concept).

---

## `calibrate_grid.py` — discover a model's OMR grid

Auto-detects the printed bubble grid on **blank** continuation pages so you can
fill in a new `models.json` profile.

```bash
python calibrate_grid.py <pdf> [page ...]      # default pages: 11 12 13
```

What it does: warps each page at 1.5× (`TITLE_DPI`), finds empty bubbles as
ring-shaped connected components, clusters them into rows by `fy`, and prints
each row's mean `fy` plus the sorted `fx` column list (canonical-frame
fractions). It also writes an annotated crop to `/tmp/grid_<name>_p<n>.png` so
you can confirm the column order by eye.

Output feeds straight into the `item_fy/item_fx` and `sheet_fy/sheet_fx` fields
of a model profile. See [MODELS.md](MODELS.md).

---

## `verify_page.py` — see the grid land on the bubbles

Visual proof that a calibrated grid is correct and that the read label matches
the actually-marked bubble.

```bash
python verify_page.py <pdf> <page> [page ...]
```

It warps each page, draws every ITEM+SHEET bubble centre with its measured fill
value, colours each circle **red if filled** (`≥ OMR_FILL_MIN`) or **green if
empty**, and saves a header crop to `/tmp/verify_<name>_p<n>.png`. The model is
selected by the `MODEL_ID` constant at the top of the file — set it to the model
you are verifying.

Use it after `calibrate_grid.py` to confirm the columns are labelled in the
right order, and whenever an OMR read looks wrong.

---

## `inspect_cont.py` — summarize continuation reads

Tabulates continuation-page OMR results from a finished run.

```bash
python inspect_cont.py [results.json]           # default: results.json
```

Prints, per continuation page, the read `item`/`sheet` with their confidences
and any review reasons, then dumps the raw `item_fills` / `sheet_fills` maps for
the pages that were marked — handy for spot-checking margins.

---

## `inspect_classes.py` — class distribution & review tally

Bird's-eye view of a finished run.

```bash
python inspect_classes.py [results.json]        # default: results.json
```

Prints:

- the `page_class × page_type` cross-tab (did classification land where
  expected),
- for every `version`/`statement` page, whether a top QR was present (sanity
  check on the "version pages carry no top id" rule),
- a **review-reason tally** (`reason → count`) — the fastest way to see what is
  driving `needs_review` across a batch.

---

## Typical onboarding session

```bash
# 1. discover the grid from blank pages
python calibrate_grid.py exam.pdf 11 12 13
#    → copy fy/fx values into a new models.json profile keyed by the model id

# 2. confirm columns + labels on a marked page (set MODEL_ID first)
python verify_page.py exam.pdf 9 10

# 3. full run
python extract.py exam.pdf --out results

# 4. review what needs attention
python inspect_classes.py results.json
python inspect_cont.py   results.json
```
