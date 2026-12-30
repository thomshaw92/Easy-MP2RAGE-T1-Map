# Deploying the web app

The app is a static site (Rust compiled to WebAssembly). The `Deploy to GitHub Pages`
workflow builds it and publishes `web/` at
https://thomshaw92.github.io/Easy-MP2RAGE-T1-Map/. It is single-threaded, so it needs
no COOP or COEP headers.

## One-time setup

In the repository, go to Settings, Pages, Build and deployment, and set Source to
GitHub Actions.

## Each deploy

A push to `main` runs the tests (`ci.yml`), builds the WebAssembly with
`tools/build_wasm.sh`, and publishes `web/`. Nothing is published if a test fails. To
run it by hand: Actions, Deploy to GitHub Pages, Run workflow. The tests also run on
every pull request.

All asset paths are relative, so the site works in any folder or on a custom domain.

## Analytics

`web/index.html` loads Google Analytics 4 (measurement ID `G-4Z9774J59Y`) for anonymous
usage statistics (page views and interactions). It never sees images or results. To
self-host without it, delete the Google Analytics `<script>` block near the top of
`web/index.html`.
