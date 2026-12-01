# Porting log: STORM-UI (STORMpro) to Python 3.12 and PyQt6

Fork: https://github.com/dpble/STORM-UI (upstream: SpeerLab/STORM-UI, last commit Oct 2021)
Branch: `pyqt6-port`
Machine: MacBook (Apple Silicon), macOS, Python 3.12.6

## Setup

1. `brew install fftw lapack` (C libraries storm-analysis needs).
2. storm-analysis is not on PyPI or conda-forge anymore, so it is built from source:
   `git clone https://github.com/ZhuangLab/storm-analysis ../storm-analysis`, then
   `pip install -e ../storm-analysis` inside `.venv`. Version 2.4.1.
3. Its own test suite: **294 passed, 1 skipped** (the skip is its PyQt6 visualizer test, PyQt6 not installed yet).
4. `./run_dev.sh` recreates the lab PC's Python path (storm_analysis, sa_library and
   analysis_scripts on PYTHONPATH) so the original bare imports work. Temporary.

## Smoke tests (`tests/test_smoke.py`)

Run: `QT_QPA_PLATFORM=offscreen ./run_dev.sh -m pytest -q tests`

Uses storm-analysis's bundled test movie (`test/data/test.dax`, 10 frames) until the lab data set is available.

1. Main window launches.
2. Loads a .dax movie and steps frames with `.` `,` `Home` `End` `l`.
3. 3D-DAOSTORM fit on the test movie finds about 1998 localizations (storm-analysis's reference number, 5% tolerance).
4. Fitted HDF5 loads as a localization overlay on the movie.

Written to work on both PyQt5 and PyQt6, so the same tests run before and after the port.

## Baseline on PyQt5 (before the port)

Status: **4 of 4 smoke tests pass** after the fixes below.

### What broke and how it was fixed

| # | File | Problem | Fix |
|---|------|---------|-----|
| 1 | requirements.txt | 2021 pins (numpy 1.19, scipy 1.5, pandas 0.24, pywinpty) do not install on Python 3.12 / Apple Silicon | Installed current versions; new pinned list to come with the port |
| 2 | scmos_batch_fitting.py | `import storm_analysis.Name_Correction`: lab-local file, not in any repo | Import commented out. Its only use (line 44) was already commented out |
| 3 | z_alignment.py, z_alignment_561storm_488wga.py | `from cproc import *`, `from reorder import *`: lab-local files, not in the repo | Wrapped in try/except so the GUI loads. Z-alignment may need them |
| 4 | image_chrom_align_hcam.py, combined_matlab_conversion.py | `tifffile.imsave` removed from tifffile | `from tifffile import imwrite as imsave` |
| 5 | corr_mols_v8.py, main.py | `np.int`, `np.float` removed in numpy 1.24 | Plain `int`, `float` |
| 6 | main.py `handleFrameSpinBox` | **Off-by-one bug**: frame box is 1-indexed but its value was used as the 0-indexed frame. Every step moved 2 frames, so the viewer skipped every other frame and opened on frame 2 | `value() - 1`. Verified: steps now go 0, 1, 2, 3 |

Also needed `image_registration` (Adam Ginsburg's package, used by py_dftregistration.py) and `tqdm`, which were missing from requirements.txt.

### Smaller issues seen, not fixed yet

- Drag and drop a movie: the "of N" frame count label is not updated (shows "of 10000"). Load Movie button does update it.
- "Load Experiment Folder" button text is clipped.
- Font "MS Shell Dlg 2" (Windows-only) is requested in the .ui files; Qt substitutes it.

## Questions for Dr. Speer

1. Are `cproc.py`, `reorder.py`, and `Name_Correction.py` on the lab computer? Z-alignment imports the first two.
2. z_alignment.py calls `fiji_z_align1_488wga.py`, `fiji_z_align2_488wga.py`, `fiji_z_align3_488wga.py`, but `macros/` only has the `_FullChannel` versions of the 488 scripts and no `fiji_z_align3_488wga.py`. Are the others somewhere?
3. Fiji path is hardcoded to `C:/Users/Colenso/Fiji.app/ImageJ-win64` with `-Xms50g -Xmx50g`. Is the lab analysis PC still Windows with 64+ GB RAM? (Plan: move path and memory into configs/.)
4. MATLAB: the MATLAB calls in batch fitting are commented out, and `gen_bead_warp_hcam.py` / `wga_norm_and_thresh.py` look like Python ports of the .m files. Is any MATLAB still run today? Is the bead warp (gen_bead_warp_and_chrom_align) the step that replaced it? (`image_chrom_align_hcam.py` is MATLAB code saved as .py and is not imported anywhere.)
5. Paths are built with `"\\"` in several scripts (Windows-only). OK to switch to `os.path.join` so it runs on Mac/Linux too? (Done on 2026-11-30 for the XY alignment scripts, see below. z_alignment.py still uses them.)

6. The `gui/ui/*.ui` Designer files are older than the `gui/*_ui.py` files the app runs (frame box maximums, colors, a removed label). OK to update the .ui files to match, so future Designer edits do not undo those changes?

## Phase 2: PyQt6 port (done 2026-11-23)

Status: **app runs on PyQt6 6.12.1 with PyQt5 uninstalled. 11 of 11 tests pass**, also in a fresh venv built only from the new requirements.txt.

### How it was ported

- `tools/pyqt5_to_6.py` rewrites scoped enums by asking PyQt6 which nested enum holds each name (no hand-written table), moves QAction to QtGui, `exec_()` -> `exec()`. It prints every rewrite. 172 rewrites across 10 files.
- The `gui/*_ui.py` files were ported directly, not regenerated, because the `.ui` sources are stale (see question 6). Regenerating would have reset the frame boxes to Qt's default maximum of 99.
- `qtmodern` (PyQt5 only) replaced by `gui/dark_theme.py`: Fusion style with a dark palette, same look, no dependency.
- requirements.txt rewritten: 14 packages the code actually imports, pinned to tested versions (was 110 pins for Python 3.6, most unused, pandas never imported).

### PyQt6 breakages fixed by hand

| File | Problem | Fix |
|------|---------|-----|
| main.py | `RenderHint.A + RenderHint.B`: PyQt6 enums cannot be added | `\|` |
| gui/qtRangeSlider.py | `Qt.gray` etc.: lowercase color enums | `Qt.GlobalColor.gray` (converter widened) |
| gui/qtRangeSlider.py | `event.x()`/`event.y()` removed. **Any click on the contrast slider would crash the app** | `event.position().x()` |
| gui/*_dlg.py | `QFileDialog.Options()` removed | `QFileDialog.Option(0)` |

### Bugs in the original code (also present on PyQt5)

| File | Problem | Fix |
|------|---------|-----|
| main.py dropEvent | Path taken as `text()[8:]`, only valid on Windows. On Mac it dropped the leading `/` | `QUrl.toLocalFile()` |
| main.py open_input_parameters_dlg | "Set Test Parameters" dialog was a local variable, garbage collected on return, so it closed instantly. **Confirmed on the original PyQt5 code: 0 dialogs open after the click** | Keep a reference on the window |
| gui/advanced_settings_dlg.py, gui/frame_range_dlg.py | Config path hardcoded to `C:\Users\Vatsal\QT_Projects\...`. Both dialogs crashed on any other PC | Path relative to the repo |
| 6 files | `yaml.load(f)` needs a Loader in PyYAML 6 | `yaml.safe_load(f)` |

### Tests added (`tests/test_interaction.py`)

Mouse move/press/release on the movie, wheel zoom, contrast slider drag, drop path on this OS, Set Test Parameters stays open, Frame Range dialog opens, all 3 dialogs build.

Correction (Phase B): the Phase 2 slider test pressed in the middle of the slider, so it never moved a handle and could not catch the slider crash found later. It now drags the min handle and checks the value changed.

7. "Delete existing files?" in Run Analysis never deleted anything (the code was commented out). It is now "Existing results found: Continue or Cancel" and nothing is deleted. Should it ever delete old results, or is resume-and-keep right?
8. XY and Z alignment need conventional images (`Conv_*.dax`), flat-field images (`FFC_*.dax`), bead movies and Fiji. Could the test data set include one small experiment with all of these, so alignment can be ported and tested?

## Phase A: make the pipeline work (2026-11-23)

### Simulated experiment with known answers
`tools/make_test_experiment.py` writes movies in the lab layout (`acquisition/647storm_00.dax`, `Regbead_000_00.dax`, `XMLs/`) using the lab's XMLs and sCMOS calibration, with known emitter positions. `tools/accuracy.py` matches fits to the truth.

| Run | Recall | False positives | Median error |
|-----|--------|-----------------|--------------|
| 647, full 896x896 lab calibration, frames 0-50 | 98.5% | 1 of 3256 | 5.0 nm |
| 647, 256x256 crop (CI size) | 98.4% | 3 of 3155 | 4.8 nm |
| 750, 256x256 crop, all 105 frames | 98.6% | 0 of 6314 | 5.2 nm |

3000 photons, 155 nm pixels, sigma 1.12 px, 20 photons/px background. The theoretical best precision for these settings is roughly 3 to 5 nm, so ~5 nm is in range, not suspiciously good.

### Bugs fixed in Test Fit and batch fitting

| File | Problem | Fix |
|------|---------|-----|
| fitting_parameters_evaluation.py | Windows `"\\"` paths, `C:/Program Files/Python36/...` script paths, bare `python` | `os.path.join`, scripts from the installed storm_analysis, `sys.executable` |
| fitting_parameters_evaluation.py | Movie index -1 ("all movies") matched nothing: glob had a literal `{}` | Fixed |
| fitting_parameters_evaluation.py | Index 1 also matched movies 11, 21, ... | Match the exact trailing number |
| fitting_parameters_evaluation.py | **Re-running Test Fit kept the old result.** storm-analysis resumes an existing output file. Measured: threshold raised to 100000, re-run still reported 7035 localizations (fixed: 0) | Stage a fresh result under `acquisition/test_fits/`; leave batch outputs and previous test results intact on failed fits |
| fitting_parameters_evaluation.py | "Already fitted" check looked for `.bin` files that are never written to `bins/` | Removed |
| scmos_batch_fitting.py | Command list built outside the channel loop, run inside it: earlier channels relaunched for every later channel | One batch, each movie once (tested) |
| both | storm-analysis `batchRun` ignores exit codes: a crashed fit looked like success | `pipeline_utils.run_jobs` checks exit codes, supports cancel |
| XY_alignment.py (not fixed) | On Mac the `"\\"` paths create folders literally named `exp\acquisition\distcorr\` | Waiting for real data, see question 8 |

## Phase B: UI (2026-11-23)

- Jobs run in a background thread: progress bar, live log, Cancel. The window used to freeze for the whole run.
- Test Fit opens the fitted movie with its localizations.
- Layout: viewer out of the floating MDI subwindow; left panel in numbered steps; tooltips on every control; Help menu; status bar.
- Shift+drag box: zoom to it and set contrast from it. Auto Contrast (A), Reset Zoom (R).
- Dialogs edit the experiment's `XMLs/` (what Test Fit reads), not the placeholder paths in `configs/XMLs.yml`.

### More bugs found while building the UI

| Where | Problem | Fix |
|------|---------|-----|
| main.py handleRangeChange | **Dragging the contrast slider crashed the app under PyQt6** (float into QSpinBox.setValue; PyQt5 rounded silently) | `int(round())` |
| gui/qtRangeSlider.py | Dragging min past max moved the handle but not the value: min > max (original) | Keep them ordered |
| main.py | Contrast slider spanned 0-65535, ~150 counts per pixel; typical data used the bottom few pixels | Range fitted to the loaded movie |
| main.py MovieView.mouseMoveEvent | **Drag-to-pan never worked**: base class never called. Confirmed on the original PyQt5 code | Call the base class |
| main.py | Opening a movie jumped to the last frame (spin box max clamp fired valueChanged) | Block signals while resetting |
| gui/advanced_settings_dlg.py | Loading an XML passed floats to integer frame boxes: crash under PyQt6 | `int(float())` |
| gui/advanced_settings_dlg.py, frame_range_dlg.py | Edited `configs/XMLs.yml` placeholder paths, not the experiment's XMLs | Use the experiment's `XMLs/` |
| gui/frame_range_dlg.py | Stopped at the first missing channel after writing earlier ones; showed defaults, not file values | Write all present, report missing; prefill |
| main.py open_frame_range_dlg | `show()` after `exec()`: dialog reopened after OK/Cancel | Removed |
| main.py | "Delete existing files?" deleted nothing | Honest Continue/Cancel prompt |
| main.py | Error dialogs had their heading only in the title, which macOS hides | Heading in the text |
| main.py | Parallel jobs defaulted to 0; frame box showed "1.00"; capture.png saved to the launch folder; closing during a job | Fixed |
| tests | Tests wrote into the real user's settings (contrast, folder, window position) | Settings redirected to a temp folder in tests |

## Phase C: testing

- **41 tests** (`pytest tests`, about a minute): smoke, interaction, pipeline accuracy, UI jobs/cancel/errors, dialogs.
- Every bug fix that could be tested has a test; the Test Fit re-run test was checked to fail with the fix turned off.
- Real macOS window (Cocoa, Retina) checked by screenshot.
- A Linux/macOS/Windows workflow is prepared locally; upload is blocked by missing `workflow` scope.
- `MANUAL_TEST.md`: 10 minute hands-on checklist.

## Still to do

- XY and Z alignment (question 8), Fiji path and memory into configs/.
- Replace bare imports with package imports (tests no longer need run_dev.sh; the app still does).
- Sync the `.ui` files (question 6). "MS Shell Dlg 2" font warning from the dialog .ui stylesheets.

## Alignment input check

XY alignment checks `acquisition/` for conventional `Conv_*.dax` and flat-field
`FFC_*.dax` movies before calling legacy processing. If either is absent, the
error lists the exact directory and missing patterns without creating output
folders. This checks presence only; it does not validate frames, calibration,
Fiji macros, or XY/Z output. Two regression cases failed before the fix and
passed afterward; the full macOS suite passed 43 tests.

For the next alignment run, request one small complete lab experiment with
conventional, flat-field, STORM and registration bead movies, their `.inf`
sidecars, the matching `XMLs/` and calibration, and a reference aligned result
if available. Use a disposable working copy for validation.

## Standard launch

Run `python main.py` with the virtual environment active. The app and tests no longer need custom `PYTHONPATH` entries for the lab scripts or storm-analysis. The startup test opens the main window from an unrelated working directory in a fresh process.

## Review safeguards

- The demo generator refuses a nonempty destination before writing any files.
- Batch Fit snapshots XML and referenced inputs and writes only results from the selected run. It publishes a new result directory after fitting, conversion, and rendering finish. Cancellation or failure before publication does not touch earlier runs.
- The settings dialogs only save fields that changed. They stage edits before replacing XML files and disable the settings entry points during fitting.
- Batch Fit replaces Full Analysis in the GUI. Legacy alignment scripts remain unverified and are not called by the application. Verify both alignment channels and update the Fiji launcher and wait handling before re-enabling alignment.
- Fit only with trusted XML and calibration files; the inherited calibration loader is not a sandbox.

## XY alignment on real data

Ran `xy_align` end to end on a disposable APFS clone of the lab test set
(`~/storm-data/xy-work`, 2 sections, 896x896 sCMOS, lab `stormtiffs/` for all four
channels, alignment channel 561). No MATLAB or Fiji. Bead fits: all 32 `Regbead_*`
movies x 5 bead XMLs with `fit_cmd`/`run_jobs` (6 processes, 96 s). XY alignment
took 2.5 to 4 minutes; peak RSS 10 GB, macOS "peak memory footprint" 22.7 GB.

Run: `python -m analysis_scripts.XY_alignment EXPERIMENT 561`, then
`python -m analysis_scripts.bead_warp_check EXPERIMENT` for held-out bead residuals.
The GUI still does not offer alignment.

### What changed

| Where | Problem | Fix |
|------|---------|-----|
| XY_alignment, bead_processing, combined_matlab_conversion | Paths joined with Windows `\\`; on macOS this made files named `analysis\individual_sections\...` | `os.path.join` |
| XY_alignment | Fiji macro `storm_save_out.py` at a hardcoded `C:\Users\Vatsal\Fiji.app` | Python `storm_export.storm_save_out`: ImageJ 16-bit conversion, Enhance Contrast saturated=0.3 (0.15% each end, exact 16-bit histogram), Apply LUT; same output names `for_matlab/<ch>storm_NNN.tiff` |
| macro / XY_alignment | Macro opened `storm_NN` (2 digits); real data is `storm_000`. Conv tifs were looked up with `%03d` | STORM tiffs found by 3 digits, then 2, then any padding; sections come from the `Conv_NNN.dax` names |
| XY_alignment | `unalinged` typo for 488 | Fixed |
| bead_processing | FFC frames hardcoded 9/4/1 instead of config; frame 9 is a dark frame in this data | `frame_561/647/750` from the config |
| bead_processing | `VisFFC_*.dax` glob matched nothing, so FFC scaling used the Conv percentiles | `FFC_*.dax`, as XY_alignment already did |
| bead_processing, XY_alignment | Assumed exactly 9 FFC movies; `647ffc_` lowercase only worked on case-insensitive disks | FFC numbers from the files; `647FFC_` |
| all | Pillow 13 rejects `Image.fromarray(uint16, 'I;16')` | Mode argument dropped (same result) |
| combined_matlab_conversion | **Conv images were warped transposed**, swapping x and y of the bead transform (bead x is the image column; MATLAB and the STORM path were right). On this data that misplaced conv 561 by about 64 nm, 488 by 85 nm, 750 by 23 nm | Warp untransposed; regression test fails on the old code by 11 px (170 nm) |
| combined_matlab_conversion | Red (647) channel of `storm_merged` used the float 0 to 1 image cast to uint8, so it was almost black | Use the drift corrected 647 image, as MATLAB did |
| combined_matlab_conversion | Bead fit lists were indexed together but globbed unsorted; `unaligned/conv_<ch>` image never written | Sorted, error if lists differ; write it as MATLAB did |
| combined_matlab_conversion | Two sections of 8960x8960 float images stayed in memory | Free per section; save final transforms to `bead_registration/bead_warp_tforms.npz`; log STORM drift |

### Results

Warp built from Regbead_1 (16 movies), checked on Regbead_2 (16 movies, a field about
1 mm away), matched with the lab's `corr_mols` at a 155 nm radius. Distances between
matched bead localizations:

| Pair | Matched (Regbead_2) | Before median / 90% | After median / 90% |
|------|------|------|------|
| 750 -> 647 | 16534 | 42 / 76 nm | 8.5 / 32 nm |
| 561 -> 647 | 9166 | 66 / 103 nm | 9.0 / 22 nm |
| 488 -> 647 | 9164 | 85 / 129 nm | 13.0 / 47 nm |

The lab's own printout ("90% of beads aligned to 12.6 / 12.8 / 13.6 nm", 12422 / 8270
/ 6912 beads) is on the training beads with a 15.5 nm match radius, so it cannot exceed
15.5 nm; use the held-out numbers. The transforms are close to pure shifts with a small
scale (750: 1.0008, 561: 0.9988, 488: 0.9985).

STORM to conv drift found by `dftregistration`: 0.5 to 1 um per channel. After
alignment, the STORM image and the conv image of the same channel agree within
0.4 to 7.7 px (6 to 119 nm, phase correlation at 62 nm sampling); 5 of 8 within 2 px.
All 16 aligned images and both merges are 8960x8960 uint8 with sane ranges. Previews (on Samarth's Mac only, in
`~/storm-data/xy-work/review/`; rerun `python -m analysis_scripts.XY_alignment EXP 561` to make the outputs again): 647 STORM clusters sit on their conv 647 spots; the
4-colour merges show cell bodies (561), a vessel and fibres (488) and dense puncta
(647/750) with no edge bands or wraparound.

Tests: `tests/test_xy_alignment_port.py` (15 tests, about 1 s): name handling, the
ImageJ contrast steps, `storm_save_out`, `xy_align` on a tiny synthetic experiment in a
folder with spaces (2 and 3 digit names), and a synthetic bead warp check.

### Not verified

- `storm_save_out` follows the ImageJ 1.54 source; not compared with a real Fiji run.
  Older ImageJ used a 256 bin histogram: on this 647 image it would not stretch at all
  (upper limit 0.65 vs a bin width of 0.68), so results depend on the lab's Fiji version.
- No lab reference output to compare against. Conv channels carry different labels, so
  conv to conv alignment can only be judged through the beads.
- 488 as alignment channel was not run. The Python code only changes folder names; the
  MATLAB 488 variant also skipped the 488 STORM image and used `dftregistration`
  upsampling 100.

### Questions for Dr. Speer (XY alignment)

X1. Frames: Conv/FFC movies are 4 blocks of 3 frames with the first frame of each block
   dark, so frames 1/4/7/10 (config) look right. In FFC_0, frame 7 (561) is about 3x
   dimmer than frame 8. Should FFC use the second frame of each block? Is the order
   750, 647, 561, 488?
X2. Which channel is the conv-only alignment channel (561 or 488)? MATLAB skipped STORM
   for it, but this data set has STORM images for all four channels.
X3. Did the Fiji step do anything besides contrast, and which Fiji version did the lab use?
X4. The 750 conv frame saturates (99.999th percentile = 65535). Expected?
X5. `storm_merged/*.tif` is saved as RGBA with 561 as the alpha channel, so most viewers
   show it as transparent. Should the merge be RGB, or written another way?

## Fitting on real data (2026-11-30)

Data: Dr. Speer's STORM_test_data_set from UMD Box. On the Mac: all sidecars, XMLs, stormtiffs, the bead, Conv and FFC movies, and 647storm_000.dax (6000 frames, 896 x 896). The other 7 STORM movies (about 81 GB) were not downloaded.

- Movie discovery already handled the lab's 3-digit names (647storm_000.dax). Added `test_three_digit_lab_names` and changed the help text examples to 3 digits.
- Test Fit, 647storm_000, frames 350 to 450 with the lab's 647.xml and calib_896x896.npy: 7,930 tracks in 24 s.
- Batch Fit, 647 only, 8 jobs: 1 STORM fit and 160 bead fits in 12 min. 560,977 localizations, 192,475 tracks.
- `tools/compare_render.py` compares our render with the lab's `stormtiffs/647storm_000_mlist.tiff` (same renderer, scale 10, sigma 0.5): shift 0.0 px, Pearson 0.979 at 15.5 nm pixels and 0.993 at camera pixels. Side by side, the same structures appear in the same places.
- Difference: our image has 1.20x the lab's total intensity (about 192k tracks vs about 160k implied for the lab). 99.9% of the lab's intensity falls where ours is nonzero, so the lab image looks like a subset of ours. Keeping only frames before 4125 matches the count but not better (Pearson 0.950), so it is not a simple frame cutoff. Likely the lab's tiff was made with different settings (threshold, frame range or a later filter) than the 647.xml in this folder. Question F1 below.

### Questions for Dr. Speer (fitting)

F1. Our 647storm_000 render has about 20% more localizations than the lab's stormtiff, with the same structures. Was the lab's image made with this exact 647.xml (threshold 24, frames 350 to 6000), or with other settings or a filter afterward?

## Review cleanup (2026-11-30)

Two independent reviews of the real-data commit (alignment math, and repo/tests in a clean checkout) found no blocking issues. Small fixes from their notes:

- `tools/compare_render.py`: works on renders smaller than 1024 px, stops with a clear message on an all-zero image, finds the brightest crop anywhere in the image (the old search skipped the last 768 px), `--scale` and `--pixel-nm` options, and the shift is labelled as the correction that moves ours onto the lab image. Real 647 numbers are unchanged (shift 0, Pearson 0.979 / 0.993, ratio 1.20).
- `bead_warp_check.py`: movie names are parsed with a regex, so 3-digit bead numbers (Regbead_2_000) work. Real numbers are unchanged (8.55 / 8.97 / 12.98 nm).
- `combined_matlab_conversion.py`: the old `sys.exit()` (which ended the program with status 0) is now a clear error, and images are clipped to 0..1 before the uint8 cast so small negative values cannot wrap to 255.
- Removed unused imports. New `tests/test_validation_tools.py` (3 tests).
- Test counts above (11, 41, 43) are history. Current total: see the end of this section.

Not changed yet, needed before alignment goes back in the GUI: `xy_align` expects channel names like `647storm_` (a bare `647` silently falls back to the conv image), the second stage assumes sections numbered from 0 with no gaps, and cached `for_matlab` and FFC images are reused on a rerun without a warning.
