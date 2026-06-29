# The per-page pipeline

This walks through `process_page` (`extract.py:400`) in execution order. Every
page produces one `rec` dict (see [OUTPUT.md](OUTPUT.md) for the full schema).

## 0. Record skeleton

A `rec` is initialised with safe defaults: all fields `None`/`0.0`, methods
`"fail"`, `needs_review=False`, `review=[]`. Every later stage only *fills in*
fields, so a page that fails early still produces a well-formed row.

## 1. Decode both QR codes (ROI only, first)

```python
top,    top_method,    top_conf    = _decode_qr(page, L.TOP_QR_CLIP)
bottom, bottom_method, bottom_conf = _decode_qr(page, L.BOTTOM_QR_CLIP)
```

- Done **before any full-page raster exists in this worker** — decoding from a
  full-page image poisons subsequent ROI decodes (see
  [QR-DECODING.md](QR-DECODING.md)).
- The top and bottom codes are **independent**: different content, different
  clip, decoded separately.
- A missing **top** code is a review reason (`top_qr_failed`) **except** on
  version cover pages, which carry no top student-id QR by design.
- A missing **bottom** code is always a review reason (`bottom_qr_failed`).

## 2. Parse the bottom code → page class + model (authoritative)

```python
binfo = L.parse_bottom(bottom)      # → {raw, prefix, model, year, f, c, p, page_class}
model = L.get_model(binfo["model"])
```

`page_class` ∈ `continuation | answer | statement | version | other`. This — not
any visual signal — drives the rest of the pipeline. Grammar:
[BOTTOM-CODE.md](BOTTOM-CODE.md).

## 3. Short-circuit statement / version pages

```python
if pclass in ("statement", "version"):
    rec["page_type"] = pclass
    rec["needs_review"] = bool(rec["review"])
    return rec
```

These carry no item/sheet, so the page returns here — **before** the expensive
full-page render. Not a review error in itself.

## 4. Render + locate the page

```python
gray = _render_gray(page, L.RENDER_DPI)     # 200 DPI → ~1653 × 2339 grayscale
fid  = _find_fiducials(gray)                # 4 solid corner squares
```

If the four fiducials are not found, the page cannot be measured reliably:
`no_fiducials` review reason, a debug crop is dumped, and the page returns.
Otherwise the fiducial rectangle is warped onto the canonical
`FRAME_W × FRAME_H` frame and binarised once:

```python
frame = _warp(gray, fid)
ink   = _ink_binary(frame)
```

Geometry details: [GEOMETRY.md](GEOMETRY.md).

## 5. Branch on page class

### `continuation` → `_read_continuation` (OMR)
Reads the ITEM and SHEET bubble rows for the page's model.

- **Unknown model** (`unknown_model:<id>`) or **uncalibrated grid**
  (`omr_uncalibrated:<id>`) → recorded as continuation, flagged, no read
  attempted.
- Otherwise both rows are read by inner-disk ink fraction. A page with **neither
  row marked** is an unused spare → recorded blank, `item_source="blank"`, **not
  flagged**. A **half-marked** page reads the marked row and flags only the
  missing one. Full logic: [OMR.md](OMR.md).

### `answer` → `_read_answer` (title OCR)
OCRs the centred title band.

- `"SELECTION ITEMS"` → `page_type="selection"`, no item/sheet.
- Otherwise `page_type="first_answer"`: the item is parsed from the
  `"ANSWER TO ITEM x.y"` header (snapped to the model's known labels), and
  `sheet` is `1` by definition. If the low-res band fails, a **high-DPI re-warp**
  retries the small boxed number before flagging `item_ocr_failed`.

### `other` → `_visual_fallback`
Only reached when the bottom code is unreadable. Flags `bottom_qr_unparsed`,
then guesses the page type from pixels (type-bar darkness / printed ring grid)
using the default model. This is best-effort, always flagged for review.

## 6. Finalise

```python
rec["needs_review"] = bool(rec["review"])
if rec["needs_review"]:
    _save_debug(...)        # only with --debug
```

`needs_review` is simply "did any stage append a reason". Confidence values are
attached per field as they are read (see [OUTPUT.md](OUTPUT.md)).

## Timing

The expensive operations are the full-page render and (rarely) the high-DPI
title re-warp and WeChat fallback. Because QR-readable statement/version pages
skip the render, and because every escalation is lazy, the common page costs a
single render plus two ROI decodes. Across a representative multi-PDF run this
lands in the tens of milliseconds per page with `--workers` ≈ CPU count.
