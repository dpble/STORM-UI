"""
Python replacement for the Fiji macro macros/storm_save_out.py, plus small
helpers for section file names used by XY alignment.

The Fiji macro did, for each section i and each STORM channel:
    open   stormtiffs/<ch>storm_NN_mlist.tiff
    run    "16-bit"                        (32-bit float -> 16-bit, scaled)
    run    "Enhance Contrast" saturated=0.3
    run    "Apply LUT"
    save   analysis/individual_sections/NNNN/rawimages/for_matlab/<ch>storm_NNN.tiff

This module does the same steps with numpy so no Fiji install is needed.
The arithmetic follows the ImageJ 1.54 source (TypeConverter,
ContrastEnhancer with the exact 16-bit histogram, LutApplier). It has not been
compared pixel for pixel with a real Fiji run. Older ImageJ versions computed
Enhance Contrast from a 256 bin histogram instead, which can give a different
upper limit on very sparse STORM images.
"""
import glob
import os
import re

import numpy as np
import tifffile

STORM_CHANNELS = ["750storm_", "647storm_", "561storm_", "488storm_"]


def section_index(path):
    """Section number from a name like Conv_000.dax, Conv_00.dax or 647storm_001_mlist.tiff."""
    match = re.search(r"_(\d+)(?:_mlist)?\.[^.]+$", os.path.basename(path))
    if match is None:
        raise ValueError(f"No section number in {path}")
    return int(match.group(1))


def conv_sections(acq_folder):
    """Sorted list of (section index, file stem) for acquisition/Conv_*.dax.

    Works for both 2-digit (Conv_00) and 3-digit (Conv_000) names.
    """
    sections = []
    for path in glob.glob(os.path.join(acq_folder, "Conv_*.dax")):
        sections.append((section_index(path), os.path.splitext(os.path.basename(path))[0]))
    sections.sort()
    indices = [index for index, _ in sections]
    if len(set(indices)) != len(indices):
        raise ValueError(f"Two conventional movies share a section number in {acq_folder}")
    return sections


def find_storm_tiff(storm_folder, base, index):
    """Find the rendered STORM image for one channel and section.

    The legacy macro opened base + '%02d' (storm_save_out.py) or base + '%03d'
    (storm_save_out_488wga.py). Real data uses 3 digits, so try 3 digits, then
    2 digits, then any zero padding. Returns None if nothing matches.
    """
    for name in (f"{base}{index:03d}_mlist.tiff", f"{base}{index:02d}_mlist.tiff"):
        path = os.path.join(storm_folder, name)
        if os.path.isfile(path):
            return path
    for path in sorted(glob.glob(os.path.join(storm_folder, glob.escape(base) + "*_mlist.tiff"))):
        rest = os.path.basename(path)[len(base):-len("_mlist.tiff")]
        if rest.isdigit() and int(rest) == index:
            return path
    return None


def imagej_to_16bit(image):
    """ImageJ Image > Type > 16-bit with 'scale when converting' on.

    A float image is mapped from its display range (min..max of the pixels
    after opening) to 0..65535 with value = (v - min) * 65535 / (max - min) + 0.5,
    truncated, as in ij.process.TypeConverter.convertFloatToShort.
    8-bit and 16-bit images keep their values.
    """
    image = np.asarray(image)
    if image.dtype == np.uint16:
        return image.copy()
    if image.dtype == np.uint8:
        return image.astype(np.uint16)
    data = image.astype(np.float64)
    finite = np.isfinite(data)
    lo = float(data[finite].min()) if finite.any() else 0.0
    hi = float(data[finite].max()) if finite.any() else 0.0
    scale = 1.0 if hi == lo else 65535.0 / (hi - lo)
    out = (data - lo) * scale + 0.5
    out[~finite] = 0
    return np.clip(out, 0, 65535).astype(np.uint16)


def enhance_contrast_limits(image16, saturated=0.3):
    """Display range chosen by ImageJ Process > Enhance Contrast (no normalize).

    ImageJ saturates saturated/2 percent of pixels at each end:
    threshold = int(pixelCount * saturated / 200); the low limit is the first
    value where the cumulative count exceeds threshold, the high limit the
    same from the top (ContrastEnhancer.getMinAndMax with histogram16).
    """
    hist = np.bincount(np.asarray(image16, dtype=np.uint16).ravel(), minlength=65536)
    threshold = int(hist.sum() * saturated / 200.0)
    cumulative = np.cumsum(hist)
    hmin = int(np.argmax(cumulative > threshold))
    cumulative_top = np.cumsum(hist[::-1])
    hmax = 65535 - int(np.argmax(cumulative_top > threshold))
    return hmin, hmax


def apply_lut_16bit(image16, lo, hi):
    """ImageJ Image > Lookup Tables > Apply LUT on a 16-bit image.

    Values <= lo become 0, values >= hi become 65535, values between are
    scaled by int((v - lo) / (hi - lo) * 65536) (ij.plugin.filter.LutApplier).
    If hi <= lo ImageJ leaves the image unchanged.
    """
    image16 = np.asarray(image16, dtype=np.uint16)
    if hi <= lo:
        return image16.copy()
    values = np.arange(65536, dtype=np.float64)
    table = ((values - lo) / (hi - lo) * 65536.0).astype(np.int64)
    table[values <= lo] = 0
    table[values >= hi] = 65535
    table = np.clip(table, 0, 65535).astype(np.uint16)
    return table[image16]


def storm_contrast_16bit(image, saturated=0.3):
    """16-bit, Enhance Contrast saturated=0.3, Apply LUT, 16-bit (the macro's steps)."""
    image16 = imagej_to_16bit(image)
    lo, hi = enhance_contrast_limits(image16, saturated)
    return apply_lut_16bit(image16, lo, hi)


def storm_save_out(expfolder, channels=None, sections=None, saturated=0.3, log=print):
    """Python version of the Fiji macro storm_save_out.py.

    expfolder: experiment folder with stormtiffs/ and analysis/individual_sections/.
    channels:  channel prefixes such as '647storm_'. The macro always used all
               four; pass the selected channels to limit the work.
    sections:  section numbers; default is every analysis/individual_sections/0* folder.
    Writes rawimages/for_matlab/<ch>storm_NNN.tiff (16-bit) and returns the
    list of written paths. Missing STORM images are reported and skipped, as
    combined_matlab_conversion then falls back to the conventional image.
    """
    storm_folder = os.path.join(expfolder, "stormtiffs")
    is_folder = os.path.join(expfolder, "analysis", "individual_sections")
    if sections is None:
        sections = sorted(int(name) for name in os.listdir(is_folder)
                          if name.startswith("0") and name.isdigit())
    if channels is None:
        channels = STORM_CHANNELS
    written = []
    for index in sections:
        for base in channels:
            source = find_storm_tiff(storm_folder, base, index)
            if source is None:
                log(f"No STORM image for {base}{index:03d} in {storm_folder}; skipped")
                continue
            target = os.path.join(is_folder, "%04d" % index, "rawimages", "for_matlab",
                                  base + "%03d" % index + ".tiff")
            log(f"Saving out 16-bit STORM image {target}")
            out = storm_contrast_16bit(tifffile.imread(source), saturated)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            tifffile.imwrite(target, out)
            written.append(target)
    return written
