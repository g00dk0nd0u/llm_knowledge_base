# Local PDF search (early MVP)

Install Python 3.12 and project dependencies with `python -m pip install -e .`,
then run `python -m tools.pdf_mvp`. Open the printed loopback URL if the browser
does not open automatically. Enter an existing PDF folder and a separate empty
output folder, build the index, then search. Click a result to open its original
PDF at the reported page. Close the program with Ctrl+C. Source PDFs are read,
not edited; generated snapshots and indexes remain in the output folder and may
contain sensitive document data. Use only approved local storage and verify local
listener and company PC permission before use.

Command-line equivalents:

```sh
python -m tools.pdf_mvp build /path/to/pdfs /path/to/output
python -m tools.pdf_mvp search /path/to/output 'D-105'
python -m tools.pdf_mvp resolve /path/to/output BLOCK_ID
```

A build copies the selected tree into a new generation, runs the existing PDF
Pipeline and Query Core, and switches the current pointer only after success.
A failed or interrupted build retains the previous pointer; abandoned generations
can consume disk space. Never run multiple instances against the same output at
once. The output is tied to one source folder. Paths must not overlap. PDFs that
change during copying cause a failure. A result refuses to open if the original
bytes have changed since indexing; update the index first. Folder symlinks and PDF
symlinks are unsupported. Removing a PDF from the selected tree removes it from the
next index; confirm the folder is complete before updating. Other folders are not
processed. Large PDFs are copied and can require considerable storage.

Only embedded text is indexed; image-only PDFs require another workflow. Search
results are source evidence, not inferred architectural links. Bbox highlighting
is not implemented. Rotated pages, Japanese text, interrupted processes, and
varied viewers require further acceptance testing. The application binds to
127.0.0.1, uses a per-run secret URL and checks the host and origin, but has not
undergone a security audit. Keep the URL private. PyMuPDF is dual-licensed under
AGPL 3.0 or an Artifex commercial license; review suitability for deployment.
This is an early MVP, not a completed real-document acceptance evaluation.
