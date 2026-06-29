#!/usr/bin/env python3
"""Auto-detect a model's continuation OMR grid (ring centres) from blank pages.

Warps a blank continuation page at 1.5x, finds printed empty bubbles as
ring-shaped connected components, clusters them into rows, and reports each
row's fy + the column fx list (canonical-frame fractions). Saves an annotated
crop so the column labels can be confirmed by eye.
"""
import sys
import cv2
import numpy as np
import fitz

import layout as L
import extract as E

PDF = sys.argv[1] if len(sys.argv) > 1 else "exam_123.pdf"
PAGES = [int(x) for x in sys.argv[2:]] or [11, 12, 13]
SCALE = 1.5


def warp_hi(page, fid, gray_lo):
    gray_hi = E._render_gray(page, L.TITLE_DPI)
    s = gray_hi.shape[0] / gray_lo.shape[0]
    fw, fh = int(L.FRAME_W * SCALE), int(L.FRAME_H * SCALE)
    src = np.float32([fid["tl"], fid["tr"], fid["br"], fid["bl"]]) * s
    dst = np.float32([[0, 0], [fw, 0], [fw, fh], [0, fh]])
    M = cv2.getPerspectiveTransform(src, dst)
    return cv2.warpPerspective(gray_hi, M, (fw, fh), flags=cv2.INTER_AREA, borderValue=255)


def detect_rings(frame):
    fw = frame.shape[1]
    fh = frame.shape[0]
    roi = frame[int(0.10 * fh):int(0.30 * fh), :]
    ink = cv2.threshold(roi, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]
    # close the ring outline into a blob so each bubble is one component
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9))
    soL = cv2.morphologyEx(ink, cv2.MORPH_CLOSE, k)
    n, lab, stats, cent = cv2.connectedComponentsWithStats(soL, 8)
    rings = []
    exp = int(round(2 * L.RING_R_OUT * SCALE))          # expected bubble px size
    for j in range(1, n):
        x, y, w, h, a = stats[j]
        if not (0.6 * exp < w < 1.8 * exp and 0.6 * exp < h < 1.8 * exp):
            continue
        if not (0.7 < w / h < 1.4):
            continue
        cx, cy = cent[j]
        rings.append((cx / fw, (cy + int(0.10 * fh)) / fh))
    return sorted(rings, key=lambda p: (round(p[1], 2), p[0]))


def cluster_rows(rings, tol=0.01):
    rows = []
    for fx, fy in rings:
        for row in rows:
            if abs(row["fy"] - fy) < tol:
                row["xs"].append(fx)
                row["ys"].append(fy)
                break
        else:
            rows.append({"fy": fy, "xs": [fx], "ys": [fy]})
    for row in rows:
        row["fy"] = round(float(np.mean(row["ys"])), 4)
        row["xs"] = [round(x, 3) for x in sorted(row["xs"])]
    return [r for r in rows if len(r["xs"]) >= 3]


def main():
    doc = fitz.open(PDF)
    for pg in PAGES:
        page = doc[pg - 1]
        gray = E._render_gray(page, L.RENDER_DPI)
        fid = E._find_fiducials(gray)
        if not fid:
            print(f"p{pg}: no fiducials")
            continue
        frame = warp_hi(page, fid, gray)
        rings = detect_rings(frame)
        rows = cluster_rows(rings)
        print(f"\n=== {PDF} p{pg}: {len(rows)} candidate rows ===")
        for row in rows:
            print(f"  fy={row['fy']}  n={len(row['xs']):>2}  fx={row['xs']}")
        # annotate
        vis = cv2.cvtColor(frame, cv2.COLOR_GRAY2BGR)
        for fx, fy in rings:
            cv2.circle(vis, (int(fx * frame.shape[1]), int(fy * frame.shape[0])),
                       int(L.RING_R_OUT * SCALE), (0, 0, 255), 2)
        out = f"/tmp/grid_{PDF.split('_')[0]}_p{pg}.png"
        crop = vis[int(0.10 * frame.shape[0]):int(0.30 * frame.shape[0]), :]
        cv2.imwrite(out, crop)
        print(f"  annotated -> {out}")


if __name__ == "__main__":
    main()
