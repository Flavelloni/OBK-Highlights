"""Loopback-only review with explicit, caller-controlled publication feedback."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import re
import secrets
import threading
import webbrowser

from pipeline.local import batch_progress, candidate_rows, media_path, save_review

PAGE = """<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Review OBK highlights</title>
<style>
:root{color-scheme:dark;font:16px system-ui;background:#0b100f;color:#eef3ec}*{box-sizing:border-box}
body{max-width:1100px;margin:auto;padding:24px 18px 100px}h1{font-size:clamp(26px,4vw,40px);margin-bottom:8px}
p,small{color:#a3b6a9;line-height:1.6}article{border:1px solid #ffffff25;border-radius:16px;background:#131e17;padding:20px;margin:24px 0}
video{display:block;width:100%;max-height:65vh;background:#000;border-radius:8px;margin:16px 0}a{color:#c5e791}
label{display:flex;align-items:center;gap:12px;cursor:pointer;font-weight:650}input{width:24px;height:24px;accent-color:#c5e791}
.bar{position:fixed;bottom:0;left:0;right:0;display:flex;justify-content:center;gap:20px;align-items:center;padding:18px;background:#0b100ff2;border-top:1px solid #ffffff25}
button{font:inherit;border:0;border-radius:24px;padding:12px 24px;background:#c5e791;color:#13200d;cursor:pointer}button:disabled{opacity:.5}
#status{margin:0;max-width:50vw;font-size:14px}article:has(input:checked){border-color:#c5e79188}
</style><h1>Keep the great shots.</h1>
<p>Watch each candidate and tick only the highlights you want to publish. Nothing is selected by default.
Check the successful pot, tracking, crop and shot type. On an update, saving uploads your selected
clips: keep this page open until it confirms publication or shows an error.
You can save an empty selection to reject everything.</p>
<p id="batch-status"></p><main id="list"></main><div class="bar"><p id="status">Loading local clips...</p><button id="save" disabled>Save selection</button></div>
<script>
let token, rows=[], willPublish=false;
function text(tag,value){const e=document.createElement(tag);e.textContent=value;return e}
function count(){document.querySelector('#status').textContent=document.querySelectorAll('input:checked').length+' / '+rows.length+' selected'}
fetch('/data').then(r=>r.json()).then(data=>{
 token=data.token;rows=data.rows;willPublish=data.willPublish;
 const p=data.progress;
 const summary=document.querySelector('#batch-status');
 summary.textContent=p.completed+' / '+p.total+' recordings completed; '+p.failed+' failed; '+p.notAttempted+' not attempted.';
 if(p.completed!==p.total){summary.style.color='#e6c68c';summary.textContent+=' Incomplete batch: you can save this review, but must resume processing before publication.'}
 for(const [i,row] of rows.entries()){
  const card=document.createElement('article');card.append(text('h2',row.players.map(p=>p.name).join(' vs ')));
  card.append(text('p',row.tournament+' | '+row.tags.join(', ')+' | '+row.startSeconds.toFixed(1)+'s in source'));
  if(row.reviewWarnings?.length){const warning=text('p','Please check: '+row.reviewWarnings.join('. '));warning.style.color='#e6c68c';card.append(warning)}
  const v=document.createElement('video');v.controls=true;v.preload='none';v.playsInline=true;v.poster='/poster/'+i;v.src='/clip/'+i;
  v.addEventListener('play',()=>document.querySelectorAll('video').forEach(other=>{if(other!==v)other.pause()}));card.append(v);
  const label=document.createElement('label'),check=document.createElement('input');check.type='checkbox';check.value=row.id;
  check.checked=data.approved.includes(row.id);check.addEventListener('change',count);label.append(check,document.createTextNode('Keep this highlight'));card.append(label);
  document.querySelector('#list').append(card);
 }
 count();document.querySelector('#save').disabled=false;
}).catch(()=>document.querySelector('#status').textContent='Could not load this batch. Check the terminal.');
document.querySelector('#save').onclick=async()=>{
 const button=document.querySelector('#save');button.disabled=true;
 const status=document.querySelector('#status');status.style.color='';
 status.textContent=willPublish?'Saving selection and publishing? Keep this tab open.':'Saving selection locally?';
 button.textContent=willPublish?'Publishing?':'Saving?';
 try{
  const response=await fetch('/save',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({token,approved:[...document.querySelectorAll('input:checked')].map(e=>e.value)})});
  const result=await response.json();
  if(result.saved&&!response.ok){button.textContent='Not published';status.style.color='#ffb4ab';status.setAttribute('role','alert');status.textContent=result.error;return}
  if(!response.ok)throw Error();
  button.textContent=result.published?'Published':'Saved locally';
  status.style.color=result.published?'#c5e791':'#e6c68c';
  status.textContent=result.published?'Published successfully: '+result.approvedCount+' selected highlights. Reload the website.':
    'Selection saved locally only. Nothing uploaded. Run the publish command when ready.';
 }catch{button.textContent='Check publication';status.style.color='#ffb4ab';status.setAttribute('role','alert');status.textContent='Connection lost. Publication is NOT confirmed. Check the terminal or batch receipt before retrying; your selection may already be saved.'}
};
</script></html>"""


def create_server(directory, batch, publisher=None):
    rows = candidate_rows(batch)
    token = secrets.token_urlsafe(32)
    saved = threading.Event()
    submission = threading.Lock()
    approved = []
    if (directory / 'review.json').exists():
        previous = json.loads((directory / 'review.json').read_text(encoding='utf-8'))
        if previous['candidateIds'] == [h['id'] for h in rows]: approved = previous['approvedIds']

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args): pass

        def allowed(self):
            host = f'127.0.0.1:{self.server.server_port}'
            return self.headers.get('Host') == host and self.headers.get('Origin', f'http://{host}') == f'http://{host}'

        def reply(self, data, content_type='application/json', status=200):
            self.send_response(status); self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(len(data))); self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff'); self.end_headers(); self.wfile.write(data)

        def do_GET(self):
            if not self.allowed(): self.send_error(403); return
            if self.path == '/': self.reply(PAGE.encode(), 'text/html; charset=utf-8'); return
            if self.path == '/data': self.reply(json.dumps(dict(rows=rows, token=token, approved=approved, progress=batch_progress(batch), willPublish=publisher is not None)).encode()); return
            match = re.fullmatch(r'/(clip|poster)/(\d+)', self.path)
            if not match or int(match[2]) >= len(rows): self.send_error(404); return
            prefix = 'clips/' if match[1] == 'clip' else 'posters/'
            row = rows[int(match[2])]
            name = next((n for n in row['objects'] if n.startswith(prefix)), None)
            if name is None: self.send_error(404); return
            path = media_path(directory, name)
            if not path.is_file(): self.send_error(404); return
            size = path.stat().st_size; start, end = 0, size-1
            partial = self.headers.get('Range')
            if partial:
                bounds = re.fullmatch(r'bytes=(\d+)-(\d*)', partial)
                if not bounds: self.send_error(416); return
                start = int(bounds[1]); end = min(int(bounds[2]) if bounds[2] else end, end)
                if start > end: self.send_error(416); return
            self.send_response(206 if partial else 200)
            self.send_header('Content-Type', 'video/mp4' if match[1] == 'clip' else 'image/jpeg')
            self.send_header('Accept-Ranges', 'bytes'); self.send_header('Content-Length', str(end-start+1))
            if partial: self.send_header('Content-Range', f'bytes {start}-{end}/{size}')
            self.end_headers()
            try:
                with path.open('rb') as stream:
                    stream.seek(start); remaining = end-start+1
                    while remaining:
                        data = stream.read(min(65536, remaining))
                        if not data: break
                        self.wfile.write(data); remaining -= len(data)
            except (BrokenPipeError, ConnectionResetError): pass

        def do_POST(self):
            if not self.allowed() or self.path != '/save': self.send_error(403); return
            try:
                length = int(self.headers.get('Content-Length', 0))
                if not 0 < length < 100_000: raise ValueError('Invalid body')
                data = json.loads(self.rfile.read(length))
                if not secrets.compare_digest(str(data.get('token', '')), token): self.send_error(403); return
                if not isinstance(data.get('approved'), list): raise ValueError('Invalid selection')
            except (ValueError, TypeError): self.send_error(400); return
            if not submission.acquire(blocking=False): self.send_error(409); return
            try:
                if saved.is_set(): self.send_error(409); return
                try:
                    save_review(directory, batch, data['approved'])
                except (ValueError, TypeError): self.send_error(400); return
                except OSError: self.send_error(500, 'Could not save selection locally'); return
                try:
                    if publisher is not None: publisher()
                except Exception as error:
                    self.server.publication_error = error
                    login = ' Google/Firebase login is unavailable; run firebase login --reauth.' if 'Google login unavailable' in str(error) else ''
                    message = ('Selection saved, but publication FAILED. Uploads may be partial; publication is not confirmed.'
                               + login + ' See the terminal error, then retry with -Action publish -Batch "' + str(directory) + '". No re-analysis is needed.')
                    self.reply(json.dumps(dict(saved=True, published=False, error=message)).encode(), status=502)
                else:
                    self.reply(json.dumps(dict(saved=True, published=publisher is not None, approvedCount=len(data['approved']))).encode())
                finally:
                    # Finish only after the publication result has been sent to
                    # the browser, not immediately after saving the selection.
                    saved.set()
            finally: submission.release()

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    server.publication_error = None
    return server, saved


def review_batch(directory, batch, publisher=None):
    server, saved = create_server(directory, batch, publisher=publisher)
    thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
    url = f'http://127.0.0.1:{server.server_port}/'
    print(f'Review: {url}\nSelect clips and Save selection. Ctrl+C keeps this batch for later.', flush=True)
    webbrowser.open(url)
    try:
        while not saved.wait(.5): pass
    finally: server.shutdown(); server.server_close(); thread.join()
    if server.publication_error is not None: raise server.publication_error
