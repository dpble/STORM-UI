"""
Regression tests for the cross-platform XY alignment port (small synthetic data, no real data).

- section numbers and STORM image names with 2 or 3 digits
- the Python replacement for the Fiji macro storm_save_out.py
- xy_align paths (no backslash file names, folder with spaces)
- the conventional image warp uses the same axes as the bead transform
"""
import os
from pathlib import Path

import h5py
import numpy as np
import pytest
import tifffile
import yaml

from analysis_scripts import storm_export
from analysis_scripts.storm_export import (apply_lut_16bit, conv_sections, enhance_contrast_limits,
                                           find_storm_tiff, imagej_to_16bit, section_index,
                                           storm_contrast_16bit, storm_save_out)

SMALL_CONFIG = dict(shape_w=32, shape_h=32, scale=10, frame_750=1, frame_647=4, frame_561=7, frame_488=10)


# ---------------------------------------------------------------- naming

@pytest.mark.parametrize("name, index", [("Conv_000.dax", 0), ("Conv_00.dax", 0), ("Conv_012.dax", 12),
                                         ("647storm_001_mlist.tiff", 1), ("FFC_8.dax", 8)])
def test_section_index(name, index):
    assert section_index(os.path.join("some dir", name)) == index


def test_conv_sections_sorted_and_unique(tmp_path):
    for name in ["Conv_010.dax", "Conv_002.dax", "Conv_001.dax"]:
        (tmp_path / name).touch()
    assert conv_sections(str(tmp_path)) == [(1, "Conv_001"), (2, "Conv_002"), (10, "Conv_010")]
    (tmp_path / "Conv_01.dax").touch()
    with pytest.raises(ValueError):
        conv_sections(str(tmp_path))


def test_find_storm_tiff_prefers_three_digits_then_two(tmp_path):
    (tmp_path / "647storm_000_mlist.tiff").touch()
    (tmp_path / "647storm_00_mlist.tiff").touch()
    (tmp_path / "561storm_01_mlist.tiff").touch()
    (tmp_path / "488storm_0003_mlist.tiff").touch()
    assert find_storm_tiff(str(tmp_path), "647storm_", 0).endswith("647storm_000_mlist.tiff")
    assert find_storm_tiff(str(tmp_path), "561storm_", 1).endswith("561storm_01_mlist.tiff")
    assert find_storm_tiff(str(tmp_path), "488storm_", 3).endswith("488storm_0003_mlist.tiff")
    assert find_storm_tiff(str(tmp_path), "750storm_", 0) is None
    assert find_storm_tiff(str(tmp_path), "647storm_", 1) is None


# ---------------------------------------------------------------- ImageJ steps

def test_imagej_16bit_scales_float_min_max():
    out = imagej_to_16bit(np.array([[0.0, 0.5, 1.0, 2.0]], dtype=np.float32))
    assert out.dtype == np.uint16
    assert out.tolist() == [[0, 16384, 32768, 65535]]
    same = np.array([[1, 2, 3]], dtype=np.uint16)
    assert imagej_to_16bit(same).tolist() == same.tolist()


def test_enhance_contrast_saturates_0p15_percent_each_side():
    image = np.arange(10000, dtype=np.uint16).reshape(100, 100)
    # threshold = int(10000 * 0.3 / 200) = 15 pixels per side
    assert enhance_contrast_limits(image, 0.3) == (15, 9984)
    sparse = np.zeros((100, 100), dtype=np.uint16)
    sparse.flat[:100] = np.arange(1, 101) * 100
    lo, hi = enhance_contrast_limits(sparse, 0.3)
    assert lo == 0 and hi == 8500   # first value where the top count exceeds 15


def test_apply_lut_maps_range_to_full_16bit():
    image = np.array([[0, 100, 150, 200, 300]], dtype=np.uint16)
    out = apply_lut_16bit(image, 100, 200)
    assert out.tolist() == [[0, 0, 32768, 65535, 65535]]
    assert apply_lut_16bit(image, 5, 5).tolist() == image.tolist()


def test_storm_contrast_on_sparse_float_image():
    rng = np.random.default_rng(0)
    image = np.zeros((200, 200), dtype=np.float32)
    idx = rng.choice(image.size, 2000, replace=False)
    image.flat[idx] = rng.exponential(1.0, idx.size).astype(np.float32)
    out = storm_contrast_16bit(image)
    assert out.dtype == np.uint16 and out.max() == 65535 and out.min() == 0
    saturated = (out == 65535).mean()
    assert 0.0005 < saturated <= 0.002     # about 0.15 percent, as ImageJ
    assert ((out > 0) == (image > image.max() / 65535 * 0.5)).mean() > 0.99


def test_storm_save_out_writes_lab_names(tmp_path):
    exp = tmp_path / "exp with spaces"
    storm = exp / "stormtiffs"
    storm.mkdir(parents=True)
    rng = np.random.default_rng(1)
    for n in (0, 1):
        (exp / "analysis" / "individual_sections" / ("%04d" % n)).mkdir(parents=True)
        for ch in ("647", "561"):
            tifffile.imwrite(storm / f"{ch}storm_{n:03d}_mlist.tiff",
                             rng.exponential(1.0, (40, 40)).astype(np.float32))
    tifffile.imwrite(storm / "750storm_01_mlist.tiff", np.ones((40, 40), np.float32))  # 2-digit name
    messages = []
    written = storm_save_out(str(exp), ["647storm_", "561storm_", "750storm_", "488storm_"], log=messages.append)
    names = sorted(os.path.relpath(p, exp) for p in written)
    base = os.path.join("analysis", "individual_sections")
    assert names == sorted([
        os.path.join(base, "0000", "rawimages", "for_matlab", "647storm_000.tiff"),
        os.path.join(base, "0000", "rawimages", "for_matlab", "561storm_000.tiff"),
        os.path.join(base, "0001", "rawimages", "for_matlab", "647storm_001.tiff"),
        os.path.join(base, "0001", "rawimages", "for_matlab", "561storm_001.tiff"),
        os.path.join(base, "0001", "rawimages", "for_matlab", "750storm_001.tiff")])
    out = tifffile.imread(written[0])
    assert out.dtype == np.uint16 and out.shape == (40, 40) and out.max() == 65535
    assert any("488storm_000" in m for m in messages)


# ---------------------------------------------------------------- xy_align paths

def _write_dax(path, frames):
    from storm_analysis.sa_library.datawriter import DaxWriter
    writer = DaxWriter(str(path))
    for frame in frames:
        writer.addFrame(frame)
    writer.close()


def _movie(rng, n_frames=12, size=32):
    frames = []
    yy, xx = np.mgrid[:size, :size]
    for f in range(n_frames):
        frame = 100 + rng.poisson(20, (size, size)).astype(np.float64)
        if f % 3 != 0:
            frame += 3000 * np.exp(-((xx - 10 - f) ** 2 + (yy - 16) ** 2) / 8.0) + 400 * (1 + xx / size)
        frames.append(frame.astype(np.uint16))
    return frames


@pytest.fixture
def small_config(monkeypatch):
    monkeypatch.setattr(yaml, "safe_load", lambda f: dict(SMALL_CONFIG))


@pytest.mark.parametrize("digits", [3, 2])
def test_xy_align_paths_and_names(tmp_path, monkeypatch, small_config, digits):
    from analysis_scripts import XY_alignment
    exp = tmp_path / "exp with spaces"
    acq = exp / "acquisition"
    storm = exp / "stormtiffs"
    acq.mkdir(parents=True)
    storm.mkdir()
    rng = np.random.default_rng(2)
    fmt = "%0" + str(digits) + "d"
    for n in (0, 1):
        _write_dax(acq / ("Conv_" + fmt % n + ".dax"), _movie(rng))
        for ch in ("750", "647", "561", "488"):
            tifffile.imwrite(storm / (ch + "storm_" + fmt % n + "_mlist.tiff"),
                             rng.exponential(1.0, (320, 320)).astype(np.float32))
    for n in range(3):
        _write_dax(acq / f"FFC_{n}.dax", _movie(rng))
    calls = []
    monkeypatch.setattr(XY_alignment, "gen_bead_warp_and_chrom_align",
                        lambda folder, channel: calls.append((folder, channel)) or "success")

    XY_alignment.xy_align(str(exp), ["647storm_", "561storm_", "488storm_", "750storm_"], 561)

    assert calls == [(os.path.join(str(exp), ""), 561)]
    assert not [p for p in tmp_path.rglob("*") if "\\" in p.name]
    for n in (0, 1):
        folder = exp / "analysis" / "individual_sections" / ("%04d" % n)
        assert (folder / "aligned").is_dir()
        for name in ("488Visconv", "561Visconv", "647Visconv", "647IRconv", "750IRconv"):
            image = tifffile.imread(folder / "rawimages" / "for_matlab" / f"{name}_{n:03d}.tif")
            assert image.shape == (32, 32) and image.dtype == np.uint8 and image.max() > 0
        for ch in ("750", "647", "561", "488"):
            image = tifffile.imread(folder / "rawimages" / "for_matlab" / f"{ch}storm_{n:03d}.tiff")
            assert image.shape == (320, 320) and image.dtype == np.uint16 and image.max() == 65535
    assert (exp / "analysis" / "unaligned" / "conv_561").is_dir()
    assert (acq / "avg561ffc.tif").is_file()
    assert (acq / "distcorr" / "647ffc_00.tif").is_file()


# ---------------------------------------------------------------- warp orientation

SHIFTS_PX = {"750": (0.8, -0.3), "561": (-0.5, 0.2), "488": (0.3, 0.7)}   # moving -> 647, (x, y)


def _blob(size, x, y, sigma=1.2):
    yy, xx = np.mgrid[:size, :size]
    return 10 + 200 * np.exp(-((xx - x) ** 2 + (yy - y) ** 2) / (2 * sigma ** 2))


def _centroid(image, x0, y0, half=40):
    window = image[y0 - half:y0 + half, x0 - half:x0 + half].astype(np.float64)
    window = np.clip(window - np.median(image), 0, None)
    yy, xx = np.mgrid[:window.shape[0], :window.shape[1]]
    return (xx * window).sum() / window.sum() + x0 - half, (yy * window).sum() / window.sum() + y0 - half


def test_bead_warp_moves_conv_images_onto_647(tmp_path, small_config, monkeypatch):
    from analysis_scripts import combined_matlab_conversion as cmc
    import matplotlib.pyplot as plt
    plt.switch_backend("Agg")
    monkeypatch.setattr(cmc.plt, "savefig", lambda *a, **k: None)

    exp = tmp_path / "exp with spaces"
    bins = exp / "acquisition" / "bins"
    bins.mkdir(parents=True)
    for name in ("Regbead_1_00.dax", "Regbead_1_01.dax"):
        (exp / "acquisition" / name).touch()
    gx, gy = np.meshgrid(np.arange(4, 29, 4.0), np.arange(4, 29, 4.0))
    rng = np.random.default_rng(3)
    for k in range(6):
        ref = np.column_stack([gx.ravel(), gy.ravel()]) + rng.uniform(-0.5, 0.5, (gx.size, 2))
        fits = {"IR647": (7, ref), "Vis647": (10, ref)}
        for ch, frame in (("750", 1), ("561", 14), ("488", 21)):
            fits[ch] = (frame, ref - np.array(SHIFTS_PX[ch]))
        for suffix, (frame, xy) in fits.items():
            with h5py.File(bins / f"Regbead_1_{k:02d}_{suffix}mlist.hdf5", "w") as h5:
                h5[f"fr_{frame}/x"] = xy[:, 0]
                h5[f"fr_{frame}/y"] = xy[:, 1]

    section = exp / "analysis" / "individual_sections" / "0000"
    raw = section / "rawimages" / "for_matlab"
    raw.mkdir(parents=True)
    (section / "aligned").mkdir()
    x647, y647 = 12.0, 20.0
    images = {"647Visconv": _blob(32, x647, y647), "647IRconv": _blob(32, x647, y647)}
    for ch, name in (("750", "750IRconv"), ("561", "561Visconv"), ("488", "488Visconv")):
        dx, dy = SHIFTS_PX[ch]
        images[name] = _blob(32, x647 - dx, y647 - dy)
    for name, image in images.items():
        tifffile.imwrite(raw / f"{name}_000.tif", image.astype(np.uint8))

    assert cmc.gen_bead_warp_and_chrom_align(str(exp), 561) == "success"
    plt.close("all")

    tforms = np.load(exp / "acquisition" / "bead_registration" / "bead_warp_tforms.npz")
    np.testing.assert_allclose(tforms["tform_750_2_647"][:2, 2], np.array(SHIFTS_PX["750"]) * 10, atol=1e-6)

    aligned = section / "aligned"
    ref = tifffile.imread(aligned / "647Visconv_000.tif")
    rx, ry = _centroid(ref, 124, 204)
    for name in ("750IRconv", "561Visconv", "488Visconv"):
        moved = tifffile.imread(aligned / f"{name}_000.tif")
        assert moved.shape == (320, 320)
        mx, my = _centroid(moved, 124, 204)
        # 1 unit = 15.5 nm here; the old transposed warp missed by 5 to 11 units
        assert abs(mx - rx) < 1.5 and abs(my - ry) < 1.5, (name, mx - rx, my - ry)

    assert (exp / "analysis" / "unaligned" / "conv_561" / "000.tif").is_file()
    from PIL import Image
    merged = np.array(Image.open(exp / "analysis" / "unaligned" / "storm_merged" / "000.tif"))
    storm647 = tifffile.imread(aligned / "647storm_000.tif")
    assert merged.shape == (320, 320, 4)
    np.testing.assert_array_equal(merged[..., 0], storm647)
    assert storm647.max() > 200
