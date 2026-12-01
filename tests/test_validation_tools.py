"""Tests for the small validation tools (synthetic data only)."""
import json

import numpy as np
import pytest
import tifffile

from analysis_scripts.bead_warp_check import bead_movies
from tools.compare_render import compare


def test_bead_movies_two_and_three_digit_names():
    names = ["Regbead_2_00_750mlist.hdf5", "Regbead_2_00_IR647mlist.hdf5", "Regbead_2_15_Vis647mlist.hdf5",
             "Regbead_2_000_488mlist.hdf5", "Regbead_2_001_561mlist.hdf5", "Regbead_2_00_750mlist.bin",
             "Regbead_1_00_750mlist.hdf5", "647storm_000_mlist.hdf5"]
    assert bead_movies(names, "Regbead_2_") == ["Regbead_2_00", "Regbead_2_000", "Regbead_2_001", "Regbead_2_15"]


def _spots(shape, pts):
    img = np.zeros(shape, np.float32)
    for y, x in pts:
        img[y:y + 3, x:x + 3] = 5.0
    return img


def test_compare_small_image_and_shift_sign(tmp_path):
    # 300 px render (smaller than the 1024 px crop) at scale 10.
    rng = np.random.default_rng(0)
    pts = [tuple(p) for p in rng.integers(20, 260, size=(40, 2))]
    lab = _spots((300, 300), pts)
    ours = _spots((300, 300), [(y + 30, x - 20) for y, x in pts])   # ours is 3 down, 2 left (camera px)
    tifffile.imwrite(tmp_path / "lab.tif", lab)
    tifffile.imwrite(tmp_path / "ours.tif", ours)
    r = compare(str(tmp_path / "ours.tif"), str(tmp_path / "lab.tif"), str(tmp_path / "out"))
    dy, dx = r["shift_to_move_ours_onto_lab_camera_px_(y,x)"]
    assert dy == pytest.approx(-3, abs=0.2) and dx == pytest.approx(2, abs=0.2)
    assert r["total_ratio_ours_over_lab"] == pytest.approx(1.0)
    assert (tmp_path / "out" / "crop_ours_left_lab_right.png").exists()
    assert json.loads((tmp_path / "out" / "compare.json").read_text())["shape"] == [300, 300]


def test_compare_all_zero_image_is_a_clear_error(tmp_path):
    tifffile.imwrite(tmp_path / "lab.tif", np.zeros((100, 100), np.float32))
    tifffile.imwrite(tmp_path / "ours.tif", _spots((100, 100), [(10, 10)]))
    with pytest.raises(SystemExit, match="all zero"):
        compare(str(tmp_path / "ours.tif"), str(tmp_path / "lab.tif"), str(tmp_path / "out"))
