
import glob
import os
import sys
from PIL import Image, ImageFilter, ImageOps
import storm_analysis.sa_library.datareader as daxspereader
import numpy
import subprocess
from scipy import misc, ndimage
import re
import storm_analysis.sa_library.arraytoimage as arraytoimage
import storm_analysis.sa_library.i3togrid as i3togrid
import math
import time
import subprocess
import yaml 

from .bead_processing import * 
from .combined_matlab_conversion import * 

from pathlib import Path
from .pipeline_utils import PipelineError
from .storm_export import conv_sections, section_index, storm_save_out


# Notes on the cross-platform port (see PORTING_LOG.md, "XY alignment on real data"):
# - Paths were built by joining Windows "\\" strings; on macOS/Linux that made
#   folders literally named "analysis\individual_sections\...". All paths now
#   use os.path.join.
# - Section numbers come from the Conv_NNN.dax names, so 2-digit and 3-digit
#   names both work, and the conv tif names written to rawimages/ are looked up
#   by the same stem instead of being rebuilt with '%03d'.
# - The Fiji macro storm_save_out.py (hardcoded Fiji path) is replaced by the
#   Python function storm_export.storm_save_out, which does the same 16-bit,
#   Enhance Contrast saturated=0.3, Apply LUT steps.
# - Pillow 13 refuses Image.fromarray(uint16_array, 'I;16'); the mode argument
#   is dropped (a uint16 array becomes 'I;16' automatically).
# Everything else (frames, percentiles, flat-field correction, 8-bit outputs)
# is unchanged from the lab code.


def _ffc_ids(acq_folder):
    """FFC movie numbers present (the lab code assumed FFC_0..FFC_8, range(9))."""
    return sorted(section_index(f) for f in glob.glob(os.path.join(acq_folder, "FFC_*.dax")))


def _blurred_ffc(acq_folder, prefix, ffc_ids, shape):
    """Average the 8-bit FFC tifs written by bead_processing and blur them.

    Same arithmetic as the lab code's five copies of this loop (which
    recomputed the average and blur after every image; only the last result
    was used).
    """
    for n, i in enumerate(ffc_ids):
        im = Image.open(os.path.join(acq_folder, prefix + str(i) + '.tif'))
        imnp = numpy.reshape(numpy.array(im), shape)
        imstack = imnp if n == 0 else numpy.concatenate((imstack, imnp), axis=2)
    avgim = numpy.average(imstack, axis=2)
    pilimage = Image.fromarray(avgim)
    ffcnp = ndimage.gaussian_filter(pilimage, 60)
    ffcnp[ffcnp == 0] = 1
    return ffcnp, numpy.mean(ffcnp)


def _flat_field_correct(source, ffcnp, ffcmean, target):
    """8-bit conv image * mean(ffc) / ffc, saved as 8-bit (lab code arithmetic)."""
    im = Image.open(source)
    im = im.convert('L')
    imnp = numpy.array(im) * ffcmean
    corr = numpy.array(imnp / ffcnp)
    pilimage = Image.fromarray(corr)
    pilimage = pilimage.convert('L')
    pilimage.save(target)


def xy_align(expfolder, selected_channels, alignment_channel):
    # Check required raw inputs before legacy code creates any output paths.
    acquisition = Path(expfolder) / "acquisition"
    required = {"Conv_*.dax": "conventional movies", "FFC_*.dax": "flat-field movies"}
    missing = [f"{description} ({pattern})" for pattern, description in required.items()
               if not any(path.is_file() for path in acquisition.glob(pattern))]
    if missing:
        raise PipelineError(f"Missing XY alignment inputs in {acquisition}: " + "; ".join(missing))

    # Assert that alignment channels == 488 or 561
    assert alignment_channel in [488, 561]
    
    # Read in parameters from yaml file 
    with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'configs', 'bead_analysis_params.yml')) as f:
            config = yaml.safe_load(f)

    shape = (config['shape_h'], config['shape_w'], 1)
    scaled_shape = (config['shape_h'] * config['scale'], 
                    config['shape_w'] * config['scale'])

    frame_750 = config['frame_750']
    frame_647 = config['frame_647']
    frame_561 = config['frame_561']
    frame_488 = config['frame_488']

    # where are your data? (trailing separator kept for the legacy helpers)
    expfolder = os.path.join(os.path.normpath(expfolder), "")

    print(expfolder)
    assert run_bead_processing(expfolder) == 'success'  
        
    # set folder paths
    acq_folder = os.path.join(expfolder, "acquisition")
    bin_folder = os.path.join(acq_folder, "bins")
    conv_folder = acq_folder
    storm_folder = os.path.join(expfolder, "stormtiffs")

    # assign folder paths
    s_analysisfolder = os.path.join(expfolder, "analysis")
    ISanalysisfolder = os.path.join(s_analysisfolder, "individual_sections")
    unaligned = os.path.join(s_analysisfolder, "unaligned")

    # build analysis folder ('unalinged' typo for the 488 case fixed)
    for folder in ("conv_merged", "storm_merged", "conv_%d" % alignment_channel, "conv_561_488"):
        os.makedirs(os.path.join(unaligned, folder), exist_ok=True)

    # build individual section folders, one per Conv_NNN.dax
    sections = conv_sections(conv_folder)
    def section_dir(index, *parts):
        return os.path.join(ISanalysisfolder, "%04d" % index, *parts)
    for index, stem in sections:
        os.makedirs(section_dir(index, "rawimages", "for_matlab"), exist_ok=True)
        os.makedirs(section_dir(index, "aligned"), exist_ok=True)

    # determine 99th percentile of intensity values for pixels in conventional images

    # find all the Visconv movies
    Visconv_files = glob.glob(os.path.join(acq_folder, 'Conv_*.dax'))
    if len(Visconv_files)>0:
            cnt = 0
    # pad matrices
            aperc_v488 = [0]*len(Visconv_files)
            aperc_v561 = [0]*len(Visconv_files)
            aperc_v647 = [0]*len(Visconv_files)
            for file in Visconv_files:
                # read 647 image intensities and load to matrix
                dax_file = daxspereader.inferReader(file)
                image = dax_file.loadAFrame(frame_647).astype(numpy.uint16)
                aperc_v647[cnt] = numpy.percentile(image, 99.999)
                # read 561 image intensities and load to matrix
                image = dax_file.loadAFrame(frame_561).astype(numpy.uint16)
                aperc_v561[cnt] = numpy.percentile(image, 99.999)
                # read 488 image intensities and load to matrix
                image = dax_file.loadAFrame(frame_488).astype(numpy.uint16)
                aperc_v488[cnt] = numpy.percentile(image, 99.999)
               
                cnt = cnt+1
                
    # find all the IRconv movies
    IRconv_files = glob.glob(os.path.join(acq_folder, 'Conv_*.dax'))
    if len(IRconv_files)>0:
            cnt = 0
            # pad matrices
            aperc_IR750 = [0]*len(IRconv_files)
            aperc_IR647 = [0]*len(IRconv_files)
            for file in IRconv_files:
                # read 750 image intensities and load to matrix
                dax_file = daxspereader.inferReader(file)
                image = dax_file.loadAFrame(frame_750).astype(numpy.uint16)
                aperc_IR750[cnt] = numpy.percentile(image, 99.999)
                # read 647 image intensities and load to matrix
                image = dax_file.loadAFrame(frame_647).astype(numpy.uint16)
                aperc_IR647[cnt] = numpy.percentile(image, 99.999)
                
                cnt = cnt+1

    # compute the mean 99th percentile for all images, convert to 8 bit depth, and save in a list          
    rel_conv_ints = [0]*5
    rel_conv_ints[0] =  numpy.mean(aperc_v488)/256
    rel_conv_ints[1] =  numpy.mean(aperc_v561)/256
    rel_conv_ints[2] =  numpy.mean(aperc_v647)/256
    rel_conv_ints[3] =  numpy.mean(aperc_IR647)/256
    rel_conv_ints[4] =  numpy.mean(aperc_IR750)/256
    print (rel_conv_ints,"are the relative conventional intensities")

    # determine the 99th percentile of intensity values for all pixels in the ffc images

    # find all the VisFFC movies
    VisFFC_files = glob.glob(os.path.join(acq_folder, 'FFC_*.dax'))
    if len(VisFFC_files)>0:
            cnt = 0
    # pad matrices
            aperc_v488 = [0]*len(VisFFC_files)
            aperc_v561 = [0]*len(VisFFC_files)
            aperc_v647 = [0]*len(VisFFC_files)
            for file in VisFFC_files:
    # read 647 image intensities and load to matrix
                dax_file = daxspereader.DaxReader(file)
                image = dax_file.loadAFrame(frame_647).astype(numpy.uint16) # FRAME 39 
                aperc_v647[cnt] = numpy.percentile(image, 99.95)
    # read 561 image intensities and load to matrix
                image = dax_file.loadAFrame(frame_561).astype(numpy.uint16) # FRAME 59
                aperc_v561[cnt] = numpy.percentile(image, 99.95)
    # read 488 image intensities and load to matrix
                image = dax_file.loadAFrame(frame_488).astype(numpy.uint16) # FRAME 79
                aperc_v488[cnt] = numpy.percentile(image, 99.95)

                cnt = cnt+1

    # find all the IRFFC movies
    IRFFC_files = glob.glob(os.path.join(acq_folder, 'FFC_*.dax'))
    if len(IRFFC_files)>0:
            cnt = 0
    # pad matrices
            aperc_IR750 = [0]*len(IRFFC_files)
            aperc_IR647 = [0]*len(IRFFC_files)
            for file in IRFFC_files:
    # read 750 image intensities and load to matrix (adjusted to exclude small fraction of saturated pixels)
                dax_file = daxspereader.DaxReader(file)
                image = dax_file.loadAFrame(frame_750).astype(numpy.uint16)
                aperc_IR750[cnt] = numpy.percentile(image, 99.95)
                # read 647 image intensities and load to matrix (adjusted to exclude small fraction of saturated pixels)
                image = dax_file.loadAFrame(frame_647).astype(numpy.uint16) # FRAME 39
                aperc_IR647[cnt] = numpy.percentile(image, 99.95)

                cnt = cnt+1

    # compute the mean 99th percentile for all images and save in a list 
    rel_ffc_ints = [0]*5
    rel_ffc_ints[0] =  numpy.mean(aperc_v488)/256
    rel_ffc_ints[1] =  numpy.mean(aperc_v561)/256
    rel_ffc_ints[2] =  numpy.mean(aperc_v647)/256
    rel_ffc_ints[3] =  numpy.mean(aperc_IR647)/256
    rel_ffc_ints[4] =  numpy.mean(aperc_IR750)/256
    print (rel_ffc_ints,"are the relative FFC intensities")


    # find conventional images and save out for warping
    # (Visconv 488/561/647 and IRconv 647/750 come from the same Conv_NNN.dax;
    # the lab code wrote rawimages/647Conv_NNN.tif twice, first with the Vis
    # and then with the IR scaling. Both scalings are equal here because both
    # use the same Conv movies and frame_647.)
    channel_frames = [("488", frame_488, rel_conv_ints[0]),
                      ("561", frame_561, rel_conv_ints[1]),
                      ("647", frame_647, rel_conv_ints[2]),
                      ("647", frame_647, rel_conv_ints[3]),
                      ("750", frame_750, rel_conv_ints[4])]
    for index, stem in sections:
        file = os.path.join(conv_folder, stem + ".dax")
        dax_file = daxspereader.inferReader(file)
        print ("saving out conv images for", stem)
        for channel, frame, rel_int in channel_frames:
            image = dax_file.loadAFrame(frame).astype(numpy.uint16)
            # normalize histogram
            image = numpy.floor_divide(image,int(rel_int))
            # generate image and convert to grayscale
            pilimage = Image.fromarray(image)
            pilimage = pilimage.convert('L')
            # save the result
            pilimage.save(section_dir(index, "rawimages", channel + stem + ".tif"))
        dax_file.close()

    ffc_ids = _ffc_ids(acq_folder)
    ffc488np, ffc488mean = _blurred_ffc(acq_folder, '488FFC_', ffc_ids, shape)
    ffc561np, ffc561mean = _blurred_ffc(acq_folder, '561FFC_', ffc_ids, shape)
    ffcVis647np, ffcVis647mean = _blurred_ffc(acq_folder, '647FFC_', ffc_ids, shape)
    # The lab code computed the IR 647 flat field from the same 647FFC_ images.
    ffcIR647np, ffcIR647mean = ffcVis647np, ffcVis647mean
    ffc750np, ffc750mean = _blurred_ffc(acq_folder, '750FFC_', ffc_ids, shape)

    # Output names keep the lab's 3-digit form (488Visconv_000.tif), which is
    # what combined_matlab_conversion reads.
    for index, stem in sections:
        raw = section_dir(index, "rawimages")
        out = section_dir(index, "rawimages", "for_matlab")
        num = "%03d" % index
        _flat_field_correct(os.path.join(raw, "488" + stem + ".tif"), ffc488np, ffc488mean,
                            os.path.join(out, "488Visconv_" + num + ".tif"))
        _flat_field_correct(os.path.join(raw, "561" + stem + ".tif"), ffc561np, ffc561mean,
                            os.path.join(out, "561Visconv_" + num + ".tif"))
        _flat_field_correct(os.path.join(raw, "647" + stem + ".tif"), ffcVis647np, ffcVis647mean,
                            os.path.join(out, "647Visconv_" + num + ".tif"))
        _flat_field_correct(os.path.join(raw, "647" + stem + ".tif"), ffcIR647np, ffcIR647mean,
                            os.path.join(out, "647IRconv_" + num + ".tif"))
        _flat_field_correct(os.path.join(raw, "750" + stem + ".tif"), ffc750np, ffc750mean,
                            os.path.join(out, "750IRconv_" + num + ".tif"))


    # find STORM images and save out for warping
    print ("Saving out STORM images")

    # The lab code built a channel list without the alignment channel and
    # passed it to Fiji, but the macro ignored it and saved all four channels.
    # Here the selected channels are saved (all four when all are selected).
    channels = [c if c.endswith("_") else c + "_" for c in selected_channels]
    print("Channels: ", channels)
    # Replaces: subprocess.check_call('C:\\Users\\Vatsal\\Fiji.app\\ImageJ-win64 -macro storm_save_out.py ...')
    storm_save_out(expfolder, channels, sections=[index for index, _ in sections])

    print('Start chromatic alignment. ')
    assert gen_bead_warp_and_chrom_align(expfolder, alignment_channel) == 'success' 
    print ("Matlab image alignment is finished, XY alignment is done!") 

if __name__ == "__main__":
    exp_folder = sys.argv[1]
    selected_channels = ['647storm_', '561storm_', '488storm_', '750storm_']
    alignment_channel = int(sys.argv[2]) if len(sys.argv) > 2 else 561
    xy_align(exp_folder, selected_channels, alignment_channel)
