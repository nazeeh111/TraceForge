# Read the measurements offline

Download [index.html](index.html) as a file and open it in a browser. It contains the table, expressions, solver verdicts, styles, fonts and interaction code. No server or installation is needed. The source and full-proof links lead to files at fixed commits on GitHub.

Select a test subset, change the metric and click a bar to inspect a method. Choose **New families** for the separate five-treatment witness experiment. The option adds the random-witness method and replaces the entire consumer panel. The top comparison averages the five decoder seeds. The table shows one run. Select any circuit for its original expression, matching rule, proof status, routed measurements and any repeat placements. Export CSV saves the filtered rows across pages. The bit switches demonstrate why the guard matters, independently of the chosen run.

The build reads the checked study ledgers. From the repository root, run the following commands to rebuild and test it.

```sh
python3 viewer/build.py
node viewer/check.cjs
git diff --exit-code -- viewer/index.html
```

The Node check covers 9,618 decisions on the primary panel, 9,152 on the follow-up and every eight-bit input pair with the mask on and off. The optional DOM test uses jsdom 29.1.1 with Node 24. It exercises filtering, sorting, pagination, bit changes, details and CSV generation. Run `node viewer/interactions.cjs` with jsdom available. It emulates the save dialog. Neither test measures visual layout.

The [font license](../notices/Geist-OFL.txt) is embedded in the page. Source expressions and generated derivatives retain the terms in [notices](../notices/README.md).
