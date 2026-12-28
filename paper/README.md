# Do counterexamples teach reusable datapath rewrites?

The [thirteen-page paper](../output/pdf/datapath-rewrites.pdf) builds from [one self-contained TeX source](main.tex), with inline bibliography and chart. The [arXiv source archive](../output/pdf/datapath-rewrites-source.zip) contains that file at its root. No external figures, shell escape, model code or BibTeX run are required. This is an unbranded manuscript with no author line. Supply publication metadata and authorship separately before any submission.

From the repository root, run "python3 scripts/paper.py --archive output/pdf/datapath-rewrites-source.zip --out .work/paper-check" to extract, check and compile the published archive in a fresh temporary directory. Omit the archive flag to build a new bundle. A local Tectonic zip may be passed with "--bundle". The default is Tectonic, falling back to three pdfLaTeX passes if Tectonic is absent. The tested build used Tectonic. In the extracted directory the direct command is "tectonic --untrusted main.tex".

All thirteen rendered pages were read after the final build. The checker compared the bundled source bytes with the repository file and found no unresolved references, missing characters or overfull boxes. The [receipt](../output/pdf/paper.json) records the hashes of this specific build. PDF files can vary with engine version and metadata.
