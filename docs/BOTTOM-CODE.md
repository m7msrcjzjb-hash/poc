# The bottom QR code (page grammar)

The bottom-right QR code is **pre-printed and authoritative**. It is the single
source of truth for *what a page is* and *which layout to use*. Everything
downstream keys off it, so visual classification is only ever a fallback.

> Proof of concept: the scheme, model ids (`123`, `456`), year and indices below
> are **illustrative placeholders**. No real codes are included.

## Grammar

```
   c g 456 y 2026 f 01 c 01 p 08
   │ │  │  │  │    │    │    │
   │ │  │  │  │    │    │    └─ p<NN>  page index
   │ │  │  │  │    │    └────── c<NN>  column index
   │ │  │  │  │    └─────────── f<NN>  form index
   │ │  │  │  └──────────────── <year> 4 digits
   │ │  │  └─────────────────── 'y'    fixed year separator
   │ │  └────────────────────── <model> 3 digits → selects the layout profile
   └─┴───────────────────────── <prefix> 2 letters; the FIRST letter is the page class
```

Parsed by `_BOTTOM_RE` in `layout.py`:

```python
^(?P<prefix>[a-z]{2})(?P<model>\d{3})y(?P<year>\d{4})
 f(?P<f>\d{2})c(?P<c>\d{2})p(?P<p>\d{2})$        # case-insensitive
```

## Prefix → page class

Only the **first letter** of the two-letter prefix matters (`_PREFIX_CLASS`):

| first letter | `page_class`   | meaning / fields extracted |
|--------------|----------------|-----------------------------|
| `c`          | `continuation` | OMR-read ITEM + SHEET bubbles |
| `a`          | `answer`       | first-answer page (item from header, sheet = 1) or selection page (no fields) |
| `s`          | `statement`    | statement sheet — no fields, recorded and skipped |
| anything else| `other`        | unknown → visual fallback |

## The version cover token

A few cover pages carry a non-standard token instead of the structured code.
`parse_bottom` recognises it by prefix:

```python
cls = "version" if t.lower().startswith("version") else "other"
```

Version pages are recorded (`page_class="version"`), skipped before the
full-page render, and — importantly — a **missing top QR on a version page is
not a review error**, because version covers carry no student-id QR by design.

## `parse_bottom` contract

Always returns a dict; never raises. On a non-matching string it still returns
`{"raw": ..., "page_class": "version" | "other"}` so callers can rely on
`page_class` always being present.

```python
>>> parse_bottom("cg456y2026f01c01p08")
{'prefix':'cg','model':'456','year':'2026','f':'01','c':'01','p':'08',
 'raw':'cg456y2026f01c01p08','page_class':'continuation'}

>>> parse_bottom("ag123y2026f01c01p16")["page_class"]
'answer'
>>> parse_bottom("VersionF01A2026")["page_class"]
'version'
>>> parse_bottom("garbage")["page_class"]
'other'
```

## Why authoritative classification matters

Scanned booklets interleave answer, continuation, statement and cover pages in
arbitrary order, and several page types look alike at a glance (e.g. outline-bar
continuation pages vs first-answer pages). Reading the printed code removes that
ambiguity entirely. The only time pixels decide the class is when the code is
physically undecodable, handled by `_visual_fallback` and always flagged
`bottom_qr_unparsed`. See [PIPELINE.md](PIPELINE.md).
