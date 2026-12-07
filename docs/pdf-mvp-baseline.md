# PDF-only MVP baseline (synthetic)

This is a development smoke check, not an assessment of real documents, reviewer
acceptance, rotation, region accuracy, or company deployment approval. It uses no
external documents. Run from a checkout with Python 3.12 and the dependencies in
`pyproject.toml` installed. The temporary directory must be new and empty.

```sh
mkdir -p /tmp/pdf81/projects/sample/source/sub
python - <<'PY'
from pathlib import Path
import pymupdf
path = Path('/tmp/pdf81/projects/sample/source/sub/sample.pdf')
doc = pymupdf.open()
page = doc.new_page()
page.insert_text((72, 72), 'Door D-105 fire resistance')
doc.save(path)
doc.close()
PY
python - <<'PY'
from pathlib import Path
from tools.pdf_pipeline.pipeline import process_all
from tools.query_core.project_pdf_adapter import build_pdf_project_database
from tools.query_core.query import QueryCore
root = Path('/tmp/pdf81')
print(process_all(root))
db = build_pdf_project_database(root, root / 'projects/sample', root / 'index.sqlite')
with QueryCore(db) as core:
    print(core.search_pdf_text('D-105'))
PY
```

On Python 3.12.14 and PyMuPDF 1.28.2, this processed one PDF and returned
its embedded text, `projects/sample/source/sub/sample.pdf`, page 1, and a
stored bbox in PDF points. A stored bbox is not by itself a validation of viewer
coordinates, particularly for rotated pages. The regular `search` command only
returns the text record; `search_pdf_text` supplies document and navigation data.

The current pipeline CLI only exposes `process --all`: this example confines it to
a temporary root containing exactly one synthetic project. A daily workflow still
needs explicit project selection, folder intake, safe update and source navigation.
The existing pipeline and project database builder have separate commit boundaries;
a failed database build after pipeline processing must not be treated as a complete
transaction. Real-source quality evaluation remains subject to the independent
protocol in `architectural-retrieval-evaluation.md`.

PyMuPDF 1.28.2 identifies itself as dual licensed under AGPL 3.0 or an Artifex
commercial license. Suitability for a particular deployment requires separate
license review; company PC and local-listener permission have not been verified.
