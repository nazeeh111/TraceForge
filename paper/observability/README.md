# Which bits still matter?

[Paper](../../output/pdf/conditional-arithmetic.pdf) · [One-file LaTeX bundle](../../output/pdf/conditional-arithmetic-source.zip) · [Build receipt](../../output/pdf/conditional-arithmetic.json) · [Study and data](../../rtl_study/README.md)

The preprint covers the frozen 58-file experiment, three-placement timing checks, and the subsequent rule transfer and residue simplification. The manuscript is unbranded and omits author and submission metadata. No submission has been made. All eight rendered pages were visually checked after building the source ZIP. The references link directly to the cited papers, source code or tool documentation.

To reproduce from the repository root, run

```sh
python scripts/paper.py --observability --archive output/pdf/conditional-arithmetic-source.zip --out .work/rtl-paper-test
```

The script compares the archive to [main.tex](main.tex), compiles only the extracted file, and checks the final log. It uses Tectonic or three pdfLaTeX passes. The tested build used Tectonic 0.17.0 with a local TeX bundle. Add `--bundle /path/to/bundle.zip` for an offline Tectonic build. The source includes the bibliography and figure. No extra images, fonts, package code or shell escape are needed with a full TeX installation.
