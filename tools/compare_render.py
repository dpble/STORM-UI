#!/usr/bin/env python
"""Compare a STORM image rendered by this fork with the lab's reference render.

Both images come from storm-analysis hdf5_to_image.py (float32, one pixel per
1/scale camera pixel), so a faithful port should give nearly the same picture.

Reports:
  - total intensity of each image (roughly the number of rendered localizations)
  - the shift between them, from phase correlation on 10x binned images
  - Pearson correlation at several bin sizes (camera pixels and coarser)
and writes a side-by-side PNG of the full field and of a zoomed crop.

usage: python tools/compare_render.py OURS.tiff LAB.tiff OUT_DIR
"""
import json
import os
import sys

import numpy as np
import tifffile
from PIL import Image
from skimage.registration import phase_cross_correlation


def binned(a, f):
    h, w = (a.shape[0] // f) * f, (a.shape[1] // f) * f
    return a[:h, :w].reshape(h // f, f, w // f, f).sum(axis=(1, 3))


def to_png(a, path, hi=None):
    hi = hi if hi is not None else (np.percentile(a[a > 0], 99.5) if np.any(a > 0) else 1.0)
    Image.fromarray((np.clip(a / hi, 0, 1) * 255).astype(np.uint8)).save(path)


def compare(ours_path, lab_path, out_dir):
    os.makedirs(out_dir, exist_ok=True)
    ours = tifffile.imread(ours_path).astype(np.float64)
    lab = tifffile.imread(lab_path).astype(np.float64)
    if ours.shape != lab.shape:
        raise SystemExit(f"shape mismatch: ours {ours.shape}, lab {lab.shape}")
    report = {"shape": list(ours.shape),
              "total_ours": float(ours.sum()), "total_lab": float(lab.sum())}
    report["total_ratio_ours_over_lab"] = report["total_ours"] / report["total_lab"]

    shift, _, _ = phase_cross_correlation(binned(lab, 10), binned(ours, 10), upsample_factor=20)
    report["shift_camera_px_(y,x)"] = [float(s) for s in shift]
    report["shift_nm_(y,x)"] = [float(s) * 155.0 for s in shift]

    corr = {}
    for f in (1, 10, 40):
        a, b = binned(ours, f).ravel(), binned(lab, f).ravel()
        corr[f"bin_{f}"] = float(np.corrcoef(a, b)[0, 1])
    report["pearson"] = corr
    report["pearson_note"] = "bin_1 = rendered pixel (15.5 nm), bin_10 = camera pixel (155 nm), bin_40 = 620 nm"
    report["identical"] = bool(np.array_equal(ours, lab))
    report["max_abs_diff"] = float(np.abs(ours - lab).max())

    # Previews: full field binned to 896 px, and a 1024 px crop at full resolution
    # around the brightest 640 x 640 camera-pixel region of the lab image.
    ob, lb = binned(ours, 10), binned(lab, 10)
    hi = np.percentile(lb[lb > 0], 99.5)
    side = np.concatenate([ob, np.full((ob.shape[0], 8), hi), lb], axis=1)
    to_png(side, os.path.join(out_dir, "full_ours_left_lab_right.png"), hi)
    k = binned(lab, 1024)
    cy, cx = np.unravel_index(np.argmax(k), k.shape)
    y0, x0 = cy * 1024, cx * 1024
    oc, lc = ours[y0:y0 + 1024, x0:x0 + 1024], lab[y0:y0 + 1024, x0:x0 + 1024]
    hi = np.percentile(lc[lc > 0], 99.5)
    side = np.concatenate([oc, np.full((oc.shape[0], 8), hi), lc], axis=1)
    to_png(side, os.path.join(out_dir, "crop_ours_left_lab_right.png"), hi)
    report["crop_origin_rendered_px_(y,x)"] = [int(y0), int(x0)]
    with open(os.path.join(out_dir, "compare.json"), "w") as f:
        json.dump(report, f, indent=2)
    return report


if __name__ == "__main__":
    if len(sys.argv) != 4:
        raise SystemExit(__doc__)
    print(json.dumps(compare(*sys.argv[1:]), indent=2))
