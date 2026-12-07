"""Launch the local PDF workflow or use it from the command line."""
import argparse
import json
from pathlib import Path
import secrets
import shutil
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit
import webbrowser

from . import workflow

HTML = r'''<!doctype html><html lang="ja"><meta charset="utf-8"><title>PDF検索</title>
<style>body{font:16px sans-serif;max-width:850px;margin:2rem auto;padding:0 1rem}input{width:70%;padding:.4rem}button{padding:.45rem}li{margin:1em 0}li p{white-space:pre-wrap;overflow-wrap:anywhere;max-height:12em;overflow:auto}pre{white-space:pre-wrap}small{color:#555}</style>
<h1>PDF検索</h1><p><label>PDFフォルダ <input id="source"></label></p><p><label>保存先 <input id="output"></label></p>
<button id="buildButton" onclick="build()">インデックス作成・更新</button><pre id="status"></pre>
<form onsubmit="search(event)"><input id="query" placeholder="キーワード・建具番号" required><button>検索</button></form><p id="count"></p><ul id="results"></ul>
<small>埋め込みテキストのみ検索します。検索後、原本のページで内容を確認してください。</small>
<script>
const source=document.getElementById('source'), output=document.getElementById('output'), status=document.getElementById('status'), query=document.getElementById('query'), results=document.getElementById('results');
const buildButton=document.getElementById('buildButton'), count=document.getElementById('count');
const api=location.pathname.replace(/\/$/,'');
async function call(path,data){let r=await fetch(api+path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});let j=await r.json();if(!r.ok)throw Error(j.error);return j}
async function build(){try{await call('/build',{source:source.value,output:output.value});poll()}catch(e){status.textContent=e.message}}
async function poll(){let r=await fetch(api+'/status');let j=await r.json();status.textContent=j.message;buildButton.disabled=j.busy;source.disabled=j.busy;output.disabled=j.busy;if(j.busy)setTimeout(poll,700)}
async function search(e){e.preventDefault();results.replaceChildren();count.textContent='';try{let j=await call('/search',{output:output.value,query:query.value});count.textContent=j.length+' 件';if(!j.length){results.textContent='検索結果がありません';return}for(let x of j){let li=document.createElement('li'),a=document.createElement('a'),p=document.createElement('p');a.href=api+'/pdf?output='+encodeURIComponent(output.value)+'&id='+encodeURIComponent(x.block_id)+'&generation='+encodeURIComponent(x.generation)+'#page='+x.pdf_page;a.target='_blank';a.textContent=x.document.identity+' — '+x.pdf_page+'ページ';p.textContent=x.text;li.append(a,p);results.append(li)}}catch(e){results.textContent=e.message}}
</script></html>'''


def serve():
    token = secrets.token_urlsafe(32)
    state = {'busy': False, 'message': ''}
    lock = threading.Lock()
    class Handler(BaseHTTPRequestHandler):
        def valid(self):
            return self.headers.get('Host') == f'127.0.0.1:{self.server.server_port}' and self.path.startswith('/' + token + '/')
        def reply(self, code, data, kind='application/json'):
            if not isinstance(data, bytes): data = data.encode('utf-8')
            self.send_response(code); self.send_header('Content-Type', kind); self.send_header('Content-Length', str(len(data))); self.send_header('X-Content-Type-Options', 'nosniff'); self.send_header('Cache-Control', 'no-store'); self.send_header('Referrer-Policy', 'no-referrer'); self.send_header('X-Frame-Options', 'DENY'); self.end_headers(); self.wfile.write(data)
        def do_GET(self):
            if not self.valid(): return self.reply(403, 'Forbidden', 'text/plain')
            url = urlsplit(self.path); action = url.path[len(token)+2:]
            try:
                if action == '': return self.reply(200, HTML, 'text/html; charset=utf-8')
                if action == 'status': return self.reply(200, json.dumps(state, ensure_ascii=False))
                if action == 'pdf':
                    params = parse_qs(url.query, strict_parsing=True); output = Path(params['output'][0]); generation = params['generation'][0]; path, _ = workflow.resolve_result(output, params['id'][0], generation); root = Path(json.loads((output.resolve() / 'generations' / generation / 'config.json').read_text(encoding='utf-8'))['source']); snapshot = output.resolve() / 'generations' / generation / 'projects' / 'pdf' / 'source' / path.relative_to(root);
                    if snapshot.is_symlink() or not snapshot.resolve(strict=True).is_relative_to((output.resolve() / 'generations' / generation / 'projects' / 'pdf' / 'source').resolve(strict=True)) or workflow._hash(snapshot) != workflow._hash(path):
                        raise ValueError('Indexed PDF snapshot is invalid')
                    with snapshot.open('rb') as f:
                        self.send_response(200); self.send_header('Content-Type', 'application/pdf'); self.send_header('Content-Length', str(snapshot.stat().st_size)); self.send_header('X-Content-Type-Options', 'nosniff'); self.send_header('Cache-Control', 'no-store'); self.send_header('Referrer-Policy', 'no-referrer'); self.send_header('X-Frame-Options', 'DENY'); self.end_headers(); shutil.copyfileobj(f, self.wfile, length=1024*1024)
                    return
                self.reply(404, 'Not found', 'text/plain')
            except Exception as e: self.reply(400, str(e), 'text/plain; charset=utf-8')
        def do_POST(self):
            origin = f'http://127.0.0.1:{self.server.server_port}'
            if not self.valid() or self.headers.get('Origin') != origin or self.headers.get('Content-Type') != 'application/json': return self.reply(403, '{}')
            try:
                n = int(self.headers.get('Content-Length', '0'))
                if n <= 0 or n > 16384: raise ValueError('Invalid request size')
                data = json.loads(self.rfile.read(n)); action = urlsplit(self.path).path[len(token)+2:]
                if action == 'build':
                    if not data.get('source', '').strip() or not data.get('output', '').strip(): raise ValueError('PDFフォルダと保存先を指定してください')
                    if not lock.acquire(blocking=False): raise ValueError('処理中です')
                    state.update(busy=True, message='開始中')
                    def run():
                        try: state['message'] = '完了: ' + json.dumps(workflow.build(Path(data['source']), Path(data['output']), lambda m: state.update(message=m)), ensure_ascii=False)
                        except Exception as e: state['message'] = 'エラー: ' + str(e)
                        finally: state['busy'] = False; lock.release()
                    threading.Thread(target=run, daemon=True).start(); result = {'started': True}
                elif action == 'search': result = workflow.search(Path(data['output']), data['query'])
                else: raise ValueError('Unknown request')
                self.reply(200, json.dumps(result, ensure_ascii=False))
            except Exception as e: self.reply(400, json.dumps({'error': str(e)}, ensure_ascii=False))
        def log_message(self, *args): pass
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    url = f'http://127.0.0.1:{server.server_port}/{token}/'
    print('Open:', url, flush=True); webbrowser.open(url)
    try: server.serve_forever()
    except KeyboardInterrupt: pass
    finally: server.server_close()


def main():
    parser = argparse.ArgumentParser(); sub = parser.add_subparsers(dest='command')
    b = sub.add_parser('build'); b.add_argument('source', type=Path); b.add_argument('output', type=Path)
    s = sub.add_parser('search'); s.add_argument('output', type=Path); s.add_argument('query')
    p = sub.add_parser('resolve'); p.add_argument('output', type=Path); p.add_argument('block_id'); p.add_argument('--generation', required=True)
    args = parser.parse_args()
    if args.command == 'build': print(json.dumps(workflow.build(args.source, args.output, print), ensure_ascii=False))
    elif args.command == 'search': print(json.dumps(workflow.search(args.output, args.query), ensure_ascii=False, indent=2))
    elif args.command == 'resolve': print(*workflow.resolve_result(args.output, args.block_id, args.generation))
    else: serve()

if __name__ == '__main__': main()
