# OMR Answer-Sheet Extraction (Proof of Concept)

A fast, robust Python pipeline that reads four fields from each page of a scanned
multi-page answer-sheet PDF:

| Field         | Source on the page                            | How it is read |
|---------------|-----------------------------------------------|----------------|
| `top_id`      | top-right QR code (plain booklet/student no.) | QR decode      |
| `bottom_code` | bottom-right QR code (structured page code)   | QR decode      |
| `item`        | the ITEM number                               | OMR bubble (continuation pages) / printed header OCR (first-answer pages) |
| `sheet`       | the SHEET number                              | OMR bubble (continuation pages) / always `1` (first-answer pages) |

Every field comes with a **confidence** and the page carries a **`needs_review`**
flag plus machine-readable **review reasons**. When the pipeline is unsure it
emits a best guess *and* flags it (and can dump a debug crop) — it never silently
guesses.

> ### ⚠️ Proof of concept — no data included
> This repository contains **source code only**. It ships with **no scanned
> PDFs, no screenshots, no decoded identifiers, and no extracted results**. All
> identifiers, model ids (`123`, `456`), codes, and labels in the code and docs
> are **illustrative placeholders**. The geometry was calibrated against sample
> booklets that are **not distributed here**. To run it, point it at your own
> answer-sheet PDFs. See [docs/LIMITATIONS.md](docs/LIMITATIONS.md).

---

## Why it is structured this way

- **The bottom-right QR code is authoritative.** It encodes the page class
  (answer / continuation / statement) and the layout model id. Page
  classification therefore never relies on fragile visual heuristics — it reads
  the printed code. See [docs/BOTTOM-CODE.md](docs/BOTTOM-CODE.md).
- **Top and bottom QR codes encode different things** and are decoded
  independently from their own regions of interest.
- **QR codes are decoded only from small ROI clips, never from the full-page
  raster** — doing the latter silently poisons subsequent decodes in the same
  process. This is the single most important correctness decision in the
  codebase. See [docs/QR-DECODING.md](docs/QR-DECODING.md).
- **Blank continuation pages are expected, not errors.** Every booklet is padded
  with unused spare continuation sheets; a blank one is recorded blank and is
  **never** flagged for review. See [docs/OMR.md](docs/OMR.md).
- **Adding a new exam layout is a data edit, not a code change** — drop a profile
  into `models.json`. See [docs/MODELS.md](docs/MODELS.md).

---

## Quickstart

```bash
# 1. system dependency (macOS) — Tesseract for the title OCR
brew install tesseract

# 2. python environment
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# 3. run it against your own scanned PDF(s)
python extract.py path/to/scan_a.pdf path/to/scan_b.pdf --out results
```

This writes `results.json` (full detail) and `results.csv` (one row per page).
Useful flags:

```
--workers N   parallelism (default: CPU count − 1)
--dpi D       main render DPI (default 200)
--limit N     only process the first N pages of each PDF (quick smoke test)
--debug       dump header / QR crops for every flagged page into ./debug/
```

> **Apple Silicon note:** `pyzbar` is deliberately **not** used — it deadlocks
> against Homebrew `libzbar` on Apple Silicon. Decoding uses `zxing-cpp` with a
> WeChat-QR deep-learning fallback. See [docs/QR-DECODING.md](docs/QR-DECODING.md).

---

## Repository layout

```
extract.py          # main pipeline + CLI (render → QR → fiducials → OMR/OCR → output)
layout.py           # all geometry constants + per-model registry + QR-code grammar
models.json          # per-model OMR layout profiles (data, no code)
requirements.txt     # python dependencies

calibrate_grid.py    # tool: auto-detect a new model's OMR grid from blank pages
verify_page.py       # tool: render a page with the grid + fills drawn (visual QA)
inspect_cont.py      # tool: summarize continuation-page OMR reads from a results file
inspect_classes.py   # tool: page-class distribution + review-reason tally

models/              # WeChat-QR detector/super-res model files (public OpenCV assets)
docs/                # full technical documentation (see below)
```

Tooling is documented in [docs/TOOLS.md](docs/TOOLS.md).

---

## Documentation

| Doc | What it covers |
|-----|----------------|
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)   | Modules, responsibilities, end-to-end data flow |
| [docs/PIPELINE.md](docs/PIPELINE.md)           | The per-page processing pipeline, step by step |
| [docs/QR-DECODING.md](docs/QR-DECODING.md)     | ROI-only decoding, the full-page "poison" bug, DPI escalation, fallbacks |
| [docs/BOTTOM-CODE.md](docs/BOTTOM-CODE.md)     | The structured bottom-QR grammar and why it is authoritative |
| [docs/GEOMETRY.md](docs/GEOMETRY.md)           | Page-fraction vs canonical-frame coordinates, fiducials, warping |
| [docs/OMR.md](docs/OMR.md)                     | Bubble sampling, fill/margin thresholds, blank-spare & half-marked logic |
| [docs/MODELS.md](docs/MODELS.md)               | `models.json` schema + how to onboard a new exam layout |
| [docs/OUTPUT.md](docs/OUTPUT.md)               | Full JSON/CSV field reference, confidence & review semantics |
| [docs/TOOLS.md](docs/TOOLS.md)                 | The four helper/QA tools |
| [docs/LIMITATIONS.md](docs/LIMITATIONS.md)     | PoC scope, the no-data policy, platform & calibration caveats |
