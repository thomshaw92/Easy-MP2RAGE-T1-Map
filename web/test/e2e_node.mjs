// Headless end-to-end check of the browser app's data path:
//   nifti.js read  ->  worker.js + WASM core  ->  nifti.js write/read-back
// compared to the Python golden. The real worker.js runs here, not a copy of it.
// Requires `tools/build_wasm.sh` to have staged web/wasm/.
//
// run:  node web/test/e2e_node.mjs
import { readFileSync } from 'fs';
import { fileURLToPath } from 'url';
import { dirname, resolve } from 'path';

const here = dirname(fileURLToPath(import.meta.url));
const REPO = resolve(here, '..', '..');
const readNifti = (await import(resolve(here, '../js/nifti.js'))).readNifti;
const { writeNiftiGz } = await import(resolve(here, '../js/nifti.js'));
// worker.js outside a browser: a stand-in for `self`, and fetch from the disk
let answer;
globalThis.self = { postMessage: (m) => { if (m.type !== 'progress') answer(m); } };
globalThis.fetch = async (url) => new Response(readFileSync(fileURLToPath(url)), { headers: { 'Content-Type': 'application/wasm' } });
await import(resolve(here, '../js/worker.js'));
async function run(msg) {
  const got = new Promise((res) => { answer = res; });
  self.onmessage({ data: msg });
  const m = await got;
  if (m.type === 'error') throw new Error(m.message);
  return m;
}

const ab = (p) => { const b = readFileSync(p); return b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength); };
function readNpy(p) {
  const buf = readFileSync(p); const h = buf.readUInt16LE(8);
  const hdr = buf.toString('latin1', 10, 10 + h);
  const shape = hdr.match(/'shape':\s*\(([^)]*)\)/)[1].split(',').map(s => s.trim()).filter(Boolean).map(Number);
  const off = 10 + h, n = (buf.length - off) / 8, d = new Float64Array(n);
  for (let i = 0; i < n; i++) d[i] = buf.readDoubleLE(off + 8 * i);
  return { d, shape };
}

const P = `${REPO}/tools/phantom`, G = `${REPO}/tools/golden`;
const uni = await readNifti(ab(`${P}/phantom_UNI.nii.gz`));
const inv2 = await readNifti(ab(`${P}/phantom_INV2.nii.gz`));
const sa = await readNifti(ab(`${P}/phantom_SA2RAGE.nii.gz`));
const b1 = await readNifti(ab(`${P}/phantom_B1map_tfl.nii.gz`));
const [nx, ny, nz] = uni.dims;
const MP = new Float64Array([4.3, 0.840, 2.370, 5, 6, 64, 128, 0.007, 0.96]);
const SAP = new Float64Array([2.4, 0.150, 1.500, 6, 6, 24, 24, 0.005, 1.5]);

const common = { uni: uni.data, inv2: inv2.data, dims: Uint32Array.from([nx, ny, nz]), uniAff: uni.affine, mp: MP };
const res = await run({ ...common, mode: 'sa2rage', sa: sa.data, saDims: Uint32Array.from(sa.dims.slice(0, 3)), saAff: sa.affine, saP: SAP });
const viaMap = await run({ ...common, mode: 'b1map', b1: b1.data, b1Dims: Uint32Array.from(b1.dims.slice(0, 3)), b1Aff: b1.affine, kind: 0, refAngle: 80 });

let worst = 0;
for (const [t1, golden] of [[res.t1, 'v_corr_T1_ms'], [viaMap.t1, 'v_b1map_corr_T1_ms']]) {
  const gold = readNpy(`${G}/${golden}.npy`);
  for (let i = 0; i < nx; i++) for (let j = 0; j < ny; j++) for (let k = 0; k < nz; k++)
    worst = Math.max(worst, Math.abs(t1[i + nx * (j + ny * k)] - gold.d[i * ny * nz + j * nz + k]));
}
console.log(`app data-path T1 vs Python golden: worst |diff| = ${worst.toExponential(3)} ms`);

// write -> read-back round-trip (download path)
const gz = await writeNiftiGz(res.t1, [nx, ny, nz], uni.affine);
const back = await readNifti(gz.buffer.slice(gz.byteOffset, gz.byteOffset + gz.byteLength));
let rt = 0;
for (let i = 0; i < res.t1.length; i++) rt = Math.max(rt, Math.abs(res.t1[i] - back.data[i]));
for (let i = 0; i < 16; i++) rt = Math.max(rt, Math.abs(uni.affine[i] - back.affine[i]));
if (String(back.dims.slice(0, 3)) !== String([nx, ny, nz])) rt = Infinity;
console.log(`download round-trip worst |diff| = ${rt}`);
console.log(worst < 0.1 && rt === 0 ? 'PASS ✅' : 'FAIL ❌');
process.exit(worst < 0.1 && rt === 0 ? 0 : 1);
