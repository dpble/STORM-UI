#!/usr/bin/env python
"""Compare a STORM image rendered by this fork with the lab's reference render.

Both images come from storm-analysis hdf5_to_image.py (float32, one pixel per
1/scale camera pixel), so a faithful port should give nearly the same picture.

Reports:
  - total intensity of each image (roughly the number of rendered localizations)
  - the shift that moves ours onto the lab image, from phase correlation at camera pixels
  - Pearson correlation at several bin sizes (camera pixels and coarser)
and writes a side-by-side PNG of the full field and of a zoomed crop.

usage: python tools/compare_render.py OURS.tiff LAB.tiff OUT_DIR [--scale 10] [--pixel-nm 155]
"""
import json
import os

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


def _hi(a):
    """99.5th percentile of the nonzero pixels, for display scaling (1.0 if all zero)."""
    nz = a[a > 0]
    return float(np.percentile(nz, 99.5)) if nz.size else 1.0


def _brightest_window(img, size):
    """Top-left corner of the size x size window with the most total intensity."""
    c = np.pad(img, ((1, 0), (1, 0))).cumsum(0).cumsum(1)
    s = c[size:, size:] - c[:-size, size:] - c[size:, :-size] + c[:-size, :-size]
    y0, x0 = np.unravel_index(np.argmax(s), s.shape)
    return int(y0), int(x0)


def compare(ours_path, lab_path, out_dir, scale=10, pixel_nm=155.0):
    os.makedirs(out_dir, exist_ok=True)
    ours = tifffile.imread(ours_path).astype(np.float64)
    lab = tifffile.imread(lab_path).astype(np.float64)
    if ours.shape != lab.shape:
        raise SystemExit(f"shape mismatch: ours {ours.shape}, lab {lab.shape}")
    if not np.any(lab) or not np.any(ours):
        raise SystemExit("one of the images is all zero, nothing to compare")
    report = {"shape": list(ours.shape),
              "total_ours": float(ours.sum()), "total_lab": float(lab.sum())}
    report["total_ratio_ours_over_lab"] = report["total_ours"] / report["total_lab"]

    # skimage returns the shift that moves the second image (ours) onto the first (lab).
    shift, _, _ = phase_cross_correlation(binned(lab, scale), binned(ours, scale), upsample_factor=20)
    report["shift_to_move_ours_onto_lab_camera_px_(y,x)"] = [float(s) for s in shift]
    report["shift_to_move_ours_onto_lab_nm_(y,x)"] = [float(s) * pixel_nm for s in shift]

    corr = {}
    for f in (1, scale, 4 * scale):
        a, b = binned(ours, f).ravel(), binned(lab, f).ravel()
        corr[f"bin_{f}"] = float(np.corrcoef(a, b)[0, 1])
    report["pearson"] = corr
    report["pearson_note"] = (f"bin_1 = rendered pixel ({pixel_nm / scale:g} nm), bin_{scale} = camera pixel "
                              f"({pixel_nm:g} nm), bin_{4 * scale} = {4 * pixel_nm:g} nm")
    report["identical"] = bool(np.array_equal(ours, lab))
    report["max_abs_diff"] = float(np.abs(ours - lab).max())

    # Previews: the full field binned to camera pixels, and a full-resolution crop
    # (up to 1024 rendered px a side) over the brightest part of the lab image.
    ob, lb = binned(ours, scale), binned(lab, scale)
    hi = _hi(lb)
    side = np.concatenate([ob, np.full((ob.shape[0], 8), hi), lb], axis=1)
    to_png(side, os.path.join(out_dir, "full_ours_left_lab_right.png"), hi)
    size = min(1024, *lab.shape)
    y0, x0 = _brightest_window(lab, size)
    oc, lc = ours[y0:y0 + size, x0:x0 + size], lab[y0:y0 + size, x0:x0 + size]
    hi = _hi(lc)
    side = np.concatenate([oc, np.full((oc.shape[0], 8), hi), lc], axis=1)
    to_png(side, os.path.join(out_dir, "crop_ours_left_lab_right.png"), hi)
    report["crop_origin_rendered_px_(y,x)"] = [y0, x0]
    with open(os.path.join(out_dir, "compare.json"), "w") as f:
        json.dump(report, f, indent=2)
    return report


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("ours")
    parser.add_argument("lab")
    parser.add_argument("out_dir")
    parser.add_argument("--scale", type=int, default=10, help="render scale (rendered px per camera px)")
    parser.add_argument("--pixel-nm", type=float, default=155.0, help="camera pixel size in nm")
    args = parser.parse_args()
    print(json.dumps(compare(args.ours, args.lab, args.out_dir, args.scale, args.pixel_nm), indent=2))
