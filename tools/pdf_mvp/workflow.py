"""Project-scoped, staged PDF indexing and evidence lookup."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile
import uuid

from tools.query_core.query import QueryCore


def _hash(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def _paths(source: Path, output: Path) -> tuple[Path, Path]:
    source, output = source.resolve(strict=True), output.resolve()
    if not source.is_dir() or source == output or source in output.parents or output in source.parents:
        raise ValueError('Source and output must be separate, non-overlapping directories')
    return source, output


def _current(output: Path) -> Path:
    name = (output / 'current').read_text(encoding='ascii').strip()
    if len(name) != 32 or any(c not in '0123456789abcdef' for c in name):
        raise ValueError('Invalid current index pointer')
    return output / 'generations' / name


def scan(source: Path) -> list[Path]:
    result = []
    for root, dirs, files in os.walk(source, followlinks=False):
        base = Path(root)
        if any((base / d).is_symlink() for d in dirs):
            raise ValueError('Symlink directories are not supported')
        for name in files:
            p = base / name
            if p.suffix.lower() == '.pdf':
                if p.is_symlink() or not p.is_file():
                    raise ValueError(f'Symlink or invalid PDF: {p}')
                result.append(p.relative_to(source))
    return sorted(result)


def build(source: Path, output: Path, progress=lambda message: None) -> dict:
    from tools.pdf_pipeline.pipeline import process_all
    from tools.query_core.project_pdf_adapter import build_pdf_project_database
    from tools.query_core.project_pdf_update import update_pdf_project_database

    source, output = _paths(source, output)
    files = scan(source)
    marker = output / '.pdf-mvp.json'
    if output.exists() and any(output.iterdir()) and not marker.is_file():
        raise ValueError('Output must be an empty folder or an existing PDF index')
    output.mkdir(parents=True, exist_ok=True)
    if marker.exists():
        if json.loads(marker.read_text(encoding='utf-8')) != {'source': str(source)}:
            raise ValueError('This output belongs to a different source folder')
    else:
        marker.write_text(json.dumps({'source': str(source)}), encoding='utf-8')
    generations = output / 'generations'
    generations.mkdir(exist_ok=True)
    old = None
    if (output / 'current').exists():
        old = _current(output)
        config = json.loads((old / 'config.json').read_text(encoding='utf-8'))
        if config['source'] != str(source):
            raise ValueError('This output belongs to a different source folder')
    name = uuid.uuid4().hex
    stage = generations / name
    try:
        if old:
            shutil.copytree(old, stage)
        else:
            (stage / 'projects' / 'pdf' / 'source').mkdir(parents=True)
        project = stage / 'projects' / 'pdf'
        staged_source = project / 'source'
        shutil.rmtree(staged_source)
        staged_source.mkdir()
        for index, rel in enumerate(files, 1):
            progress(f'Copying {index}/{len(files)}: {rel.as_posix()}')
            target = staged_source / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            before = _hash(source / rel)
            shutil.copyfile(source / rel, target)
            if before != _hash(target) or before != _hash(source / rel):
                raise ValueError(f'Source changed during copy: {rel}')
        progress('Extracting PDF text')
        result = process_all(stage)
        progress('Building search index')
        db = stage / 'index.sqlite'
        if old:
            delta = update_pdf_project_database(stage, project, db)
            counts = {k: len(getattr(delta, k)) for k in ('added', 'changed', 'removed', 'unchanged')}
        else:
            build_pdf_project_database(stage, project, db)
            counts = {'added': len(files), 'changed': 0, 'removed': 0, 'unchanged': 0}
        if scan(source) != files or any(_hash(source / rel) != _hash(staged_source / rel) for rel in files):
            raise ValueError('Source folder changed during indexing; retry')
        (stage / 'config.json').write_text(json.dumps({'source': str(source)}), encoding='utf-8')
        fd, temp = tempfile.mkstemp(prefix='.current-', dir=output)
        try:
            with os.fdopen(fd, 'w', encoding='ascii') as f:
                f.write(name)
                f.flush()
                os.fsync(f.fileno())
            os.replace(temp, output / 'current')
        finally:
            if os.path.exists(temp):
                os.unlink(temp)
        return counts
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        raise


def search(output: Path, query: str) -> list[dict]:
    generation = _current(output.resolve())
    with QueryCore(generation / 'index.sqlite') as core:
        return core.search_pdf_text(query)


def resolve_result(output: Path, block_id: str) -> tuple[Path, int]:
    generation = _current(output.resolve())
    config = json.loads((generation / 'config.json').read_text(encoding='utf-8'))
    with QueryCore(generation / 'index.sqlite') as core:
        row = core.connection.execute('SELECT d.identity,d.source_sha256,e.pdf_page FROM pdf_text_blocks b JOIN pdf_pages p ON p.id=b.page_id JOIN documents d ON d.id=p.document_id JOIN evidence e ON e.id=b.evidence_id WHERE b.id=?', (block_id,)).fetchone()
    if row is None:
        raise ValueError('Unknown search result')
    prefix = 'projects/pdf/source/'
    if not row['identity'].startswith(prefix):
        raise ValueError('Invalid source identity')
    source = Path(config['source']).resolve(strict=True)
    path = source / row['identity'][len(prefix):]
    if path.is_symlink() or not path.resolve(strict=True).is_relative_to(source) or not path.is_file() or _hash(path) != row['source_sha256']:
        raise ValueError('Source missing, changed, or outside selected folder; update index')
    return path, row['pdf_page']
