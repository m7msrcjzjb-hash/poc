# QR decoding

The two QR codes are the backbone of the system: the **bottom** code is the
authoritative page classifier, and the **top** code is the booklet/student id.
Decoding them reliably on imperfect scans is the hardest correctness problem in
the pipeline.

## The cardinal rule: decode ROI clips only, never the full page

> **Calling the decoder on a full-page raster poisons subsequent ROI decodes
> within the same process**, silently dropping codes that otherwise decode
> perfectly from their clip. This is a native-layer interaction between MuPDF's
> pixmaps and the `zxing-cpp` reader.

Consequences enforced throughout `extract.py`:

- `_decode_qr` only ever receives a **clip** produced by `_clip_gray` — a small
  grayscale crop rendered straight from the PDF at the target DPI.
- In `process_page`, **both QR codes are decoded before the full-page
  `_render_gray` is ever called** in that worker process.
- There is no code path that runs the decoder over a whole page. The comment
  block at `extract.py:88` documents this; do not "optimise" it away.

This single rule recovered roughly the last ~5% of otherwise-undecodable pages.

## Regions of interest

Defined as page fractions in `layout.py`:

```python
TOP_QR_CLIP    = (0.700, 0.000, 1.000, 0.180)   # top-right
BOTTOM_QR_CLIP = (0.770, 0.880, 0.995, 0.990)   # bottom-right
NUMBER_CLIP    = (0.800, 0.108, 0.995, 0.170)   # printed digits under top QR
```

The **top clip is deliberately wide.** On shifted/skewed scans the student-id QR
drifts and needs its full quiet zone to decode; a tight clip silently loses
several percent of pages. The wide clip was validated by a clip sweep across a
full booklet — it recovered every otherwise-hard page with zero genuine misses.
The bottom clip can be tighter because that code sits in a stable corner.

## Escalation strategy (cheap first)

`_decode_qr` (`extract.py:114`) climbs a ladder and returns the moment anything
decodes:

```
for dpi in QR_DPIS = (300, 400, 500, 600):
    roi = clip rendered at dpi
    for (method, image) in _qr_variants(roi):
        if zxing decodes(image): return (text, method, conf)
# last resort:
WeChat detect+decode on the 2× upscaled 300-DPI ROI
```

`QR_DPIS` escalates resolution because some codes only resolve their modules at
higher DPI (500 was added specifically for one stubborn page). Normal pages
decode on the very first attempt (`roi` @ 300 DPI) and return immediately, so
the higher DPIs and extra variants are paid only by the few pages that need
them.

### Preprocessing variants

`_qr_variants` (`extract.py:98`) yields, cheapest first:

| method          | transform |
|-----------------|-----------|
| `roi`           | the raw grayscale clip |
| `otsu`          | Otsu binarisation |
| `up2`           | 2× cubic upscale |
| `up2_otsu`      | 2× upscale + Otsu |
| `up2_bil_otsu`  | 2× upscale + bilateral filter + Otsu |

### WeChat deep-learning fallback

If every DPI × variant fails, `_wechat()` runs OpenCV's WeChat QR detector +
super-resolution model (`models/detect.*`, `models/sr.*`) on the upscaled ROI.
These are public OpenCV assets included for convenience. The decoder object is
built lazily and cached per worker process (it is not picklable).

## Confidence

Each method maps to a fixed confidence (`_QR_CONF`, `extract.py:94`) — higher
means it decoded from a less-aggressively-altered image:

```python
{"roi": 1.0, "otsu": 0.93, "up2": 0.9, "up2_otsu": 0.88,
 "up2_bil_otsu": 0.85, "wechat": 0.8, "fail": 0.0}
```

So `top_conf` / `bottom_conf` double as a quality signal: a `roi` decode is
pristine; a `wechat` decode succeeded only after the heavy fallback and is worth
a closer look.

## Why not pyzbar / zbar?

`pyzbar` is **intentionally avoided**. On Apple Silicon with Homebrew `libzbar`
it deadlocks inside `zbar_image_scanner`, hanging the whole run. `zxing-cpp`
(rotation/inversion/downscale handling built in) plus the WeChat fallback covers
the decode space better and does not hang. This is also why
`requirements.txt` lists `zxing-cpp` and `opencv-contrib-python-headless` but
not `pyzbar`, and why no `zbar` Homebrew package is required.
