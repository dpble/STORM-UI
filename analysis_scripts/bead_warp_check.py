"""
Check the bead registration warp on held-out bead movies.

gen_bead_warp_and_chrom_align builds the 750/561/488 -> 647 transforms from
Regbead_1_* fits and saves them to acquisition/bead_registration/bead_warp_tforms.npz.
This script applies them to other bead movies (default Regbead_2_*), matches
beads with the lab's corr_mols, and reports the distance between matched
beads before and after the warp, in nm.

Usage: python -m analysis_scripts.bead_warp_check EXPERIMENT [--prefix Regbead_2_] [--radius-px 1.0]
"""
import argparse
import json
import os
import re
import sys

import h5py
import numpy as np
from skimage.transform import SimilarityTransform

from .corr_mols_v8 import corr_mols

# (name, moving fit suffix, moving frame, reference fit suffix, reference frame, tform key)
# Frames are the ones hardcoded in combined_matlab_conversion.gen_bead_warp_and_chrom_align.
PAIRS = [("750->647", "750", 1, "IR647", 7, "tform_750_2_647"),
         ("561->647", "561", 14, "Vis647", 10, "tform_561_2_647"),
         ("488->647", "488", 21, "Vis647", 10, "tform_488_2_647")]


def load_xy(path, frame, scale):
    with h5py.File(path, "r") as h5:
        group = h5.get("fr_%d" % frame)
        if group is None:
            return np.zeros((0, 2))
        return np.column_stack([group["x"][:], group["y"][:]]) * scale


def bead_movies(names, prefix):
    """Movie stems (prefix plus number, any digit count: Regbead_2_00 or Regbead_2_000)
    that have bead fits among the file names."""
    stem = re.compile(re.escape(prefix) + r"\d+(?=_[A-Za-z0-9]+mlist\.hdf5$)")
    return sorted({m.group(0) for m in map(stem.match, names) if m})


def check(experiment, prefix="Regbead_2_", radius_px=1.0):
    bins = os.path.join(experiment, "acquisition", "bins")
    saved = np.load(os.path.join(experiment, "acquisition", "bead_registration", "bead_warp_tforms.npz"))
    scale = float(saved["scale"])
    nm_per_unit = float(saved["nm_per_pix"])  # 155 nm / scale
    movies = bead_movies(os.listdir(bins), prefix)
    results = {}
    for name, moving, mframe, ref, rframe, key in PAIRS:
        tform = SimilarityTransform(matrix=saved[key])
        before, after = [], []
        for movie in movies:
            a = load_xy(os.path.join(bins, f"{movie}_{moving}mlist.hdf5"), mframe, scale)
            b = load_xy(os.path.join(bins, f"{movie}_{ref}mlist.hdf5"), rframe, scale)
            if len(a) == 0 or len(b) == 0:
                continue
            # Same matching rule as the lab code: exactly one partner within the radius
            # after mapping the reference set back with the transform.
            m1, m2, _, _ = corr_mols(a[:, 0], a[:, 1], b[:, 0], b[:, 1], tform, radius_px * scale)
            if len(m1) == 0:
                continue
            pa, pb = a[m1], b[m2]
            before.append(np.hypot(*(pa - pb).T))
            after.append(np.hypot(*(tform(pa) - pb).T))
        before = np.concatenate(before) * nm_per_unit if before else np.zeros(0)
        after = np.concatenate(after) * nm_per_unit if after else np.zeros(0)
        results[name] = {
            "movies": len(movies),
            "matched_beads": int(after.size),
            "before_median_nm": float(np.median(before)) if before.size else None,
            "before_p90_nm": float(np.percentile(before, 90)) if before.size else None,
            "after_median_nm": float(np.median(after)) if after.size else None,
            "after_p90_nm": float(np.percentile(after, 90)) if after.size else None,
            "train_beads": int(saved["n_" + name[:3]]),
            "train_p90_nm": float(saved["cdf90_%s_nm" % name[:3]]),
        }
    return results


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[1])
    parser.add_argument("experiment")
    parser.add_argument("--prefix", default="Regbead_2_")
    parser.add_argument("--radius-px", type=float, default=1.0,
                        help="match radius in camera pixels (default 1 = 155 nm)")
    args = parser.parse_args(argv)
    print(json.dumps(check(args.experiment, args.prefix, args.radius_px), indent=2))


if __name__ == "__main__":
    sys.exit(main())
