from pathlib import Path
import hashlib
import pytest
import pymupdf
from tools.pdf_mvp import workflow


def pdf(path, text, rotation=0):
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = pymupdf.open(); page = doc.new_page(); page.insert_text((72, 72), text); page.set_rotation(rotation); doc.save(path); doc.close()


def test_build_update_failure_and_navigation(tmp_path):
    source = tmp_path / 'input'; output = tmp_path / 'output'
    pdf(source / 'a' / 'same.pdf', 'Door D-105')
    pdf(source / 'b' / 'same.pdf', 'Window W-100', 90)
    before = hashlib.sha256((source / 'a' / 'same.pdf').read_bytes()).hexdigest()
    assert workflow.build(source, output)['added'] == 2
    hits = workflow.search(output, 'D-105')
    assert len(hits) == 1
    path, page = workflow.resolve_result(output, hits[0]['block_id'])
    assert path == source / 'a' / 'same.pdf' and page == 1
    assert workflow.search(output, 'notpresent') == []
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before
    (source / 'b' / 'same.pdf').unlink()
    pdf(source / 'new.pdf', 'New A-200')
    counts = workflow.build(source, output)
    assert counts['added'] == counts['removed'] == 1
    assert workflow.search(output, 'W-100') == []
    (source / 'bad.pdf').write_bytes(b'not a pdf')
    with pytest.raises(Exception): workflow.build(source, output)
    assert workflow.search(output, 'D-105')
    with pytest.raises(ValueError): workflow.build(source, source / 'output')
    other = tmp_path / 'other'; other.mkdir()
    with pytest.raises(ValueError): workflow.build(other, output)


def test_changed_file_and_rotated_page(tmp_path):
    source = tmp_path / 'source'; output = tmp_path / 'index'
    path = source / 'plan.pdf'
    pdf(path, 'Door D-105', 90)
    workflow.build(source, output)
    hit = workflow.search(output, 'D-105')[0]
    assert workflow.resolve_result(output, hit['block_id']) == (path, 1)
    path.unlink(); pdf(path, 'Door D-106', 90)
    with pytest.raises(ValueError): workflow.resolve_result(output, hit['block_id'])
    assert workflow.build(source, output)['changed'] == 1
    assert workflow.search(output, 'D-105') == []
    assert workflow.search(output, 'D-106')[0]['pdf_page'] == 1
    with pytest.raises(ValueError): workflow.resolve_result(output, '../../etc/passwd')


def test_reject_symlink_and_nonempty_output(tmp_path):
    source = tmp_path / 'source'; source.mkdir()
    external = tmp_path / 'outside.pdf'; pdf(external, 'external')
    (source / 'link.pdf').symlink_to(external)
    with pytest.raises(ValueError): workflow.build(source, tmp_path / 'out')
    (source / 'link.pdf').unlink()
    output = tmp_path / 'out'; output.mkdir(); (output / 'other').write_text('keep')
    with pytest.raises(ValueError): workflow.build(source, output)
    assert (output / 'other').read_text() == 'keep'
