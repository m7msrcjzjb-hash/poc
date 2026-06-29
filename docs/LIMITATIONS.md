# Limitations & scope

## This is a proof of concept

This repository demonstrates an approach and ships the **working source code**
for it. It is **not** a turnkey product and is **not** wired to any specific
exam programme.

### No data is included — by design

The repo contains **no** scanned PDFs, page screenshots, decoded identifiers, or
extracted result files. `.gitignore` excludes all of them (`*.pdf`,
`Screenshot*.png`, `results*.json/csv`, `debug/`, `scratch/`). Every identifier,
model id (`123`, `456`), code, year and label in the code and docs is an
**illustrative placeholder**.

Consequences you should expect:

- **It will not classify any particular real booklet out of the box.** The
  bottom-QR grammar (`<prefix><model>y<year>f..c..p..`) and the two bundled
  `models.json` profiles are generic placeholders. Running `extract.py` against
  scans that use a *different* code scheme will (correctly) route most pages to
  the visual fallback and flag them `bottom_qr_unparsed`. Adapt the grammar in
  `layout.py` and add real profiles to `models.json` for your own sheets.
- **The bundled geometry is illustrative.** The clips, frame size and bubble
  coordinates were tuned against sample booklets that are not distributed. Your
  sheets will need their own calibration ([MODELS.md](MODELS.md)).

## Algorithmic assumptions

The pipeline assumes the input pages broadly resemble the sheets it was designed
for:

- **Four solid black corner fiducials** define the printable area. No fiducials
  → the page is left unmeasured (`no_fiducials`). Sheets without them need a
  different registration strategy.
- **Two QR codes**, top-right (id) and bottom-right (structured page code), each
  in roughly the ROI clip regions. Codes far outside the clips will not decode.
- **The bottom QR is authoritative** for page class and model. If your sheets do
  not carry such a code, classification falls back to fragile visual heuristics.
- **OMR rows are single-select** (one ITEM bubble, one SHEET bubble). The reader
  reports the single darkest bubble per row plus a margin; it is not a
  multi-select grid reader.
- **A4 portrait** page proportions (`595 × 842 pt`) are baked into the
  page-fraction clips.

## Accuracy & confidence caveats

- Confidence values are **heuristic quality signals**, not calibrated
  probabilities. Decode confidences are fixed per method; OMR confidence is the
  fill margin. Use `needs_review` for triage, not as a statistical guarantee.
- The system is tuned to **never silently guess**: when unsure it emits a best
  guess *and* flags it. It can still be wrong on a flagged page — that is what
  the flag and the debug crop are for.
- **Blank continuation spares are intentionally never flagged** ([OMR.md](OMR.md)).
  If your workflow needs to audit blanks too, change the policy in
  `_read_continuation`.

## Platform notes

- Developed and run on **macOS (Apple Silicon)** via a project virtualenv.
- **`pyzbar` is deliberately not used** — it deadlocks against Homebrew
  `libzbar` on Apple Silicon. Decoding uses `zxing-cpp` + the WeChat fallback
  ([QR-DECODING.md](QR-DECODING.md)). If you reintroduce `pyzbar` on another
  platform, test for the hang first.
- **Tesseract** must be installed natively (`brew install tesseract`) for the
  first-answer title OCR; everything else is pip-installable.
- The bundled `models/` WeChat files are public OpenCV assets, included so the
  decode fallback works without a separate download.

## Not included / out of scope

- No GUI, web service, or batch-queue orchestration — `extract.py` is a CLI.
- No database or downstream record linkage; output is JSON/CSV only.
- No synthetic-sample generator in the committed tree (a work-in-progress
  generator lived under the excluded `scratch/` and references removed
  constants).
- No automated test suite is committed; correctness was validated by the pure-
  logic checks, a synthetic-frame OMR check, and structural runs described in
  the project history. Porting those into a `tests/` directory is a natural
  next step.

## Reasonable next steps

- Replace the placeholder bottom-QR grammar and `models.json` with your real
  scheme and calibrated profiles.
- Add a `tests/` suite (the pure-logic and synthetic-frame checks are easy to
  formalise with `pytest`).
- Calibrate confidence against a labelled set if you need probabilistic
  thresholds rather than heuristic flags.
