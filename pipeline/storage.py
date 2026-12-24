"""Two buckets: public media/feed and private persistent processing state."""
from datetime import datetime, timezone
import json
import os
import re
from urllib.parse import quote

PREFIXES = ('clips/', 'posters/', 'players/')


def same_shot(a, b):
    if a['id'] == b['id']: return True
    if a.get('videoId') != b.get('videoId') or not a.get('videoId'): return False
    def event(row):
        if row.get('eventSeconds') is not None: return float(row['eventSeconds'])
        match = re.fullmatch(re.escape(row['videoId']) + r'-(\d+)', row['id'])
        return int(match[1])/1000 if match else None
    ta, tb = event(a), event(b)
    if ta is None or tb is None or abs(ta-tb)>2: return False
    sa, sb = a.get('startSeconds'), b.get('startSeconds')
    da, db = a.get('duration', 0), b.get('duration', 0)
    if sa is None or sb is None or min(da,db)<=0: return False
    return max(0, min(sa+da,sb+db)-max(sa,sb)) >= min(da,db)*.65


def merge_highlights(old, incoming):
    """Merge reruns without duplicating the same event at shifted timestamps."""
    merged, replaced = list(old), []
    for row in incoming:
        matches = [h for h in merged if same_shot(h, row)]
        # Keep explicitly verified examples over later heuristic detections.
        if any(h.get('verification') == 'user-confirmed-bank' for h in matches) and row.get('verification') != 'user-confirmed-bank':
            replaced.append(row)
            continue
        replaced.extend(matches)
        merged = [h for h in merged if h not in matches] + [row]
    return merged, replaced


def publishable_rows(old, incoming):
    """Protect confirmed media bytes as well as their feed metadata."""
    protected = [h for h in old if h.get('verification') == 'user-confirmed-bank']
    return [h for h in incoming if h.get('verification') == 'user-confirmed-bank'
            or not any(same_shot(h, previous) for previous in protected)]


def retain(highlights, max_count, max_bytes, max_age_days=60, now=None):
    now = now or datetime.now(timezone.utc)
    unique = {h['id']: h for h in highlights}
    ordered = sorted(unique.values(), key=lambda h: (h['playedAt'], h.get('startSeconds', 0)), reverse=True)
    kept, removed, used = [], [], 0
    for h in ordered:
        played = h['playedAt']
        if len(played) == 4: played += '-01-01'
        date = datetime.fromisoformat(played.replace('Z', '+00:00'))
        if date.tzinfo is None: date = date.replace(tzinfo=timezone.utc)
        age = (now - date).days
        size = h['mediaBytes']
        if (max_age_days and age > max_age_days) or len(kept) >= max_count or used + size > max_bytes:
            removed.append(h)
        else:
            kept.append(h); used += size
    return kept, removed


class CloudStore:
    def __init__(self, credentials=None):
        from google.cloud import storage
        self.client = storage.Client(project=os.environ['GCP_PROJECT_ID'], credentials=credentials)
        self.media = self.client.bucket(os.environ['MEDIA_BUCKET'])
        self.state = self.client.bucket(os.environ['STATE_BUCKET'])
        if not self.media.name.endswith('-obk-highlights') or not self.state.name.endswith('-obk-highlight-state'):
            raise ValueError('Refusing to operate on buckets outside this application')

    def url(self, name):
        return f'https://storage.googleapis.com/{self.media.name}/{quote(name, safe="/")}'

    def read(self, name, private=False, default=None):
        from google.api_core.exceptions import NotFound
        blob = (self.state if private else self.media).blob(name)
        try: return json.loads(blob.download_as_text())
        except NotFound: return default

    def write(self, name, value, private=False):
        blob = (self.state if private else self.media).blob(name)
        blob.cache_control = 'no-cache, max-age=0'
        blob.upload_from_string(json.dumps(value, ensure_ascii=False, allow_nan=False), content_type='application/json; charset=utf-8')

    def upload(self, name, path, content_type):
        if not name.startswith((*PREFIXES, 'music/')) or '..' in name: raise ValueError('Unexpected object prefix')
        blob = self.media.blob(name); blob.cache_control = 'public, max-age=86400'
        blob.upload_from_filename(str(path), content_type=content_type, checksum='auto')
        return self.url(name)

    def delete(self, name):
        from google.api_core.exceptions import NotFound
        if not name.startswith(PREFIXES) or '..' in name: raise ValueError('Unexpected removal target')
        try: self.media.blob(name).delete()
        except NotFound: pass

    def publish(self, rows, ledger, config):
        old = self.read('feed.json', default={'highlights': []})
        merged, replaced = merge_highlights(old['highlights'], rows)
        kept, removed = retain(merged, config['maxHighlights'], config['maxMediaBytes'], config['maxAgeDays'])
        removed.extend(replaced)
        now = datetime.now(timezone.utc).isoformat()
        self.write('feed.json', dict(schemaVersion=1, updatedAt=now, musicUrl=config.get('musicUrl'),
            highlights=kept, retention=dict(maxHighlights=config['maxHighlights'], maxBytes=config['maxMediaBytes'])))
        # The feed never refers to objects removed below. Save tombstones before
        # deletion so a rerun cannot resurrect retained-out recordings.
        self.write('processing/state.json', ledger, private=True)
        live = {name for h in kept for name in h.get('objects', [])}
        # Include abandoned uploads from crashed jobs. New uploads get a one-hour
        # grace period; normal feed-removed objects can be removed immediately.
        removed_names = {name for h in removed for name in h.get('objects', [])}
        for blob in self.client.list_blobs(self.media):
            if not blob.name.startswith(PREFIXES) or blob.name in live: continue
            if blob.name in removed_names or (blob.time_created and (datetime.now(timezone.utc) - blob.time_created).total_seconds() > 3600):
                self.delete(blob.name)
        return len(kept)
