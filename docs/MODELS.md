# Models: per-layout profiles

Different exam models print different item sets, so their continuation-page OMR
grids differ. Each layout is a **data profile** in `models.json` — adding one is
a data edit, never a code change.

> Proof of concept: `models.json` ships two **illustrative** profiles (`123`,
> `456`) with placeholder labels and calibrated-looking coordinates. They do not
> correspond to any real exam.

## `models.json` schema

```jsonc
{
  "_comment": "... keys starting with _ are ignored ...",
  "123": {
    "name": "Model 123",
    "_note": "free-form provenance note (ignored by the loader)",
    "item_labels": ["2.3","2.4","3","4.2","5.1","7.2","8.1","8.3"],
    "item_fx":     [0.202,0.296,0.373,0.468,0.561,0.655,0.749,0.843],
    "item_fy":     0.168,
    "sheet_labels":["2","3","4","5","6"],
    "sheet_fx":    [0.654,0.717,0.780,0.843,0.906],
    "sheet_fy":    0.204
  },
  "456": { ... }
}
```

| key | meaning |
|-----|---------|
| top-level key | the **3-digit model id** = middle field of the bottom QR (`ag`**`123`**`y2026…`) |
| `name` | human label (shown in tooling) |
| `item_labels` | ordered ITEM bubble labels, left→right |
| `item_fx` | canonical-frame **x** fraction of each item bubble (same length as `item_labels`) |
| `item_fy` | canonical-frame **y** fraction of the whole item row |
| `sheet_labels` / `sheet_fx` / `sheet_fy` | same, for the SHEET row |
| any `_*` key | ignored by the loader (use for comments / provenance) |

Coordinates are **canonical-frame fractions** (see [GEOMETRY.md](GEOMETRY.md)),
so they are independent of scan DPI and skew.

## How it is loaded

`_load_models` (`layout.py:145`) reads the JSON into frozen `Model` dataclasses,
skipping `_`-prefixed keys. Each `Model` exposes:

- `item_bubbles()` / `sheet_bubbles()` → `[(label, fx, fy), …]` for sampling.
- `has_omr` → `True` only when **all** of `item_fx/item_fy/sheet_fx/sheet_fy` are
  present. Set any of them to `null` to declare a model *known but not yet
  calibrated*: its continuation pages are then flagged `omr_uncalibrated:<id>`
  instead of being mis-read.
- `digits_to_item` → maps digit-strings to labels (`"22" → "2.2"`) so loose OCR
  on first-answer headers snaps onto real items.

`DEFAULT_MODEL_ID` (`layout.py:167`) is used **only** by the visual fallback when
the bottom code is unreadable and no model id is available.

## Onboarding a new model

1. **Get the id.** Read a continuation page's bottom QR; the 3-digit middle
   field is the model id.
2. **Calibrate the grid.** Run `calibrate_grid.py` against blank continuation
   pages of that model — it detects the printed bubble rings, clusters them into
   rows, and prints each row's `fy` plus the `fx` column list, with an annotated
   crop saved to `/tmp` so you can confirm the column order by eye:

   ```bash
   python calibrate_grid.py your_scan.pdf 11 12 13
   ```

3. **Label the columns.** Read the printed labels above the bubbles left→right
   into `item_labels` / `sheet_labels`, matching the detected `fx` order.
4. **Add the profile** to `models.json` using the detected `fy`/`fx`.
5. **Verify visually.** Run `verify_page.py` on a *marked* page of that model and
   confirm the drawn circles sit on the bubbles and the chosen label matches the
   filled one ([TOOLS.md](TOOLS.md)):

   ```bash
   python verify_page.py your_scan.pdf 9 10
   ```

No code changes are required at any step.

## Why data, not code

Booklet layouts change between exam sessions and subjects, but the *algorithm*
(warp → sample disks → threshold) does not. Keeping layouts in `models.json`
means new sessions are onboarded by non-programmers with the two helper tools,
and the pipeline code stays frozen and well-tested.
