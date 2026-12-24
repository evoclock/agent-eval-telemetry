# Vendored dashboard assets

## Lets-Plot 4.11.0

Source: <https://cdn.jsdelivr.net/gh/JetBrains/lets-plot@v4.11.0/js-package/distr/lets-plot.min.js>

Upstream: <https://github.com/JetBrains/lets-plot/tree/v4.11.0>

The exact downloaded JavaScript is committed without modification and embedded with `embed.FS`. Its SHA-384 SRI is:

```text
sha384-Jo5YmiZ468N0YGCSwNLMqtumo+PgtXiIum6wAThh2XSqbxQPuO4SiGpjVBIWKUWO
```

`assets.Script` checks this digest before publication. The same digest is in the HTML script tag. The MIT license is preserved in `LETS-PLOT-LICENSE` from the v4.11.0 upstream tag. The bundle retains its upstream header. The generated site includes the canonical upstream MIT license as `lets-plot.js.LICENSE.txt`, the filename referenced by that header.

To verify downloaded bytes without a JavaScript toolchain:

```sh
openssl dgst -sha384 -binary lets-plot.min.js | openssl base64 -A
```

## flockmate palette

`flockmate_palette.json` is an unchanged copy of the owner's `flockmate-palette/palette.json`, matching the palette pin used by the Aim 2 figure theme.

```text
SHA-256 67eaa633bb0cca1070bb0c24bd0847503574ade88daf56c9188da57067fc3db5
```

The build and tests verify the exact file checksum. Canonical order and all palette sets are retained in the asset; the charts use `light50` first and light chrome. No palette values are inferred from an image.

`modernc.org/sqlite` and its dependencies are managed by `go.mod` and `go.sum`, not vendored in this directory.
