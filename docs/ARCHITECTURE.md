# Architecture

Proof of concept — no real data is included in this repository. See
[LIMITATIONS.md](LIMITATIONS.md).

## Goals

1. **Accuracy with honesty.** Extract four fields per page; when uncertain,
   emit a best guess *plus* a confidence and a `needs_review` flag — never a
   silent guess.
2. **Speed.** Tens of milliseconds per page on commodity hardware, parallelised
   across CPU cores.
3. **Extensibility without code changes.** New exam layouts are added as data in
   `models.json`.

## Module map

| File | Responsibility |
|------|----------------|
| `extract.py` | The pipeline and CLI. Rendering, QR decoding, fiducial detection, perspective warp, OMR, title OCR, confidence assignment, review flagging, JSON/CSV output, multiprocessing driver. |
| `layout.py` | **All tunable geometry and grammar.** Raster DPIs, QR ROI clips, canonical-frame size, fiducial detector tuning, OMR/title bands, thresholds, the per-model registry (`Model`, `MODELS`), and the bottom-QR grammar (`parse_bottom`, `classify_title`, …). No image processing lives here. |
| `models.json` | Per-model OMR layout profiles (bubble labels + positions). Pure data. |
| `models/` | Public OpenCV WeChat-QR detector + super-resolution model files, used only for the last-resort decode fallback. |

The split is deliberate: **`layout.py` is the single place to tune the system**,
and `extract.py` is the single place that does pixel work. `models.json` is the
single place to add a layout.

## Data flow (per page)

```
 PDF page
    │
    ├─ _clip_gray(TOP_QR_CLIP)    ─► _decode_qr ─► top_id      (ROI only)
    ├─ _clip_gray(BOTTOM_QR_CLIP) ─► _decode_qr ─► bottom_code (ROI only)
    │                                   │
    │                                   ▼
    │                            L.parse_bottom()  ──► page_class + model id   (AUTHORITATIVE)
    │                                   │
    │            ┌──────────────────────┼───────────────────────────┐
    │   statement/version          continuation                   answer
    │   (record & return,          │                              │
    │    no full render)           │                              │
    │                              ▼                              ▼
    └─ _render_gray(RENDER_DPI) ─► _find_fiducials ─► _warp ─► canonical frame
                                       │                          │
                                       │              ┌───────────┴───────────┐
                                       │        continuation              first_answer
                                       │        _read_continuation        _read_answer
                                       │        (OMR item + sheet)        (title OCR → item; sheet=1)
                                       ▼
                                 confidences + needs_review + review[]  ─► rec
```

Key ordering guarantees enforced in `process_page` (`extract.py:400`):

1. **QR codes are decoded first**, from ROI clips only, before any full-page
   raster exists in the worker process. This is required for decode correctness
   (see [QR-DECODING.md](QR-DECODING.md)).
2. **Statement / version pages return before the full-page render** — they carry
   no extractable fields, so they skip fiducials, warping, OMR and OCR entirely.

## Concurrency model

`extract_pdf` (`extract.py:477`) maps pages across a `multiprocessing.Pool`.
Each worker opens its own `fitz` document and lazily builds its own WeChat
decoder in `_init` / `_wechat` — neither object is picklable, so they are
process-local globals rather than arguments. Work is chunked (`chunksize=2`) to
amortise IPC. `--workers 1` runs the identical code path in-process, which is
what the tools and tests use.

## Design principles

- **The printed code decides the page class, not the pixels.** Visual
  classification exists only as a fallback for an unreadable bottom QR
  (`_visual_fallback`, `extract.py:364`).
- **Cheap path first.** Each stage tries the fast, common case before escalating
  (QR: raw ROI at 300 DPI before higher DPIs / contrast variants / WeChat; OCR:
  low-res band before a high-DPI re-warp).
- **Expected-blank ≠ error.** Unused spare continuation sheets are recorded
  blank and never flagged. See [OMR.md](OMR.md).
- **Everything tunable is a named constant in `layout.py`.** No magic numbers in
  the pixel code.
