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
    path, page = workflow.resolve_result(output, hits[0]['block_id'], hits[0]['generation'])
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
    assert workflow.resolve_result(output, hit['block_id'], hit['generation']) == (path, 1)
    path.unlink(); pdf(path, 'Door D-106', 90)
    with pytest.raises(ValueError): workflow.resolve_result(output, hit['block_id'], hit['generation'])
    assert workflow.build(source, output)['changed'] == 1
    assert workflow.search(output, 'D-105') == []
    assert workflow.search(output, 'D-106')[0]['pdf_page'] == 1
    with pytest.raises(ValueError): workflow.resolve_result(output, '../../etc/passwd', hit['generation'])


def test_reject_symlink_and_nonempty_output(tmp_path):
    source = tmp_path / 'source'; source.mkdir()
    external = tmp_path / 'outside.pdf'; pdf(external, 'external')
    try:
        (source / 'link.pdf').symlink_to(external)
    except OSError:
        pytest.skip('Creating symlinks is unavailable')
    with pytest.raises(ValueError): workflow.build(source, tmp_path / 'out')
    (source / 'link.pdf').unlink()
    output = tmp_path / 'out'; output.mkdir(exist_ok=True); (output / 'other').write_text('keep')
    with pytest.raises(ValueError): workflow.build(source, output)
    assert (output / 'other').read_text() == 'keep'


def test_scan_error_preserves_current(tmp_path, monkeypatch):
    source = tmp_path / 'source'; output = tmp_path / 'index'
    pdf(source / 'hidden' / 'plan.pdf', 'Door D-105')
    workflow.build(source, output)
    pointer = (output / 'current').read_text()
    real_walk = workflow.os.walk
    def denied(top, **kwargs):
        yield top, ['hidden'], []
        kwargs['onerror'](PermissionError(13, 'denied', str(top / 'hidden')))
    monkeypatch.setattr(workflow.os, 'walk', denied)
    with pytest.raises(PermissionError): workflow.build(source, output)
    assert (output / 'current').read_text() == pointer
    assert workflow.search(output, 'D-105')
    monkeypatch.setattr(workflow.os, 'walk', real_walk)
    (source / 'hidden' / 'plan.pdf').unlink()
    assert workflow.build(source, output)['removed'] == 1


def test_old_search_result_remains_bound_to_generation(tmp_path):
    source = tmp_path / 'source'; output = tmp_path / 'index'
    path = source / 'plan.pdf'; pdf(path, 'Door D-105')
    workflow.build(source, output)
    hit = workflow.search(output, 'D-105')[0]
    pdf(source / 'another.pdf', 'Window W-100')
    workflow.build(source, output)
    assert workflow.resolve_result(output, hit['block_id'], hit['generation']) == (path, 1)
    path.unlink(); pdf(path, 'Different content')
    with pytest.raises(ValueError): workflow.resolve_result(output, hit['block_id'], hit['generation'])
    with pytest.raises(ValueError): workflow.resolve_result(output, hit['block_id'], '../outside')


def test_update_lock_across_processes(tmp_path):
    import subprocess, sys
    source = tmp_path / 'source'; output = tmp_path / 'index'
    pdf(source / 'plan.pdf', 'Door D-105'); workflow.build(source, output)
    code = "from pathlib import Path; from tools.pdf_mvp.workflow import _update_lock; import sys; " + \
           "ctx=_update_lock(Path(sys.argv[1])); ctx.__enter__(); print('locked',flush=True); sys.stdin.readline()"
    child = subprocess.Popen([sys.executable, '-c', code, str(output)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        assert child.stdout.readline().strip() == 'locked'
        with pytest.raises(ValueError, match='Another update'): workflow.build(source, output)
        assert workflow.search(output, 'D-105')
        child.kill(); child.wait(timeout=10)
        assert workflow.build(source, output)['unchanged'] == 1
    finally:
        if child.poll() is None: child.kill(); child.wait()


def test_japanese_names_and_multiple_pages(tmp_path):
    source = tmp_path / '入力'; source.mkdir(); path = source / '建具表.pdf'
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), 'First page')
    page = doc.new_page(); page.insert_text((72, 72), '建具番号 D-105', fontname='japan'); page.set_rotation(90)
    doc.save(path); doc.close()
    output = tmp_path / '保存先'; workflow.build(source, output)
    hit = workflow.search(output, '建具番号')[0]
    assert hit['pdf_page'] == 2
    assert workflow.resolve_result(output, hit['block_id'], hit['generation']) == (path, 2)


def test_http_host_origin_and_pdf(tmp_path):
    import subprocess, sys, urllib.request, urllib.error, json
    source = tmp_path / 'source'; output = tmp_path / 'index'
    pdf(source / 'plan.pdf', 'Door D-105')
    with (source / 'plan.pdf').open('ab') as stream: stream.write(b' ' * (8 * 1024 * 1024))
    workflow.build(source, output)
    child = subprocess.Popen([sys.executable, '-m', 'tools.pdf_mvp'], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    try:
        url = child.stdout.readline().strip().removeprefix('Open: ')
        origin = url.split('/')[0] + '//' + url.split('/')[2]
        def post(endpoint, data, headers):
            req = urllib.request.Request(url + endpoint, json.dumps(data).encode(), headers, method='POST')
            return urllib.request.urlopen(req)
        with pytest.raises(urllib.error.HTTPError) as denied:
            post('search', {'output': str(output), 'query': 'D-105'}, {'Content-Type': 'application/json', 'Origin': 'https://attacker.example'})
        assert denied.value.code == 403
        with pytest.raises(urllib.error.HTTPError) as denied:
            urllib.request.urlopen(urllib.request.Request(url, headers={'Host': 'evil.example'}))
        assert denied.value.code == 403
        with post('search', {'output': str(output), 'query': 'D-105'}, {'Content-Type': 'application/json', 'Origin': origin}) as response:
            hit = json.load(response)[0]
        from urllib.parse import urlencode
        query = urlencode({'output': str(output), 'id': hit['block_id'], 'generation': hit['generation']})
        with urllib.request.urlopen(url + 'pdf?' + query) as response:
            assert response.headers['Content-Type'] == 'application/pdf'
            assert response.headers['Referrer-Policy'] == 'no-referrer'
            assert response.read() == (source / 'plan.pdf').read_bytes()
    finally:
        child.terminate(); child.wait(timeout=10)


def test_interrupted_update_can_restart(tmp_path):
    import subprocess, sys
    source = tmp_path / 'source'; output = tmp_path / 'index'
    pdf(source / 'plan.pdf', 'Door D-105'); workflow.build(source, output)
    pointer = (output / 'current').read_text()
    code = "from tools.pdf_mvp.workflow import build; from pathlib import Path; import sys,time; " + \
           "build(Path(sys.argv[1]),Path(sys.argv[2]),lambda message: (print('started',flush=True),time.sleep(30)))"
    child = subprocess.Popen([sys.executable, '-c', code, str(source), str(output)], stdout=subprocess.PIPE, text=True)
    try:
        assert child.stdout.readline().strip() == 'started'
        child.kill(); child.wait(timeout=10)
        assert (output / 'current').read_text() == pointer
        assert workflow.search(output, 'D-105')
        assert workflow.build(source, output)['unchanged'] == 1
    finally:
        if child.poll() is None: child.kill(); child.wait()
