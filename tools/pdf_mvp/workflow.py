"""Project-scoped, staged PDF indexing and evidence lookup."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile
import uuid
from contextlib import contextmanager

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


@contextmanager
def _update_lock(output: Path):
    output.mkdir(parents=True, exist_ok=True)
    lock_path = output / '.pdf-mvp.lock'
    if lock_path.is_symlink() or (lock_path.exists() and getattr(lock_path.lstat(), 'st_file_attributes', 0) & 0x400):
        raise ValueError('Invalid lock file')
    flags = os.O_CREAT | os.O_RDWR | getattr(os, 'O_NOFOLLOW', 0)
    fd = os.open(lock_path, flags, 0o600)
    with os.fdopen(fd, 'r+b') as lock:
        try:
            if os.name == 'nt':
                import msvcrt
                lock.seek(0)
                if not lock.read(1):
                    lock.write(b'0'); lock.flush()
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise ValueError('Another update is running for this output') from exc
        try:
            yield
        finally:
            if os.name == 'nt':
                lock.seek(0); msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


def scan(source: Path) -> list[Path]:
    result = []
    def fail(exc: OSError) -> None:
        raise exc
    for root, dirs, files in os.walk(source, followlinks=False, onerror=fail):
        base = Path(root)
        if any((base / d).is_symlink() or getattr((base / d).lstat(), 'st_file_attributes', 0) & 0x400 for d in dirs):
            raise ValueError('Symlink directories are not supported')
        for name in files:
            p = base / name
            if p.suffix.lower() == '.pdf':
                if p.is_symlink() or getattr(p.lstat(), 'st_file_attributes', 0) & 0x400 or not p.is_file():
                    raise ValueError(f'Symlink or invalid PDF: {p}')
                result.append(p.relative_to(source))
    return sorted(result)


def build(source: Path, output: Path, progress=lambda message: None) -> dict:
    source, output = _paths(source, output)
    with _update_lock(output):
        return _build_locked(source, output, progress)


def _build_locked(source: Path, output: Path, progress) -> dict:
    from tools.pdf_pipeline.pipeline import process_all
    from tools.query_core.project_pdf_adapter import build_pdf_project_database
    from tools.query_core.project_pdf_update import update_pdf_project_database

    files = scan(source)
    marker = output / '.pdf-mvp.json'
    if marker.is_symlink() or (marker.exists() and getattr(marker.lstat(), 'st_file_attributes', 0) & 0x400):
        raise ValueError('Invalid output marker')
    if any(p.name != '.pdf-mvp.lock' for p in output.iterdir()) and not marker.is_file():
        raise ValueError('Output must be an empty folder or an existing PDF index')
    output.mkdir(parents=True, exist_ok=True)
    if marker.exists():
        if json.loads(marker.read_text(encoding='utf-8')) != {'source': str(source)}:
            raise ValueError('This output belongs to a different source folder')
    else:
        marker.write_text(json.dumps({'source': str(source)}), encoding='utf-8')
    generations = output / 'generations'
    if generations.is_symlink() or (generations.exists() and getattr(generations.lstat(), 'st_file_attributes', 0) & 0x400):
        raise ValueError('Invalid generations directory')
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
            shutil.copytree(old, stage, ignore=lambda folder, names: {'source'} if Path(folder) == old / 'projects' / 'pdf' else set())
        else:
            (stage / 'projects' / 'pdf' / 'source').mkdir(parents=True)
        project = stage / 'projects' / 'pdf'
        staged_source = project / 'source'
        staged_source.mkdir(exist_ok=True)
        for index, rel in enumerate(files, 1):
            progress(f'Copying {index}/{len(files)}: {rel.as_posix()}')
            target = staged_source / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            before = _hash(source / rel)
            previous = old / 'projects' / 'pdf' / 'source' / rel if old else None
            if previous and previous.is_file() and _hash(previous) == before:
                try:
                    os.link(previous, target)
                except OSError:
                    shutil.copyfile(previous, target)
            else:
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
        hits = core.search_pdf_text(query)
        for hit in hits:
            hit['generation'] = generation.name
        return hits


def resolve_result(output: Path, block_id: str, generation_id: str) -> tuple[Path, int]:
    output = output.resolve()
    if len(generation_id) != 32 or any(c not in '0123456789abcdef' for c in generation_id):
        raise ValueError('Invalid generation')
    generation = output / 'generations' / generation_id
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
