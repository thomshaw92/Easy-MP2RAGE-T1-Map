#!/usr/bin/env python3
"""
gen_cli_golden.py -- run the Python pipeline (mp2rage_t1.pipeline.run) on the phantom without
INV2, with the fallback and with a B1 map that is extended, and keep the files it writes.

crates/mp2rage-cli/tests/pipeline_parity.rs compares the Rust pipeline against these. The
phantom has no BIDS sidecars, so the acquisition values are supplied here.

Run:  python tools/gen_cli_golden.py     (needs numpy, scipy, nibabel)
"""
from __future__ import annotations
import gzip
import os
import shutil
import sys
import tempfile

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, REPO)

from mp2rage_t1 import denoise as D            # noqa: E402
from mp2rage_t1 import dicom_io as dio         # noqa: E402
from mp2rage_t1 import pipeline as P           # noqa: E402
import nibabel as nib                          # noqa: E402

PHA = os.path.join(HERE, 'phantom')
OUT = os.path.join(HERE, 'golden', 'cli')

INV_EFF = 0.96
MP = dict(B0=7.0, TR=4.3, TIs=(0.840, 2.370), FlipDegrees=(5.0, 6.0), NZslices=(64, 128),
          TRFLASH=0.007, inv_eff=INV_EFF)
SA = dict(TR=2.4, TRFLASH=0.005, TIs=(0.150, 1.500), FlipDegrees=(6.0, 6.0),
          NZslices=(24, 24), averageT1=1.5)

# Each case is one run with UNI and optional INV2. A stated SA2RAGE flip angle of 12 degrees and a
# tfl reference angle of 40 degrees overestimate B1 enough that some brain voxels do not
# converge, which the fallback then fills.
FA12 = dict(SA, FlipDegrees=(12.0, 12.0))
CASES = {
    'sa2rage-no-inv2': dict(sa2rage=SA, no_inv2=True),
    'sa2rage-no-inv2-fa12-fallback': dict(sa2rage=FA12, no_inv2=True, fallback_uncorrected=True),
    'tfl-no-inv2': dict(no_inv2=True),
    'tfl-no-inv2-reference-40-fallback': dict(b1_ref_angle=40.0, no_inv2=True, fallback_uncorrected=True),
    'tfl-rank-deficient': dict(plane_input=True, extend_fov=True),
    'tfl-clamp-extended': dict(clamp_input=True, extend_fov=True),
}


# pipeline.run's output path -> the command line's file name
FILES = {
    't1map/phantom_T1map.nii.gz': 'T1map.nii.gz',
    'b1map/phantom_B1map.nii.gz': 'B1map.nii.gz',
    't1map/derivative_files/phantom_T1map_uncorrected.nii.gz': 'T1map_uncorrected.nii.gz',
    't1map/derivative_files/phantom_UNI_b1corrected.nii.gz': 'UNI_b1corrected.nii.gz',
}


def record(klass, name):
    return dict(path=os.path.join(PHA, name), kind='nifti', meta={}, asc={}, klass=klass,
                ti=0.0, fa=0.0, series=0, desc=klass)


def run_case(name, case):
    inputs = [record('uni', 'phantom_UNI.nii.gz')]
    if not case.get('no_inv2'):
        inputs.append(record('inv2', 'phantom_INV2.nii.gz'))
    if 'sa2rage' in case:
        inputs.append(record('sa2rage', 'phantom_SA2RAGE.nii.gz'))
    dio.survey = lambda _paths: inputs
    dio.detect_b0 = lambda _by, _override=None: MP['B0']
    dio.subject_label = lambda _rec: 'phantom'
    dio.build_mp2rage_params = lambda *_a, **_k: dict(MP, TRFLASH_from='--trflash', NZslices_from='--mp2rage-nz')
    dio.build_sa2rage_params = lambda *_a, **_k: dict(case.get('sa2rage', SA), assumed=[])
    work = tempfile.mkdtemp(prefix='easy-mp2rage-golden-')
    try:
        P.run([], work, inv_eff=INV_EFF,
              b1_map=None if 'sa2rage' in case else (os.path.join(OUT, 'inputs', 'clamp_B1map_tfl.nii.gz')
                       if case.get('clamp_input') else
                       os.path.join(OUT, 'inputs', 'plane_B1map_tfl.nii.gz') if case.get('plane_input') else
                       os.path.join(PHA, 'phantom_B1map_tfl.nii.gz')),
              b1_map_type='tfl', b1_ref_angle=case.get('b1_ref_angle', 80.0),
              fallback_uncorrected=case.get('fallback_uncorrected', False),
              extend_fov=case.get('extend_fov', False), work_dir=work, log=lambda _m: None)
        destination = os.path.join(OUT, name)
        os.makedirs(destination, exist_ok=True)
        for source, target in FILES.items():
            if 'sa2rage' in case and target == 'B1map.nii.gz':
                target = 'B1map_from_SA2RAGE.nii.gz'
            write_gz(nib.load(os.path.join(work, source)), os.path.join(destination, target))
    finally:
        shutil.rmtree(work)


def write_gz(image, path):
    # A fixed gzip header (no name, no mtime) keeps reruns byte-identical.
    data = image.to_bytes()
    with open(path, 'wb') as raw, gzip.GzipFile(filename='', mode='wb', fileobj=raw, mtime=0) as out:
        out.write(data)


def main():
    if os.path.isdir(OUT):
        shutil.rmtree(OUT)
    os.makedirs(OUT)
    # Narrow measured slab with a linear field. Extrapolation across the brain
    # reaches BOTH default bounds after smoothing and resampling.
    affine = nib.load(os.path.join(PHA, 'phantom_UNI.nii.gz')).affine.copy()
    affine[0, 3] = -4.0
    x = np.arange(5) * 2.0 - 4.0
    field = np.broadcast_to(800.0 * (1.0 + 0.1 * x[:, None, None]), (5, 20, 18)).copy()
    os.makedirs(os.path.join(OUT, 'inputs'))
    write_gz(nib.Nifti1Image(field, affine), os.path.join(OUT, 'inputs', 'clamp_B1map_tfl.nii.gz'))
    affine[0, 3] = 0.0
    y = np.arange(20) * 2.0 - 20.0
    plane = np.broadcast_to(800.0 * (1.0 + 0.005 * y[None, :, None]), (1, 20, 18)).copy()
    write_gz(nib.Nifti1Image(plane, affine), os.path.join(OUT, 'inputs', 'plane_B1map_tfl.nii.gz'))
    # Independent component goldens for minimum-norm rank-deficient fitting
    # and the even-sized median fallback. Includes measured out-of-range values.
    component_dir = os.path.join(OUT, 'b1fill')
    os.makedirs(component_dir)
    for name in ('rank-deficient', 'sparse'):
        field = np.full((10, 10, 10), np.nan)
        mask = np.ones(field.shape, dtype=bool)
        if name == 'rank-deficient':
            yy, zz = np.meshgrid(np.arange(10), np.arange(10), indexing='ij')
            field[5] = 0.9 + 0.01 * yy + 0.02 * zz
        else:
            field[5, 5, 5], field[5, 5, 6] = 0.8, 1.2
        field[0, 0, 0], field[0, 0, 1] = 0.2, 1.9
        out = D.extend_b1_fov(field, mask)
        assert np.isfinite(out).all()
        if name == 'sparse':
            assert out[1, 1, 1] == 1.0
        for suffix, value in [('field', field), ('mask', mask), ('expected', out)]:
            np.save(os.path.join(component_dir, f'{name}-{suffix}.npy'), value)
    for name, case in CASES.items():
        run_case(name, case)
        if name == 'tfl-clamp-extended':
            values = nib.load(os.path.join(OUT, name, 'B1map.nii.gz')).get_fdata()
            # The exported map is float32. Exact boundary counts prove the
            # independent pipeline reached the clamp, not merely the fill path.
            assert np.count_nonzero(values == np.float32(0.35)) > 0
            assert np.count_nonzero(values == np.float32(1.7)) > 0
        print(f'  cli/{name}')


if __name__ == '__main__':
    main()
