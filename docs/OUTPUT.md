# Output reference

`extract.py` writes two files (default base name `results`, set with `--out`):

- **`<out>.json`** — the complete `rec` for every page, including nested parse
  details and the full OMR fill maps. Use this for auditing and downstream
  processing.
- **`<out>.csv`** — one flat row per page with the headline columns. Use this
  for spreadsheets / quick scanning.

One row/object is produced **per page, per input PDF**, in page order.

## JSON fields (per page)

| field | type | meaning |
|-------|------|---------|
| `file` | str | source PDF basename |
| `page` | int | 1-based page number within that PDF |
| `page_class` | str | from the bottom QR: `continuation` / `answer` / `statement` / `version` / `other` |
| `page_type` | str·null | resolved type: `continuation` / `first_answer` / `selection` / `statement` / `version` / null |
| `model` | str·null | 3-digit model id from the bottom code |
| `top_id` | str·null | decoded top QR (booklet/student number) |
| `top_method` | str | decode method (`roi`…`wechat`/`fail`) — see [QR-DECODING.md](QR-DECODING.md) |
| `top_conf` | float | decode confidence for the top code |
| `bottom_code` | str·null | decoded bottom QR (raw structured code) |
| `bottom_method` | str | decode method for the bottom code |
| `bottom_conf` | float | decode confidence for the bottom code |
| `bottom_parsed` | obj | full `parse_bottom` result (`prefix/model/year/f/c/p/raw/page_class`) |
| `item` | str·null | the ITEM label |
| `item_source` | str·null | how `item` was obtained: `omr` / `header` / `blank` / `selection` / null |
| `item_conf` | float | OMR margin (continuation) or `0.9` for a header-read item |
| `sheet` | str·null | the SHEET label (`"1"` on first-answer pages) |
| `sheet_conf` | float | OMR margin (continuation) or `1.0` on first-answer pages |
| `item_fills` | obj | continuation only: `{label: fill}` for the ITEM row |
| `sheet_fills` | obj | continuation only: `{label: fill}` for the SHEET row |
| `title_ocr` | str | answer pages: the OCR'd title text (kept for review context) |
| `fiducials` | bool | were the 4 corner squares found and the page warped |
| `needs_review` | bool | did any stage append a review reason |
| `review` | list[str] | machine-readable review reasons (see below) |

`page_type` vs `page_class`: `page_class` is what the **code** said; `page_type`
is what the page **resolved to** after OCR (e.g. an `answer` class splits into
`first_answer` or `selection`).

## CSV columns

A flat subset (`_CSV_COLS`, `extract.py:489`); `review` is joined with `;`:

```
file, page, page_class, model, page_type, top_id, bottom_code,
item, sheet, item_source, item_conf, sheet_conf,
top_method, bottom_method, top_conf, bottom_conf,
fiducials, needs_review, review
```

The nested `bottom_parsed`, `title_ocr`, `item_fills`, `sheet_fills` live only in
the JSON.

## Confidence semantics

| field | meaning of the number |
|-------|-----------------------|
| `top_conf` / `bottom_conf` | decode quality: `1.0` = clean `roi` decode … `0.8` = needed the WeChat fallback … `0.0` = failed |
| `item_conf` / `sheet_conf` (continuation) | OMR **margin** `best_fill − second_fill`: ~1.0 = one clearly-darkest bubble; ~0 = two competing marks |
| `item_conf` (first-answer header) | fixed `0.9` when an item was parsed from the title |
| `sheet_conf` (first-answer) | fixed `1.0` — the first answer sheet is sheet 1 by definition |

## Review reasons (`review[]`)

| reason | raised when |
|--------|-------------|
| `top_qr_failed` | no top QR decoded (and the page is not a version cover) |
| `bottom_qr_failed` | no bottom QR decoded |
| `bottom_qr_unparsed` | bottom decoded but did not match the grammar → visual fallback used |
| `no_fiducials` | fewer than 4 corner squares found; page left unmeasured |
| `unknown_model:<id>` | bottom code names a model id absent from `models.json` |
| `omr_uncalibrated:<id>` | model known but its OMR grid is not calibrated (`null` coords) |
| `item_unmarked` / `sheet_unmarked` | the *other* row was marked but this row was not (half-marked page) |
| `item_ambiguous` / `sheet_ambiguous` | a row's top two bubbles are within `OMR_MARGIN_MIN` |
| `item_ocr_failed` | a first-answer page whose item could not be read even after the high-DPI retry |

A blank continuation spare produces **no** reason (`item_source="blank"`,
`needs_review=False`) — see [OMR.md](OMR.md).

## Console summary

Per file and overall, `extract.py` prints page counts, per-field decode totals,
continuation vs first-answer split, total/per-page timing, and the
`needs_review` count. With `--debug`, flagged pages also dump header/QR crops
into `./debug/` for eyeballing.

## Triage workflow

1. Filter the CSV to `needs_review == True`.
2. Group by the `review` column to see *why* (the tally is also produced by
   `inspect_classes.py`, [TOOLS.md](TOOLS.md)).
3. For OMR doubts, open the matching `debug/` crop or re-run `verify_page.py` on
   that page.
