#!/usr/bin/env python3
"""Render a continuation page's ITEM+SHEET band with bubble centres + fills drawn.

Visual proof that the calibrated grid lands on the right bubbles and that the
read label matches the actually-marked bubble.
"""
import sys
import cv2
import numpy as np
import fitz

import layout as L
import extract as E

PDF = sys.argv[1]
PAGES = [int(x) for x in sys.argv[2:]]
MODEL_ID = "123"


def annotate(page, model):
    gray = E._render_gray(page, L.RENDER_DPI)
    fid = E._find_fiducials(gray)
    if not fid:
        return None
    frame = E._warp(gray, fid)
    ink = E._ink_binary(frame)
    vis = cv2.cvtColor(frame, cv2.COLOR_GRAY2BGR)
    for label, fx, fy in model.item_bubbles() + model.sheet_bubbles():
        cx, cy = int(fx * L.FRAME_W), int(fy * L.FRAME_H)
        fill = E._fill_at(ink, fx, fy)
        col = (0, 0, 255) if fill >= L.OMR_FILL_MIN else (0, 160, 0)
        cv2.circle(vis, (cx, cy), L.RING_R_OUT, col, 2)
        cv2.putText(vis, f"{label}:{fill:.2f}", (cx - 28, cy - 26),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.4, col, 1, cv2.LINE_AA)
    return vis[int(0.10 * L.FRAME_H):int(0.30 * L.FRAME_H), :]


def main():
    doc = fitz.open(PDF)
    model = L.get_model(MODEL_ID)
    for pg in PAGES:
        crop = annotate(doc[pg - 1], model)
        if crop is None:
            print(f"p{pg}: no fiducials")
            continue
        out = f"/tmp/verify_{PDF.split('_')[0]}_p{pg}.png"
        cv2.imwrite(out, crop)
        print(f"p{pg} -> {out}")


if __name__ == "__main__":
    main()
