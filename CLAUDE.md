# Easy MP2RAGE T1 Map

In-browser MP2RAGE T1 mapping, B1 correction, and UNI denoising. The whole pipeline
runs client-side: a Rust numeric core compiled to WebAssembly, a framework-free JS UI,
and a self-contained slice viewer. No upload, no backend.

## Repository shape
- `crates/mp2rage-core`  pure Rust maths (ndarray) and the DICOM reader and writer (`dicom.rs`), unit-tested, no I/O or wasm deps
- `crates/mp2rage-cli`   native CLI over the core (validation and batch); NIfTI I/O
- `crates/mp2rage-wasm`  wasm-bindgen bindings (thin) that expose the core to JS
- `mp2rage_t1/`          the reference Python package, kept as the parity oracle
- `web/`                 index.html + js/{app,worker,nifti,bids,params,zip}.js; `web/wasm/` is generated
- `tools/`               gen_golden.py, phantom/, golden/

## Build and test
- Rust: run `source ~/.cargo/env` first (cargo is not on PATH). Then
  `cargo test -p mp2rage-core -p mp2rage-cli`.
- Python: `python -m pytest tests`.
- WASM: `web/wasm/` is gitignored and must be rebuilt after ANY Rust change:
  `tools/build_wasm.sh` (needs wasm-pack).
- Web parity: `node web/test/e2e_node.mjs` (expect worst |diff| ~1.5e-4 ms, round-trip 0).
- BIDS indexer: `node web/test/bids_test.mjs` (67 assertions).
- Sidecars and checks: `node web/test/params_test.mjs`.
- `web/js/params.js` and `assemble()` in `dicom.rs` come from github.com/neurodesk/webapps.
- A push to main is published only if all of these pass (`deploy-pages.yml` runs `ci.yml` first).
- Serve locally: `cd web && python3 -m http.server 8000`.

## Conventions (apply to every change)
- No em dashes or en dashes anywhere (page, docs, comments, code). Plain hyphens and commas.
- No marketing or "AI" tone in user-facing copy. Plain and direct.
- The repository contains ZERO subject data (PHI). Keep real data outside the repo and
  gitignore aggressively.
- Never commit or push. Draft a commit message when asked; the user runs git.
- Scope privacy claims to the data: "your images never leave your browser". The page loads
  GA4 (anonymous page views and interactions); disclose it honestly. De-identifying the
  DICOM output removes tags, not the face: say so.

## Building a similar tool
The `porting-neuro-tools-to-browser-wasm` skill is the full playbook (architecture, parity
gotchas, BIDS mode, docked viewer, download flow, deploy, review discipline).
