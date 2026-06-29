"""
layout.py - Geometry + per-model registry for the answer-sheet pipeline.

PROOF OF CONCEPT - no real scans or data are included in this repository. The
geometry below was calibrated against sample scanned booklets (A4, 595x842 pt,
~300 DPI grayscale) that are NOT distributed here. All identifiers, codes and
labels are illustrative.

WHAT IDENTIFIES A PAGE
----------------------
The bottom-right QR code is pre-printed and authoritative. Its format is:

        c g 456 y 2026 f 01 c 01 p 08
        ^ prefix letter  -> page class:  a = answer sheet
        ^^                                c = continuation sheet
          ^^^ model id   -> selects the layout profile (123, 456, ...)
              ^ y                          s = statement sheet (no fields)
                ^^^^ year
                     f.. c.. p..  form / column / page indices
   (a few cover pages carry a non-standard "VERSION..." token instead.)

So page classification and model selection come from the QR code, NOT from
fragile visual heuristics. Within an answer sheet ("a") we still OCR the title
to tell a first-answer page ("ANSWER TO ITEM x.y") from the multiple-choice
selection page ("SELECTION ITEMS").

PER-MODEL PROFILES
------------------
Different exam models have different item sets and therefore different OMR
grids. Profiles live in models.json (item labels + bubble positions); adding a
new exam model is a data edit there, not a code change.

FIELDS EXTRACTED PER PAGE
-------------------------
  top_id       top-right QR  -> plain student/booklet number, also printed below
  bottom_code  bottom-right QR -> the structured code above
  item         the ITEM number  (continuation: OMR bubble; first-answer: header)
  sheet        the SHEET number (continuation: OMR bubble; first-answer: 1)

Geometry is split into:
  (A) PAGE-fraction boxes  -> used on the raw rendered page for QR ROI decoding.
  (B) FRAME-fraction boxes -> used AFTER warping the 4-fiducial rectangle onto a
      canonical FRAME_W x FRAME_H image (sub-pixel stable OMR / OCR).
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from typing import Optional

# ----------------------------------------------------------------- raster sizes
A4_PT_W, A4_PT_H = 595.0, 842.0
RENDER_DPI = 200          # main pass: full page -> 1653 x 2339, ~100 ms/page
# QR codes are decoded from their ROI clips at these DPIs (escalating). The
# first is the normal path; the higher ones are retried only when a code will
# not decode. They are never decoded from the full-page raster (see extract.py).
QR_DPIS = (300, 400, 500, 600)

# ----------------------------------------------------- (A) raw-page QR ROI boxes
# (x0, y0, x1, y1) as fractions of the full page; generous enough to survive
# scan skew/shift, tight enough to drop the noisy header band around the code.
# The top box is deliberately wide: on shifted scans the student-id QR drifts and
# needs a full quiet zone to decode -- a tight box silently loses ~5% of pages.
TOP_QR_CLIP = (0.700, 0.000, 1.000, 0.180)
BOTTOM_QR_CLIP = (0.770, 0.880, 0.995, 0.990)
NUMBER_CLIP = (0.800, 0.108, 0.995, 0.170)   # printed digits under the top QR

# ----------------------------------------------------------- canonical frame (B)
# The fiducial frame = rectangle through the centres of the 4 black corner
# squares. We warp it onto FRAME_W x FRAME_H. Chosen so bubbles land ~36 px wide.
FRAME_W = 1500
FRAME_H = 2100

# fiducial detector tuning (operates on the inverted-Otsu raw render)
FIDUCIAL_AREA_MIN = 0.00015   # * (w*h)
FIDUCIAL_AREA_MAX = 0.004     # * (w*h)
FIDUCIAL_ASPECT = (0.7, 1.4)  # bw/bh bounds
FIDUCIAL_FILL_MIN = 0.80      # contour area / bbox area (solid square)
FIDUCIAL_MORPH = 7            # open kernel side

# ------------------------------------------------------------- page-type signal
# (Fallback only -- classification normally comes from the bottom QR code.)
# Continuation sheets have a solid black "ITEM" header bar here; first-answer
# sheets do not. Measure ink fraction in this frame band -> classify.
TYPEBAR_BAND = (0.05, 0.128, 0.95, 0.152)     # x0, y0, x1, y1 (frame fractions)
TYPEBAR_DARK_MIN = 0.40                        # >= -> continuation (solid-bar variant)

# Outline-bar continuation sheets miss the bar signal, so we also detect the
# printed bubble grid via annulus ink and require BOTH rows present.
RING_R_OUT = 20               # px, annulus outer radius in the canonical frame
RING_R_IN = 12                # px, annulus inner radius
RING_INK_MIN = 0.18           # annulus ink fraction that counts as "a ring here"
ITEM_RING_MIN = 10            # of 13 -> item row present
SHEET_RING_MIN = 3            # of 4  -> sheet row present

# ----------------------------------------------------- non-continuation header
# Title band (centred; x kept away from the right-side printed number) holding
# "ANSWER TO ITEM <x.y>" / "SELECTION ITEMS" / (outline-bar continuation)
# "CONTINUATION SHEET".
TITLE_OCR_BAND = (0.15, 0.075, 0.85, 0.140)    # x0, y0, x1, y1 (frame fractions)
TITLE_UPSCALE = 3                               # cubic upscale of the low-res band
TITLE_DPI = 360                                 # render DPI for the hi-res retry
TITLE_FRAME_SCALE = 1.5                         # warp onto a 1.5x canonical frame

# ------------------------------------------------------------------ OMR sampling
# bubble sampling: ring radius ~18 px in the frame; sample a smaller inner disk
# so an empty bubble's printed ring does not count as "filled".
BUBBLE_SAMPLE_R = 11          # px, inner disk radius in the canonical frame
OMR_FILL_MIN = 0.40           # darkest bubble must reach this to count as marked
OMR_MARGIN_MIN = 0.15         # darkest must beat runner-up by this -> confident


# ======================================================== per-model registry ===
@dataclass(frozen=True)
class Model:
    """One exam model's OMR layout. Bubble positions are canonical-frame fracs."""
    model_id: str
    name: str
    item_labels: tuple
    item_fx: Optional[tuple]
    item_fy: Optional[float]
    sheet_labels: tuple
    sheet_fx: Optional[tuple]
    sheet_fy: Optional[float]

    @property
    def has_omr(self) -> bool:
        """True when the continuation OMR grid is calibrated for this model."""
        return bool(self.item_fx and self.item_fy and self.sheet_fx and self.sheet_fy)

    def item_bubbles(self):
        return [(lab, fx, self.item_fy) for lab, fx in zip(self.item_labels, self.item_fx)]

    def sheet_bubbles(self):
        return [(lab, fx, self.sheet_fy) for lab, fx in zip(self.sheet_labels, self.sheet_fx)]

    @property
    def digits_to_item(self) -> dict:
        """digit-string -> canonical label, for snapping loose OCR onto items."""
        return {re.sub(r"\D", "", lab): lab for lab in self.item_labels}


def _load_models(path=None) -> dict:
    path = path or os.path.join(os.path.dirname(os.path.abspath(__file__)), "models.json")
    with open(path) as f:
        raw = json.load(f)
    out = {}
    for mid, d in raw.items():
        if mid.startswith("_"):
            continue
        out[mid] = Model(
            model_id=mid,
            name=d.get("name", mid),
            item_labels=tuple(d["item_labels"]),
            item_fx=tuple(d["item_fx"]) if d.get("item_fx") else None,
            item_fy=d.get("item_fy"),
            sheet_labels=tuple(d.get("sheet_labels", [])),
            sheet_fx=tuple(d["sheet_fx"]) if d.get("sheet_fx") else None,
            sheet_fy=d.get("sheet_fy"),
        )
    return out


MODELS = _load_models()
DEFAULT_MODEL_ID = "456"      # used only for the rare visual-fallback ring grid


def get_model(model_id: Optional[str]) -> Optional[Model]:
    return MODELS.get(model_id) if model_id else None


# ----------------------------------------------------------------- QR semantics
# Bottom code: <prefix:2><model:3>y<year:4>f<NN>c<NN>p<NN>
_BOTTOM_RE = re.compile(
    r"^(?P<prefix>[a-z]{2})(?P<model>\d{3})y(?P<year>\d{4})"
    r"f(?P<f>\d{2})c(?P<c>\d{2})p(?P<p>\d{2})$",
    re.IGNORECASE,
)

# prefix first-letter -> page class
_PREFIX_CLASS = {
    "c": "continuation",   # continuation sheet -> OMR item + sheet
    "a": "answer",         # answer sheet -> first_answer or selection (by title)
    "s": "statement",      # statement sheet -> no fields to extract
}


def parse_bottom(text: str) -> dict:
    """Structured parse of the bottom code. Always returns a dict (raw kept).

    Keys: raw, prefix, model, year, f, c, p, page_class.
    page_class is one of continuation/answer/statement/version/other.
    """
    if not text:
        return {"raw": text, "page_class": "other"}
    t = text.strip()
    m = _BOTTOM_RE.match(t)
    if not m:
        cls = "version" if t.lower().startswith("version") else "other"
        return {"raw": t, "page_class": cls}
    d = m.groupdict()
    d["raw"] = t
    d["page_class"] = _PREFIX_CLASS.get(d["prefix"][0].lower(), "other")
    return d


# ------------------------------------------------------------------ title logic
def parse_item_from_header(text: str, model: Optional[Model]):
    """Pull the item label from an OCR'd 'ANSWER TO ITEM x.y' header.

    Items are snapped onto the given model's known label set (digit-strings are
    unique within a model), so "22" => "2.2", "42" => "4.2", "81" => "8.1".
    Returns the canonical label, or None if no known item is present.
    """
    if not text or model is None:
        return None
    up = text.upper().replace(",", ".")
    m = re.search(r"ITEM\D{0,3}([0-9][0-9.\s]*)", up)
    if not m:
        m = re.search(r"([0-9][0-9.\s]*)", up)
    if not m:
        return None
    digits = re.sub(r"\D", "", m.group(1))
    return model.digits_to_item.get(digits)


def is_selection_title(text: str) -> bool:
    """True for the 'SELECTION ITEMS' section header."""
    return bool(text) and "SELECT" in text.upper()


def classify_title(text: str):
    """Map an OCR'd title to a page type, or None if inconclusive.

    Used to split an answer sheet into selection vs first_answer, and as a
    visual fallback when the bottom code is unreadable. Keyword precedence:
      "CONTIN" -> continuation ; "SELECT" -> selection (checked before ANSWER) ;
      "ANSWER"/"ITEM" -> first_answer.
    """
    if not text:
        return None
    up = text.upper()
    if "CONTIN" in up:
        return "continuation"
    if "SELECT" in up:
        return "selection"
    if "ANSWER" in up or "ITEM" in up:
        return "first_answer"
    return None


def is_known_item(label: str, model: Optional[Model]) -> bool:
    return bool(model) and label in model.item_labels
