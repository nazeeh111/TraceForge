# Verified routes

Each directory contains an accepted [fixed-panel job](../../rtl_study/README.md). Open its report.html locally. Source bytes and derived evidence retain [their upstream terms](../../notices/README.md). All files are for a synthetic registered harness on an iCE40 HX8K CT256. The configuration images are measurement evidence and use a test pin map. Do not program them onto a board.

The independent checker can start from a separate original file. Run it from the repository root.

```sh
python -I scripts/check_rtl_job.py proofs/rtl/rtlopt-add_sub examples/rtl/rtl-opt/add_sub.v
```

For a complete reproduction use the [pinned compiler](../../rtl_study/PROTOCOL.md). The [newer portable rule test](../portable) also measures a no-edit control before permitting export or use.
