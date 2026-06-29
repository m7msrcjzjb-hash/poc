# Geometry: coordinates, fiducials, warping

The pipeline uses **two different coordinate systems**, and keeping them
separate is what makes OMR sub-pixel stable across skewed scans.

## (A) Page-fraction coordinates — for QR ROI clips

Used directly on the raw rendered page, as `(x0, y0, x1, y1)` fractions of full
page width/height. These feed `_clip_gray`, which renders just that rectangle
straight from the PDF:

```python
TOP_QR_CLIP    = (0.700, 0.000, 1.000, 0.180)
BOTTOM_QR_CLIP = (0.770, 0.880, 0.995, 0.990)
NUMBER_CLIP    = (0.800, 0.108, 0.995, 0.170)
```

They are generous enough to survive scan skew/shift but tight enough to drop the
noisy band around each code. Page fractions are robust to DPI: the same clip
works at 300, 400, 500 or 600 DPI.

## (B) Canonical-frame coordinates — for OMR and title OCR

After locating the page, everything measured is expressed as fractions of a
fixed **canonical frame**:

```python
FRAME_W, FRAME_H = 1500, 2100
```

Bubble positions in `models.json`, the OMR sampling, the type-bar band and the
title band are all canonical-frame fractions. Because every page is warped onto
this identical frame, a bubble centre is the *same* `(fx, fy)` regardless of how
the original scan was shifted, rotated or scaled.

## Fiducials: the 4 corner squares

`_find_fiducials` (`extract.py:137`) locates the four solid black corner squares
that define the printable area:

1. Invert + Otsu the grayscale page, then morphological-open with a
   `FIDUCIAL_MORPH (=7)` kernel to clean specks.
2. Keep contours whose area is within `[FIDUCIAL_AREA_MIN, FIDUCIAL_AREA_MAX] ×
   (w·h)`, whose bounding-box aspect is within `FIDUCIAL_ASPECT (0.7–1.4)`, and
   whose fill ratio (contour area / bbox area) ≥ `FIDUCIAL_FILL_MIN (0.80)` —
   i.e. genuinely solid squares.
3. Assign the surviving centroids to `tl / tr / br / bl` by nearest page corner.
4. **Reject** if two corners collapse onto the same blob (`< 4` distinct
   points) — a bad detection rather than a wrong answer.

If fewer than four are found, the page gets `no_fiducials`, a debug crop, and is
returned unmeasured. No fiducials → no trustworthy geometry → no guess.

## Warping to the canonical frame

`_warp` (`extract.py:167`) takes a perspective transform from the four fiducial
centres to the frame corners and warps with `INTER_AREA`:

```python
src = [tl, tr, br, bl]
dst = [[0,0], [FRAME_W,0], [FRAME_W,FRAME_H], [0,FRAME_H]]
frame = cv2.warpPerspective(gray, getPerspectiveTransform(src, dst), (FRAME_W, FRAME_H))
```

The frame size was chosen so printed bubbles land ~36 px wide, comfortably above
the sampling radii below.

## High-DPI re-warp for tiny text

The first-answer item lives in a small `"(* ITEM N.)"` box that is illegible at
the 200-DPI main render. `_ocr_title_hires` (`extract.py:281`) re-renders the
page at `TITLE_DPI (360)`, **reuses the already-found fiducials scaled by the
render ratio**, and warps onto a `TITLE_FRAME_SCALE (1.5)`× frame so the title
band is OCR'd at native resolution — no interpolation guesswork. The same
fiducials serve both the low- and high-res warps, so the two frames are
registered to each other.

## Named bands (canonical-frame fractions)

| Constant | Box | Purpose |
|----------|-----|---------|
| `TYPEBAR_BAND` | `(0.05, 0.128, 0.95, 0.152)` | ink-fraction test for the solid "ITEM" header bar (fallback page typing) |
| `TITLE_OCR_BAND` | `(0.15, 0.075, 0.85, 0.140)` | centred title line; x kept clear of the right-side printed number |

All geometry constants live in `layout.py` with explanatory comments; tune there.
