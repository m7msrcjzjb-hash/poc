#!/usr/bin/env python3
"""
extract.py - Fast, robust extraction of the 4 sheet fields from a scanned PDF.

PROOF OF CONCEPT - ships with no real scans or data. Run it against your own
answer-sheet PDFs (see README and docs/).

Per page it returns:
    top_id        top-right QR  (plain student/booklet number)
    bottom_code   bottom-right QR (structured code)
    item          ITEM number  (OMR bubble, or printed header on first-answer pages)
    sheet         SHEET number (OMR bubble; 1 on first-answer pages)

Pipeline (per page, parallelised across CPU cores):
    1. decode top & bottom QR from their ROI clips (escalating DPI + contrast
       variants + WeChat); done first, never from the full-page raster
    2. parse the bottom QR -> page class + model (authoritative)
    3. statement/version pages: record and return (no full render)
    4. render page -> grayscale @ RENDER_DPI; detect 4 fiducials -> warp frame
    5. continuation -> OMR read ITEM + SHEET rows by inner-disk ink fraction
       first_answer -> OCR the header for the item, sheet = 1
    6. attach confidences; flag needs_review (+ debug crop) when uncertain

Usage:
    python extract.py <pdf> [more.pdf ...] [--dpi 200] [--workers N]
                      [--out results] [--debug] [--limit N]

Outputs <out>.json and <out>.csv (one row per page, per input file).
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import time
from multiprocessing import Pool, cpu_count

import cv2
import fitz  # PyMuPDF
import numpy as np
import zxingcpp

import layout as L

# --------------------------------------------------------------------- globals
# Set per worker process (fitz docs & the WeChat model are not picklable).
_DOC = None
_DOC_PATH = None
_WECHAT = None
_DEBUG_DIR = None


def _wechat():
    global _WECHAT
    if _WECHAT is None:
        base = os.path.join(os.path.dirname(os.path.abspath(__file__)), "models")
        _WECHAT = cv2.wechat_qrcode_WeChatQRCode(
            os.path.join(base, "detect.prototxt"),
            os.path.join(base, "detect.caffemodel"),
            os.path.join(base, "sr.prototxt"),
            os.path.join(base, "sr.caffemodel"),
        )
    return _WECHAT


# --------------------------------------------------------------- raster helpers
def _render_gray(page, dpi):
    pix = page.get_pixmap(dpi=dpi, colorspace=fitz.csGRAY)
    return np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width)


def _clip_gray(page, frac, dpi):
    x0, y0, x1, y1 = frac
    rect = fitz.Rect(x0 * L.A4_PT_W, y0 * L.A4_PT_H, x1 * L.A4_PT_W, y1 * L.A4_PT_H)
    zoom = dpi / 72.0
    pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), clip=rect,
                          colorspace=fitz.csGRAY)
    return np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width)


def _zxing_first(img):
    res = zxingcpp.read_barcodes(img)
    return res[0].text if res else None


# ------------------------------------------------------------------- QR decode
# IMPORTANT: QR codes are decoded ONLY from their ROI clips, never from the
# full-page raster. Calling zxingcpp.read_barcodes on a full-page image poisons
# subsequent marginal ROI decodes within the same process (a MuPDF<->zxing native
# interaction), silently dropping codes that otherwise decode fine. Keeping every
# decode on a small clip avoids the bug and is faster on the happy path.
_QR_CONF = {"roi": 1.0, "otsu": 0.93, "up2": 0.9, "up2_otsu": 0.88,
            "up2_bil_otsu": 0.85, "wechat": 0.8, "fail": 0.0}


def _qr_variants(roi):
    """Yield (method, image) preprocessing variants, cheapest first.

    The first variant (raw ROI) decodes virtually every real scan; the rest are
    only ever reached for damaged/blurred codes, so the extra work is paid only
    on the few pages that need it.
    """
    yield "roi", roi
    yield "otsu", cv2.threshold(roi, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[1]
    up = cv2.resize(roi, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    yield "up2", up
    yield "up2_otsu", cv2.threshold(up, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[1]
    bil = cv2.bilateralFilter(up, 7, 60, 60)
    yield "up2_bil_otsu", cv2.threshold(bil, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[1]


def _decode_qr(page, clip):
    """Decode one QR from its ROI clip, escalating DPI then preprocessing.

    -> (text|None, method, confidence). Normal pages hit 'roi' at the first DPI
    and return immediately; failing pages climb through higher DPIs, contrast
    variants, and finally WeChat before giving up.
    """
    for dpi in L.QR_DPIS:
        roi = _clip_gray(page, clip, dpi)
        for method, img in _qr_variants(roi):
            t = _zxing_first(img)
            if t:
                return t, method, _QR_CONF[method]
    # last resort: WeChat on the upscaled first-DPI ROI
    roi = _clip_gray(page, clip, L.QR_DPIS[0])
    up = cv2.resize(roi, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    texts, _ = _wechat().detectAndDecode(up)
    if len(texts):
        return texts[0], "wechat", _QR_CONF["wechat"]
    return None, "fail", 0.0


# ------------------------------------------------------------------- fiducials
def _find_fiducials(gray):
    h, w = gray.shape
    inv = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]
    k = cv2.getStructuringElement(cv2.MORPH_RECT, (L.FIDUCIAL_MORPH, L.FIDUCIAL_MORPH))
    op = cv2.morphologyEx(inv, cv2.MORPH_OPEN, k)
    cnts, _ = cv2.findContours(op, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    amin, amax = L.FIDUCIAL_AREA_MIN * w * h, L.FIDUCIAL_AREA_MAX * w * h
    lo, hi = L.FIDUCIAL_ASPECT
    cands = []
    for c in cnts:
        a = cv2.contourArea(c)
        if a < amin or a > amax:
            continue
        x, y, bw, bh = cv2.boundingRect(c)
        if bh == 0 or not (lo < bw / bh < hi):
            continue
        if a / (bw * bh) < L.FIDUCIAL_FILL_MIN:
            continue
        cands.append((x + bw / 2.0, y + bh / 2.0))
    if len(cands) < 4:
        return None
    corners = {"tl": (0, 0), "tr": (w, 0), "br": (w, h), "bl": (0, h)}
    chosen = {n: min(cands, key=lambda c: (c[0] - px) ** 2 + (c[1] - py) ** 2)
              for n, (px, py) in corners.items()}
    # reject if any two corners collapsed onto the same blob (bad detection)
    if len({(round(x), round(y)) for x, y in chosen.values()}) < 4:
        return None
    return chosen


def _warp(gray, fid):
    src = np.float32([fid["tl"], fid["tr"], fid["br"], fid["bl"]])
    dst = np.float32([[0, 0], [L.FRAME_W, 0], [L.FRAME_W, L.FRAME_H], [0, L.FRAME_H]])
    M = cv2.getPerspectiveTransform(src, dst)
    return cv2.warpPerspective(gray, M, (L.FRAME_W, L.FRAME_H),
                               flags=cv2.INTER_AREA, borderValue=255)


# --------------------------------------------------------------------- OMR/OCR
# Precompute the circular sampling mask once.
def _disk_mask(r):
    yy, xx = np.ogrid[-r:r + 1, -r:r + 1]
    return (xx * xx + yy * yy <= r * r)


_DISK = _disk_mask(L.BUBBLE_SAMPLE_R)
_DISK_AREA = int(_DISK.sum())


def _annulus_mask(r_out, r_in):
    yy, xx = np.ogrid[-r_out:r_out + 1, -r_out:r_out + 1]
    d2 = xx * xx + yy * yy
    return (d2 <= r_out * r_out) & (d2 >= r_in * r_in)


_ANN = _annulus_mask(L.RING_R_OUT, L.RING_R_IN)
_ANN_AREA = int(_ANN.sum())


def _ink_binary(frame):
    """Whole-frame ink mask (ink=1) via inverted Otsu."""
    return cv2.threshold(frame, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]


def _ring_count(ink, bubbles):
    """How many bubble positions show a printed ring (annulus ink >= min)."""
    r = L.RING_R_OUT
    n = 0
    for _, fx, fy in bubbles:
        cx, cy = int(round(fx * L.FRAME_W)), int(round(fy * L.FRAME_H))
        patch = ink[cy - r:cy + r + 1, cx - r:cx + r + 1]
        if patch.shape != _ANN.shape:
            continue
        if float((patch[_ANN] > 0).sum()) / _ANN_AREA >= L.RING_INK_MIN:
            n += 1
    return n


def _fill_at(ink, fx, fy):
    r = L.BUBBLE_SAMPLE_R
    cx, cy = int(round(fx * L.FRAME_W)), int(round(fy * L.FRAME_H))
    patch = ink[cy - r:cy + r + 1, cx - r:cx + r + 1]
    if patch.shape != _DISK.shape:
        return 0.0
    return float((patch[_DISK] > 0).sum()) / _DISK_AREA


def _read_row(ink, bubbles):
    """-> (label, best_fill, second_fill, all_fills{label:fill})."""
    fills = [(lab, _fill_at(ink, fx, fy)) for lab, fx, fy in bubbles]
    order = sorted(fills, key=lambda t: t[1], reverse=True)
    best_lab, best = order[0]
    second = order[1][1] if len(order) > 1 else 0.0
    return best_lab, best, second, {lab: round(v, 3) for lab, v in fills}


def _typebar_dark(frame):
    x0, y0, x1, y1 = L.TYPEBAR_BAND
    band = frame[int(y0 * L.FRAME_H):int(y1 * L.FRAME_H),
                 int(x0 * L.FRAME_W):int(x1 * L.FRAME_W)]
    if band.size == 0:
        return 0.0
    ink = cv2.threshold(band, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]
    return float((ink > 0).mean())


def _ocr_band(band, model):
    """OCR a cropped title band; prefer psm6, fall back to psm7.

    Returns the first reading that classifies as a page type or yields a known
    item; otherwise the longest reading (kept for review context). psm6 is
    markedly more reliable here -- psm7 tends to drop the boxed number or inject
    stray digits -- so it is always tried first.
    """
    import pytesseract
    band = cv2.threshold(band, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[1]
    best = ""
    for psm in (6, 7):
        t = pytesseract.image_to_string(band, config=f"--psm {psm}").strip().replace("\n", " ")
        if t and (L.classify_title(t) or L.parse_item_from_header(t, model)):
            return t
        if len(t) > len(best):
            best = t
    return best


def _title_band(frame, upscale):
    x0, y0, x1, y1 = L.TITLE_OCR_BAND
    band = frame[int(y0 * frame.shape[0]):int(y1 * frame.shape[0]),
                 int(x0 * frame.shape[1]):int(x1 * frame.shape[1])]
    if band.size == 0:
        return band
    if upscale > 1:
        band = cv2.resize(band, (band.shape[1] * upscale, band.shape[0] * upscale),
                          interpolation=cv2.INTER_CUBIC)
    return band


def _ocr_title(frame, model):
    """OCR the centred title line from the low-res canonical frame (upscaled)."""
    band = _title_band(frame, L.TITLE_UPSCALE)
    return _ocr_band(band, model) if band.size else ""


def _ocr_title_hires(page, fid, gray_lo, model):
    """Re-warp the page from a high-DPI render and OCR the title band.

    The first-answer item lives in a small "(* ITEM N.)" box that is too small
    to OCR at RENDER_DPI. We render the page again at TITLE_DPI, reuse the
    fiducials (scaled up by the render ratio) to warp onto a 1.5x frame, and OCR
    the same band at native resolution -- no interpolation guesswork.
    """
    gray_hi = _render_gray(page, L.TITLE_DPI)
    s = gray_hi.shape[0] / float(gray_lo.shape[0])
    fw, fh = int(L.FRAME_W * L.TITLE_FRAME_SCALE), int(L.FRAME_H * L.TITLE_FRAME_SCALE)
    src = np.float32([fid["tl"], fid["tr"], fid["br"], fid["bl"]]) * s
    dst = np.float32([[0, 0], [fw, 0], [fw, fh], [0, fh]])
    M = cv2.getPerspectiveTransform(src, dst)
    frame_hi = cv2.warpPerspective(gray_hi, M, (fw, fh),
                                   flags=cv2.INTER_AREA, borderValue=255)
    band = _title_band(frame_hi, 1)
    return _ocr_band(band, model) if band.size else ""


def _read_continuation(rec, ink, model):
    """Read the ITEM + SHEET OMR rows of a continuation page into rec.

    A continuation sheet with NEITHER row marked is an unused spare bound into
    every booklet -- expected, not an error -- so it is recorded blank (no review
    flag, item_source='blank'). A half-marked page (exactly one row) is treated
    as a genuine read of that row plus a review flag on the missing one.
    """
    rec["page_type"] = "continuation"
    ilab, ibest, isecond, ifills = _read_row(ink, model.item_bubbles())
    flab, fbest, fsecond, ffills = _read_row(ink, model.sheet_bubbles())
    rec["item_fills"], rec["sheet_fills"] = ifills, ffills
    item_marked = ibest >= L.OMR_FILL_MIN
    sheet_marked = fbest >= L.OMR_FILL_MIN

    if not item_marked and not sheet_marked:
        rec["item_source"] = "blank"        # unused spare continuation sheet
        return

    rec["item"], rec["item_source"], rec["item_conf"] = ilab, "omr", round(ibest - isecond, 3)
    if not item_marked:
        rec["item"] = None
        rec["review"].append("item_unmarked")
    elif ibest - isecond < L.OMR_MARGIN_MIN:
        rec["review"].append("item_ambiguous")

    rec["sheet"], rec["sheet_conf"] = flab, round(fbest - fsecond, 3)
    if not sheet_marked:
        rec["sheet"] = None
        rec["review"].append("sheet_unmarked")
    elif fbest - fsecond < L.OMR_MARGIN_MIN:
        rec["review"].append("sheet_ambiguous")


def _read_answer(rec, page, fid, gray, frame, model):
    """An 'a' answer sheet: selection page, or a first-answer page (item+sheet 1)."""
    title = _ocr_title(frame, model)
    rec["title_ocr"] = title
    if L.is_selection_title(title):
        rec["page_type"] = "selection"          # multiple-choice: no item/sheet
        rec["item_source"] = "selection"
        return
    rec["page_type"] = "first_answer"
    item = L.parse_item_from_header(title, model)
    if item is None:
        hi = _ocr_title_hires(page, fid, gray, model)   # nail the small boxed number
        if hi:
            rec["title_ocr"] = hi
            item = L.parse_item_from_header(hi, model)
    rec["item"], rec["item_source"] = item, "header"
    rec["sheet"], rec["sheet_conf"] = "1", 1.0          # first sheet => sheet 1
    if item is None:
        rec["review"].append("item_ocr_failed")
    else:
        rec["item_conf"] = 0.9


def _ring_grid_present(ink, model):
    return (model.has_omr
            and _ring_count(ink, model.item_bubbles()) >= L.ITEM_RING_MIN
            and _ring_count(ink, model.sheet_bubbles()) >= L.SHEET_RING_MIN)


def _visual_fallback(rec, page, fid, gray, frame, ink):
    """Used only when the bottom QR is unreadable: guess type from pixels."""
    rec["review"].append("bottom_qr_unparsed")
    model = L.get_model(L.DEFAULT_MODEL_ID)
    if _typebar_dark(frame) >= L.TYPEBAR_DARK_MIN or _ring_grid_present(ink, model):
        if model and model.has_omr:
            _read_continuation(rec, ink, model)
        else:
            rec["page_type"] = "continuation"
    else:
        _read_answer(rec, page, fid, gray, frame, model)


# ------------------------------------------------------------- per-page worker
def _init(path, debug_dir):
    global _DOC, _DOC_PATH, _DEBUG_DIR
    _DOC = fitz.open(path)
    _DOC_PATH = path
    _DEBUG_DIR = debug_dir


def _save_debug(tag, gray, frame):
    if not _DEBUG_DIR:
        return
    try:
        if frame is not None:
            band = frame[0:int(0.24 * L.FRAME_H), :]
            cv2.imwrite(os.path.join(_DEBUG_DIR, f"{tag}_header.png"), band)
        x0, y0, x1, y1 = L.TOP_QR_CLIP
        h, w = gray.shape
        qr = gray[int(y0 * h):int(y1 * h), int(x0 * w):int(x1 * w)]
        cv2.imwrite(os.path.join(_DEBUG_DIR, f"{tag}_topqr.png"), qr)
    except Exception:
        pass


def process_page(i):
    page = _DOC[i]
    rec = {
        "file": os.path.basename(_DOC_PATH), "page": i + 1,
        "page_type": None, "top_id": None, "top_method": "fail", "top_conf": 0.0,
        "bottom_code": None, "bottom_method": "fail", "bottom_conf": 0.0,
        "item": None, "item_source": None, "item_conf": 0.0,
        "sheet": None, "sheet_conf": 0.0,
        "fiducials": False, "needs_review": False, "review": [],
    }

    # ---- QR codes -----------------------------------------------------------
    # Decoded first, from ROI clips only, before any full-page raster exists in
    # this process (see _decode_qr: full-page decoding poisons ROI decoding).
    top, top_method, top_conf = _decode_qr(page, L.TOP_QR_CLIP)
    bottom, bottom_method, bottom_conf = _decode_qr(page, L.BOTTOM_QR_CLIP)
    rec["top_id"], rec["top_method"], rec["top_conf"] = top, top_method, top_conf
    rec["bottom_code"], rec["bottom_method"], rec["bottom_conf"] = bottom, bottom_method, bottom_conf
    binfo = L.parse_bottom(bottom)
    rec["bottom_parsed"] = binfo
    rec["model"] = binfo.get("model")
    rec["page_class"] = binfo.get("page_class")
    # Version cover pages (VERSION... token) carry no top student-id QR by design,
    # so a missing top code there is expected -- not a review error. Every other
    # page class (answer/continuation/statement) does carry one.
    if top is None and binfo.get("page_class") != "version":
        rec["review"].append("top_qr_failed")
    if bottom is None:
        rec["review"].append("bottom_qr_failed")

    # ---- page class comes from the bottom QR code (authoritative) -----------
    pclass = binfo.get("page_class")
    model = L.get_model(binfo.get("model"))

    # Non-answer sheets: statement / version cover. These carry
    # no item/sheet, so we record them and move on (not a review error). Done
    # before the full-page render so these pages skip it entirely.
    if pclass in ("statement", "version"):
        rec["page_type"] = pclass
        rec["needs_review"] = bool(rec["review"])
        return rec

    # ---- full-page render (needed for fiducials + OMR + title OCR) -----------
    gray = _render_gray(page, L.RENDER_DPI)
    fid = _find_fiducials(gray)
    if fid is None:
        rec["review"].append("no_fiducials")
        rec["needs_review"] = True
        _save_debug(f"{rec['file']}_p{i+1}_nofid", gray, None)
        return rec
    rec["fiducials"] = True
    frame = _warp(gray, fid)
    ink = _ink_binary(frame)

    if pclass == "continuation":
        if model is None:
            rec["page_type"] = "continuation"
            rec["review"].append(f"unknown_model:{binfo.get('model')}")
        elif not model.has_omr:
            rec["page_type"] = "continuation"
            rec["review"].append(f"omr_uncalibrated:{model.model_id}")
        else:
            _read_continuation(rec, ink, model)
    elif pclass == "answer":
        if model is None:
            rec["review"].append(f"unknown_model:{binfo.get('model')}")
        _read_answer(rec, page, fid, gray, frame, model)
    else:  # 'other' -> bottom code unreadable: best-effort visual fallback
        _visual_fallback(rec, page, fid, gray, frame, ink)

    rec["needs_review"] = bool(rec["review"])
    if rec["needs_review"]:
        _save_debug(f"{rec['file']}_p{i+1}", gray, frame)
    return rec


# -------------------------------------------------------------------- driver
def extract_pdf(path, dpi, workers, debug_dir, limit=None):
    doc = fitz.open(path)
    n = doc.page_count if limit is None else min(limit, doc.page_count)
    doc.close()
    idx = range(n)
    if workers == 1:
        _init(path, debug_dir)
        return [process_page(i) for i in idx]
    with Pool(processes=workers, initializer=_init, initargs=(path, debug_dir)) as pool:
        return pool.map(process_page, idx, chunksize=2)


_CSV_COLS = ["file", "page", "page_class", "model", "page_type", "top_id", "bottom_code",
             "item", "sheet", "item_source", "item_conf", "sheet_conf",
             "top_method", "bottom_method", "top_conf", "bottom_conf",
             "fiducials", "needs_review", "review"]


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pdfs", nargs="+")
    ap.add_argument("--dpi", type=int, default=L.RENDER_DPI)
    ap.add_argument("--workers", type=int, default=max(1, cpu_count() - 1))
    ap.add_argument("--out", default="results")
    ap.add_argument("--debug", action="store_true")
    ap.add_argument("--limit", type=int, default=None)
    args = ap.parse_args()

    if args.dpi != L.RENDER_DPI:
        L.RENDER_DPI = args.dpi

    debug_dir = None
    if args.debug:
        debug_dir = os.path.join(os.path.dirname(os.path.abspath(args.out)) or ".", "debug")
        os.makedirs(debug_dir, exist_ok=True)

    all_rows = []
    t0 = time.time()
    for path in args.pdfs:
        if not os.path.exists(path):
            print(f"!! skip missing {path}", file=sys.stderr)
            continue
        ts = time.time()
        rows = extract_pdf(path, args.dpi, args.workers, debug_dir, args.limit)
        all_rows.extend(rows)
        dt = time.time() - ts
        _summary(path, rows, dt)
    total = time.time() - t0

    with open(args.out + ".json", "w") as f:
        json.dump(all_rows, f, indent=2, ensure_ascii=False)
    with open(args.out + ".csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=_CSV_COLS, extrasaction="ignore")
        w.writeheader()
        for r in all_rows:
            row = dict(r)
            row["review"] = ";".join(r["review"])
            w.writerow(row)

    n = len(all_rows)
    rev = sum(r["needs_review"] for r in all_rows)
    print(f"\n==== {n} pages, {len(args.pdfs)} file(s) in {total:.1f}s "
          f"({total/max(n,1)*1000:.0f} ms/page; {args.workers} workers) ====")
    print(f"  needs_review: {rev}/{n} ({100*rev/max(n,1):.1f}%)")
    print(f"  wrote {args.out}.json / {args.out}.csv"
          + (f" + debug crops in {debug_dir}" if debug_dir else ""))


def _summary(path, rows, dt):
    n = len(rows)
    top = sum(bool(r["top_id"]) for r in rows)
    bot = sum(bool(r["bottom_code"]) for r in rows)
    item = sum(bool(r["item"]) for r in rows)
    sheet = sum(bool(r["sheet"]) for r in rows)
    cont = sum(r["page_type"] == "continuation" for r in rows)
    print(f"\n-- {os.path.basename(path)}: {n} pages in {dt:.1f}s "
          f"({dt/max(n,1)*1000:.0f} ms/pg) --")
    print(f"   top_id {top}/{n}  bottom {bot}/{n}  item {item}/{n}  sheet {sheet}/{n}"
          f"   [{cont} continuation / {n-cont} first-answer]")


if __name__ == "__main__":
    main()
