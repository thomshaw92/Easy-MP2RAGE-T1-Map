// Which sidecar goes with which image, what the sidecars say, and the checks before a run.
//
// run:  node web/test/params_test.mjs
import assert from 'node:assert/strict';
import { filterMatchingSidecars, extractSidecarParams, validateMp2rageParams, validateSa2rageParams, normalizeUniForT1 } from '../js/params.js';

const inv = (ti, fa, more = {}) => ({ InversionTime: ti, FlipAngle: fa, RepetitionTime: 4.3, ...more });
const read = (images, sidecars) => extractSidecarParams(filterMatchingSidecars(images, Object.entries(sidecars).map(([name, json]) => ({ name, json }))));
const mine = { 'sub-01_inv-1_MP2RAGE.json': inv(0.84, 5), 'sub-01_inv-2_MP2RAGE.json': inv(2.37, 6), 'sub-01_UNIT1.json': { RepetitionTime: 4.3 } };
const images = ['sub-01_UNIT1.nii.gz', 'sub-01_inv-1_MP2RAGE.nii.gz', 'sub-01_inv-2_MP2RAGE.nii.gz'];
const right = { ti1: 0.84, fa1: 5, tr: 4.3, ti2: 2.37, fa2: 6 };

assert.deepEqual(read(images, mine).values, right);
// other scans of the same session, listed after the MP2RAGE's own sidecars
for (const [name, json] of [
  ['sub-01_task-unimanual_bold.json', { RepetitionTime: 2, FlipAngle: 75 }],
  ['sub-01_flip-1_inv-1_TB1SRGE.json', inv(0.15, 4, { RepetitionTime: 2.4 })],
  ['sub-01_acq-bbb_inv-1_MP2RAGE.json', inv(0.7, 4, { RepetitionTime: 5 })],
]) assert.deepEqual(read(images, { ...mine, [name]: json }).values, right, name);
// a subject whose label holds "uni"
assert.deepEqual(read(['sub-uni01_UNIT1.nii.gz'], { 'sub-uni01_T2w.json': { RepetitionTime: 8 } }).values, {});
// two acquisitions: each image set gets its own
const two = { 'sub-01_acq-a_inv-1_MP2RAGE.json': inv(0.84, 5), 'sub-01_acq-b_inv-1_MP2RAGE.json': inv(0.7, 4) };
assert.equal(read(['sub-01_acq-a_UNIT1.nii.gz'], two).values.ti1, 0.84);
assert.equal(read(['sub-01_acq-b_UNIT1.nii.gz'], two).values.ti1, 0.7);
// inherited sidecars, and the nearer one wins
assert.equal(read(['sub-01_acq-a_UNIT1.nii.gz'], { 'inv-1_MP2RAGE.json': inv(0.9, 5) }).values.ti1, 0.9);
assert.equal(read(['sub-01_acq-a_UNIT1.nii.gz'], { 'inv-1_MP2RAGE.json': inv(0.9, 5), ...two }).values.ti1, 0.84);

// the BIDS fields, and what is left over
const slab = (o) => read(['sub-01_UNIT1.nii.gz'], { 'sub-01_UNIT1.json': { RepetitionTimePreparation: 6, RepetitionTimeExcitation: 0.0062, ...o } });
assert.deepEqual(slab({ NumberShots: [44, 88] }).values, { tr: 6, trflash: 0.0062, nz1: 44, nz2: 88 });
assert.deepEqual(slab({ NumberShots: 160, PartialFourier: 0.75, PartialFourierDirection: 'k' }).values, { tr: 6, trflash: 0.0062, nz1: 40, nz2: 80 });
assert.deepEqual(slab({ NumberShots: 160, PartialFourier: 0.75 }).assumedKeys, ['nz1', 'nz2']); // not known to be the slice direction
assert.deepEqual(slab({}).presetKeys, ['ti1', 'ti2', 'fa1', 'fa2', 'nz1', 'nz2', 'inveff']);

// timings that cannot be
const mp = [4.3, 0.84, 2.37, 5, 6, 64, 128, 0.007, 0.96];
assert.equal(validateMp2rageParams(mp), null);
assert.match(validateMp2rageParams([2, ...mp.slice(1)]), /TI1 < TI2 < TR/);
assert.match(validateMp2rageParams([4300, 840, 2370, ...mp.slice(3)]), /in seconds/);
assert.match(validateMp2rageParams([...mp.slice(0, 7), 0.02, 0.96]), /do not fit/);
assert.equal(validateSa2rageParams([2.4, 0.15, 1.5, 6, 6, 24, 24, 0.005, 1.5]), null);
assert.match(validateSa2rageParams([1.2, 0.15, 1.5, 6, 6, 24, 24, 0.005, 1.5]), /TD1 < TD2 < TR/);
assert.match(validateSa2rageParams([2.4, 0.15, 1.5, 6, 6, 48, 48, 0.005, 1.5]), /SA2RAGE readouts do not fit/);

// the UNI's scale
const uni = Float32Array.from({ length: 1000 }, (_, i) => 1 + 4 * i);
assert.equal(normalizeUniForT1(uni).data, uni);
const back = normalizeUniForT1(uni.map((v) => v / 4095 - 0.5)).data;
assert.ok(uni.every((v, i) => Math.abs(back[i] - v) < 0.01));
const signed = normalizeUniForT1(uni.map((v) => 2 * v - 4096)).data; // rescale slope 2, intercept -4096
assert.ok(signed.every((v, i) => Math.abs(v - uni[i]) < 1e-3));
assert.throws(() => normalizeUniForT1(uni.map((v) => 10 * v)), /outside supported/);

console.log('params.js: PASS ✅');
