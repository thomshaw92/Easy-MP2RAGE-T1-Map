"""The Python pipeline on made-up scans: python tests/test_pipeline.py (or pytest)."""
import json
import os
import sys
import tempfile

import nibabel as nib
import numpy as np
from scipy.ndimage import gaussian_filter

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from mp2rage_t1 import dicom_io, model, pipeline      # noqa: E402

MP = dict(TR=4.3, TIs=(0.84, 2.37), FlipDegrees=(5.0, 6.0), NZslices=(64, 128), TRFLASH=0.007)
SA = dict(TR=2.4, TIs=(0.15, 1.5), FlipDegrees=(6.0, 6.0), NZslices=(24, 24), TRFLASH=0.005)
SHAPE, MIDDLE = (30, 34, 28), (14, 16, 13)
X = np.stack(np.meshgrid(*(4.0 * (np.arange(n) - (n - 1) / 2) for n in SHAPE), indexing='ij'), -1)
HEAD = ((X / [54, 62, 50]) ** 2).sum(-1) < 1


def field(peak):
    """A relative B1 that falls from `peak` in the middle of the head to 0.7."""
    return 0.7 + (peak - 0.7) * np.exp(-(X ** 2).sum(-1) / 45.0 ** 2)


def signals(p, b1, t1, efficiency):
    grid = np.linspace(0.5, 1.5, 501)
    s = np.array([model.mprage_signal(p['TR'], p['TIs'], p['NZslices'], p['TRFLASH'],
                                      b * np.array(p['FlipDegrees']), t1, efficiency(b)) for b in grid])
    return [np.interp(b1, grid, s[:, i]) for i in (0, 1)]


def run(b1, noise=0.0, uni_json={}, **options):
    """The whole pipeline on a head with this B1 and a T1 of 1.5 s, its SA2RAGE pair saved
    as magnitudes. Returns its result, its log and the pair."""
    rng = np.random.default_rng(0)
    i1, i2 = signals(MP, b1, 1.5, lambda b: 0.96)
    uni = np.round(4095 * (i1 * i2 / (i1 ** 2 + i2 ** 2) + 0.5)) * HEAD
    pair = [np.abs(8000 * HEAD * s + noise * rng.normal(size=SHAPE))
            for s in signals(SA, b1, 1.5, lambda b: -np.cos(b * np.pi / 2))]
    iop = dict(ImageOrientationPatientDICOM=[1, 0, 0, 0, 1, 0], MagneticFieldStrength=7)
    inv = dict(ImageType=['ORIGINAL', 'M'], ScanningSequence='GR\\IR')
    files = dict(
        uni=(uni, dict(iop, ImageType=['DERIVED', 'UNI'], RepetitionTime=4.3, **uni_json)),
        inv1=(1000.0 * HEAD, dict(inv, InversionTime=0.84, FlipAngle=5)),
        inv2=(1000.0 * HEAD, dict(inv, InversionTime=2.37, FlipAngle=6)),
        sa=(np.stack(pair, -1), dict(iop, SeriesDescription='sa2rage', FlipAngle=6)))
    log = []
    with tempfile.TemporaryDirectory() as d:
        for name, (data, sidecar) in files.items():
            nib.save(nib.Nifti1Image(data.astype(np.float32), np.diag([4.0, 4, 4, 1])), f'{d}/{name}.nii.gz')
            with open(f'{d}/{name}.json', 'w') as f:
                json.dump(sidecar, f)
        options = dict(dict(mp2rage_nz=(64, 128), sa2rage_nz=(24, 24)), **options)
        res = pipeline.run([f'{d}/{n}.nii.gz' for n in files], d + '/out', log=log.append, **options)
    return res, '\n'.join(log), pair


def test_sign_is_put_back():
    fixed, log, _ = run(field(1.3))
    as_saved, log0, _ = run(field(1.3), sa2rage_keep_sign=True)
    n = fixed['params']['sa2rage']['sign_restored_voxels']
    print(f"  B1 of 1.3 in the middle: {as_saved['b1'][MIDDLE]:.3f} as saved, {fixed['b1'][MIDDLE]:.3f} "
          f"with the sign of {n} voxels put back; T1 of 1500 ms: {as_saved['t1_corrected'][MIDDLE]:.0f} "
          f"and {fixed['t1_corrected'][MIDDLE]:.0f}")
    assert as_saved['b1'][MIDDLE] < 1.2 and abs(fixed['b1'][MIDDLE] - 1.3) < 0.03
    assert abs(fixed['t1_corrected'][MIDDLE] - 1500) < 30
    assert f'sign back in {n} voxels' in log and 'sign' not in log0


def test_nothing_changes_under_b1_of_1():
    a, log, _ = run(field(0.98), noise=5)
    b, _, _ = run(field(0.98), noise=5, sa2rage_keep_sign=True)
    assert np.array_equal(a['b1'], b['b1'], equal_nan=True) and 'sign' not in log
    assert np.array_equal(a['t1_corrected'], b['t1_corrected'])


def test_smoothing_by_the_signal():
    b1 = field(1.0)
    res, _, (s1, s2) = run(b1, noise=10)
    # as it was: B1 from the plain ratio, then smoothed
    B, I = model.sa2rage_lookuptable(SA['TR'], SA['TIs'], SA['FlipDegrees'], SA['NZslices'], SA['TRFLASH'])
    o = np.argsort(I)
    plain = np.interp(s1 / s2, I[o], B[o], left=np.nan, right=np.nan)
    plain = gaussian_filter(np.where(np.isfinite(plain), plain, np.nanmedian(plain[HEAD])), 1.0)
    error = [np.sqrt(np.mean((v - b1)[HEAD] ** 2)) for v in (plain, res['b1'])]
    print('  error of B1 (root mean square): %.4f as a plain ratio, %.4f by the signal' % tuple(error))
    assert error[1] < 0.7 * error[0]


def test_darkest_voxels_get_a_t1():
    # both T1 lists hold 5.0 itself, so UNI at its floor reads as 5 s, not as 4 s ("no answer")
    t1 = model._build_mp2rage_t1_lookup(MP, 0.96)[2]([[1.005, -0.5]])[0]
    assert abs(t1 - 5.0) < 1e-9, t1


def test_slope_of_t1_on_b1():
    # by hand, 15 ms for each 0.1 of B1: all of it at a T1 of 0.7 to 2.5 s, half at 0.6 and
    # 3.25 s, none at the ends of the lookup and at 4 s, which stands for "no answer"
    for t1, b1, new in ((1.2, 0.7, 1.245), (1.2, 1.2, 1.17), (0.7, 0.8, 0.73), (2.5, 0.8, 2.53),
                        (0.6, 0.8, 0.615), (3.25, 0.8, 3.265), (0.5, 0.8, 0.5), (4.0, 0.8, 4.0),
                        (5.0, 0.8, 5.0)):
        assert abs(model.level_b1(t1, b1, 15.0) - new) < 1e-12 and model.level_b1(t1, b1, 0.0) == t1

    # both corrections, on every UNI and B1 there is: T1 by the formula, the same B1, "no
    # answer" still 4 s, and a corrected UNI that gives the new T1 back at a B1 of 1
    rng = np.random.default_rng(0)
    uni, ratio, b1 = rng.integers(0, 4096, SHAPE), rng.uniform(-0.3, 0.6, SHAPE), rng.uniform(0.2, 2.0, SHAPE)
    for correct in (lambda s: model.t1b1_correct(uni, ratio, MP, SA, t1_b1_slope=s),
                    lambda s: model.t1b1_correct_with_b1map(uni, b1, MP, t1_b1_slope=s)):
        off, on = correct(0.0), correct(15.0)
        t1 = off['T1'] / 1000
        want = t1 - 0.15 * (off['B1'] - 1) * np.interp(t1, [0.5, 0.7, 2.5, 4.0], [0, 1, 1, 0])
        assert np.abs(on['T1'] - 1000 * want).max() < 1e-9 and np.array_equal(on['B1'], off['B1'])
        none, tissue = off['T1'] == 4000, (on['T1'] > 700) & (on['T1'] < 2500)
        assert none.sum() > 100 and (on['T1'][none] == 4000).all()
        back = 1000 * model.t1_from_uni(on['MP2RAGEcorr'], *[MP[k] for k in ('TR', 'TIs', 'FlipDegrees', 'NZslices', 'TRFLASH')])
        assert np.abs(back - on['T1'])[tissue].max() < 1 < np.abs(back - off['T1'])[tissue].max()

    # the whole pipeline, with either B1 source
    b1, inside = field(1.25), ((X / [42, 50, 38]) ** 2).sum(-1) < 1
    with tempfile.TemporaryDirectory() as d:
        nib.save(nib.Nifti1Image(b1.astype(np.float32), np.diag([4.0, 4, 4, 1])), d + '/b1.nii.gz')
        for source in ({}, dict(b1_map=d + '/b1.nii.gz', b1_map_type='relative')):
            (off, log0, _), (on, log, _) = run(b1, **source), run(b1, t1_b1_slope=15.0, **source)
            change = on['t1_corrected'] - off['t1_corrected']
            assert np.abs(change + 150 * (b1 - 1))[inside].max() < 3
            assert [r['params']['t1_b1_slope_ms_per_tenth'] for r in (off, on)] == [0, 15]
            assert '15 ms per 0.1 of B1' in log and 'slope' not in log0
            print(f"  15 ms per 0.1 of B1: {change[MIDDLE]:+.1f} ms in the middle, where B1 is {b1[MIDDLE]:.2f}, "
                  f"{change[inside].max():+.1f} ms further out")


def test_open_holes_in_the_mask():
    head = np.zeros((30, 28, 26))
    head[3:27, 3:25, 2:24] = 1
    head[12:17, 11:16, 8:] = 0                        # a channel, open to the outside
    m = pipeline.brain_mask(head)
    assert m[12:17, 11:16, 8:19].all() and not m[12:17, 11:16, 23:].any()


def test_time_between_pulses_and_counts():
    uni = nib.Nifti1Image(np.zeros((8, 8, 176)), np.eye(4))

    def params(excitation=None, given=None, **options):
        meta = dicom_io._meta_from_json(dict(RepetitionTime=4.3, RepetitionTimeExcitation=excitation,
                                             ImageOrientationPatientDICOM=[1, 0, 0, 0, 1, 0]))
        p = dicom_io.build_mp2rage_params(dict(uni=dict(asc={}, meta=meta)), uni, given, 0.96,
                                          tis=(0.84, 2.37), fa=(5, 6), **options)
        return p['TRFLASH'], p['TRFLASH_from'], p['NZslices']

    assert params(0.0067, 0.006) == (0.006, '--trflash', (88, 88))
    assert params(0.0067, nz=(60, 120)) == (0.0067, 'sidecar', (60, 120))
    for wrong in (None, 0.0005, 4.3):                 # none, next to nothing, the outer TR
        assert params(wrong)[:2] == (0.007, 'assumed')
    log = run(field(0.98))[1]
    assert '7.0 ms is assumed' in log and '5.0 ms is assumed' in log
    log = run(field(0.98), uni_json=dict(RepetitionTimeExcitation=0.0068), sa2rage_trflash_ms=4.9)[1]
    assert 'WARNING' not in log and '6.80ms (sidecar)' in log and '4.90ms' in log
    try:
        run(field(0.98), mp2rage_nz=(96, 160))
        raise AssertionError('pulses that do not fit went through')
    except ValueError as e:
        assert '--mp2rage-nz' in str(e)


if __name__ == '__main__':
    for name, test in list(globals().items()):
        if name.startswith('test_'):
            test()
            print('ok', name)
