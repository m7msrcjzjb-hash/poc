# OMR: reading the bubbles

On continuation pages the ITEM and SHEET numbers are marked by filling a printed
bubble. `_read_continuation` (`extract.py:301`) reads both rows from the
binarised canonical frame.

## Sampling: inner disk, not the whole bubble

Each bubble is sampled over a **small inner disk**, not the full printed circle,
so an *empty* bubble's printed ring does not register as ink:

```python
BUBBLE_SAMPLE_R = 11           # inner-disk radius, canonical-frame px
_DISK = disk mask of radius BUBBLE_SAMPLE_R
```

`_fill_at(ink, fx, fy)` (`extract.py:215`) centres the disk on the bubble's
canonical coordinate and returns the **ink fraction** inside it (0…1):

```python
fill = (ink_pixels inside disk) / disk_area
```

`_read_row` (`extract.py:224`) evaluates every bubble in a row and returns the
best label, the best fill, the runner-up fill, and the full per-label fill map
(kept in the output for auditing).

## Decision thresholds

```python
OMR_FILL_MIN   = 0.40    # the darkest bubble must reach this to count as "marked"
OMR_MARGIN_MIN = 0.15    # darkest must beat the runner-up by this to be "confident"
```

For each row:

- `best_fill < OMR_FILL_MIN` → the row is **unmarked**.
- `best_fill ≥ OMR_FILL_MIN` → **marked**, label = darkest bubble.
- `best_fill − second_fill < OMR_MARGIN_MIN` → marked but **ambiguous** (two
  bubbles nearly equally dark) → flagged.

The reported **confidence is the margin** `round(best − second, 3)` — a clean
single mark approaches 1.0; two competing marks approach 0.

## The blank-spare rule (do not flag)

Every booklet is padded with **unused spare continuation sheets**. A page with
**neither row marked** is exactly that — expected, not an error:

```python
if not item_marked and not sheet_marked:
    rec["item_source"] = "blank"     # unused spare
    return                            # NO review flag
```

This is the single most important OMR policy: blank continuation pages are
silently recorded blank and **never** raise `needs_review`. Flagging them would
bury the genuinely problematic pages in noise.

## The half-marked rule (partial credit + targeted flag)

If **exactly one** row is marked, the marked row is read as a genuine value and
only the *missing* row is flagged:

| situation | result |
|-----------|--------|
| item marked, sheet not | keep `item`; `sheet=None`; flag `sheet_unmarked` |
| sheet marked, item not | keep `sheet`; `item=None`; flag `item_unmarked` |
| either row ambiguous   | keep the value; flag `item_ambiguous` / `sheet_ambiguous` |

This reflects reality: a candidate who marked the item but forgot the sheet (or
vice-versa) still gives one trustworthy field plus a precise reason to review
the other.

## Outputs attached

`_read_continuation` records, on the page's `rec`:

- `item`, `item_source` (`"omr"` / `"blank"`), `item_conf` (margin)
- `sheet`, `sheet_conf` (margin)
- `item_fills`, `sheet_fills` — the full `{label: fill}` maps for auditing

## Ring detection (printed-grid presence)

Separate from *fill* reading, the pipeline can detect whether a **printed bubble
grid exists** at all, used only by the visual fallback to recognise an
outline-bar continuation page whose bottom QR was unreadable. `_ring_count`
(`extract.py:201`) measures ink in an **annulus** around each bubble centre:

```python
RING_R_OUT = 20    RING_R_IN = 12    RING_INK_MIN = 0.18
ITEM_RING_MIN = 10   # of the item row → item grid present
SHEET_RING_MIN = 3   # of the sheet row → sheet grid present
```

A page counts as carrying the grid when **both** rows show enough rings
(`_ring_grid_present`, `extract.py:358`). This never overrides the bottom-QR
classification; it only helps the fallback when the code is missing.

## Tuning checklist

If reads look wrong on your own sheets:

1. Run `verify_page.py` to *see* the sampled centres and fills on a real page
   ([TOOLS.md](TOOLS.md)). Misaligned circles → recalibrate the grid
   (`calibrate_grid.py`, [MODELS.md](MODELS.md)), not the thresholds.
2. Empty bubbles reading as filled → lower `BUBBLE_SAMPLE_R` or raise
   `OMR_FILL_MIN`.
3. Genuine marks missed → lower `OMR_FILL_MIN`.
4. Frequent `*_ambiguous` on clean sheets → lower `OMR_MARGIN_MIN`.
