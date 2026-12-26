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
python -m tools.pdf_mvp resolve /path/to/output BLOCK_ID --generation GENERATION
```

A build copies the selected tree into a new generation, runs the existing PDF
Pipeline and Query Core, and switches the current pointer only after success.
A failed or interrupted build retains the previous pointer; abandoned generations
can consume disk space. Updates to one output are protected by an OS-managed lock across CLI and GUI processes. A competing update fails immediately; searches continue to use the published generation. The output is tied to one source folder. Paths must not overlap. PDFs that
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

## Generations and recovery

A search result carries the generation it came from; retain that value with the
block ID when using `resolve`. A changed or missing original is refused, rather
than opening a different revision. Old generations remain available so existing
results cannot silently point to a different index. Unchanged snapshots use hard
links when supported, and a copy otherwise. Never edit files in the output.

After an interrupted update, the current pointer still identifies the last
completed generation; retry the build. Abandoned and older generations consume
space. To reclaim it, stop all GUI and CLI instances and back up the output,
then delete only generation directories whose names differ from the value in
`current`. This invalidates links to those old generations. Do not delete the
current generation, marker, or lock file, and do not clean up while searches or
updates are running. There is no automatic cleanup.

## Synthetic measurement

On the development Linux environment, three synthetic PDFs totalling 24,002,400
bytes were indexed and then updated without changes. `du -sB1` measured two
generations at 48,775,168 bytes before this change and 24,764,416 bytes after
(on a filesystem supporting hard links). Wall times were 0.141 s and 0.142 s
respectively, one run each; these numbers do not establish a speed improvement
and will differ on other filesystems, particularly when linking is unavailable.
