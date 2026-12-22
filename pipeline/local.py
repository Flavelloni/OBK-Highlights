"""Manually discover, stage, optionally review, and publish from this computer."""
from __future__ import annotations
import argparse
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import json
import mimetypes
import os
from pathlib import Path
import shutil
import uuid

from pipeline import discovery
from pipeline.run import ROOT, analyze_match, config, now
from pipeline.storage import CloudStore

BATCHES = ROOT / '.work' / 'batches'
DEFAULTS = dict(GCP_PROJECT_ID='ballbuddy-97095', MEDIA_BUCKET='ballbuddy-97095-obk-highlights',
                STATE_BUCKET='ballbuddy-97095-obk-highlight-state')


def write_json(path, data):
    path = Path(path)
    temporary = path.with_suffix('.partial')
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')
    temporary.replace(path)


@contextmanager
def exclusive_update():
    BATCHES.mkdir(parents=True, exist_ok=True)
    path = BATCHES.parent / 'local-update.lock'
    try:
        with path.open('x') as stream: stream.write(str(os.getpid()))
    except FileExistsError:
        raise RuntimeError(f'Another local update may be running. If it crashed, verify that process is gone before removing {path}.') from None
    try: yield
    finally: path.unlink(missing_ok=True)


class StagingStore:
    """Same interface as media upload, but no network/cloud mutations."""
    def __init__(self, directory, cloud): self.directory, self.cloud = directory, cloud

    def upload(self, name, path, content_type):
        target = media_path(self.directory, name)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
        return self.cloud.url(name)


def media_path(directory, name):
    if not name.startswith(('clips/', 'posters/', 'players/')) or '..' in name or '\\' in name:
        raise ValueError('Invalid staged media name')
    root = (directory / 'media').resolve()
    path = (root / name).resolve()
    if not path.is_relative_to(root): raise ValueError('Media outside the batch')
    return path


def load_batch(directory):
    directory = Path(directory).resolve()
    if not directory.is_relative_to(BATCHES.resolve()) or directory == BATCHES.resolve():
        raise ValueError('Choose a batch inside this project?s .work/batches folder')
    batch = json.loads((directory / 'batch.json').read_text(encoding='utf-8'))
    if batch.get('schemaVersion') != 1: raise ValueError('Unsupported batch format')
    return directory, batch


def candidate_rows(batch):
    return [h for result in batch['results'].values() if result['status'] == 'complete' for h in result['highlights']]


def save_review(directory, batch, approved):
    ids = [h['id'] for h in candidate_rows(batch)]
    if len(set(approved)) != len(approved) or not set(approved).issubset(ids): raise ValueError('Unknown or duplicate highlight selection')
    write_json(directory / 'review.json', dict(candidateIds=ids, approvedIds=approved, savedAt=now()))


def approved_rows(directory, batch, skip_review=False):
    rows = candidate_rows(batch)
    if skip_review and rows and batch.get('selectionMode') == 'review':
        raise ValueError('These are review-only candidates. Review them, or rerun with -SkipReview to use strict automatic selection.')
    if skip_review: return [dict(h, selection='automatic') for h in rows]
    if not rows: return []
    review = json.loads((directory / 'review.json').read_text(encoding='utf-8'))
    ids = [h['id'] for h in rows]
    if review['candidateIds'] != ids: raise ValueError('Batch changed after review; please review again')
    approved = review['approvedIds']
    if len(set(approved)) != len(approved) or not set(approved).issubset(ids): raise ValueError('Invalid review selection')
    return [dict(h, selection='human-reviewed') for h in rows if h['id'] in approved]


def stage_batch(cloud, cfg, max_videos, matches=None, reprocess=False, for_review=True):
    matches = discovery.discover(cfg) if matches is None else matches
    ledger = cloud.read('processing/state.json', private=True, default={'videos': {}})
    # A deliberate local run can retry failed GitHub downloads immediately.
    selected = [m for m in matches if (reprocess or ledger['videos'].get(m['videoId'], {}).get('status') != 'complete')
                and (m.get('duration') or 0) <= cfg['maxVideoSeconds']][:max_videos]
    if not selected:
        print('No new eligible recordings. Website unchanged.'); return None
    directory = BATCHES / (datetime.now().strftime('%Y%m%d-%H%M%S') + '-' + uuid.uuid4().hex[:6])
    directory.mkdir(parents=True)
    batch = dict(schemaVersion=1, createdAt=now(), config=cfg, matches=selected, results={},
                 reprocess=reprocess, selectionMode='review' if for_review else 'automatic')
    write_json(directory / 'batch.json', batch)
    print(f'Batch: {directory}', flush=True)
    for index, match in enumerate(selected):
        video_id = match['videoId']; work = directory / video_id; work.mkdir()
        print(f"[{index+1}/{len(selected)}] {match['tournament']}: " + ' vs '.join(p['name'] for p in match['players']), flush=True)
        result = dict(status='failed', attemptedAt=now(), pipelineVersion=cfg['pipelineVersion'])
        try:
            rows = analyze_match(StagingStore(directory, cloud), match, work, cfg, for_review=for_review)
            result.update(status='complete', highlights=rows, completedAt=now())
        except Exception as error:
            print(f'{video_id}: {type(error).__name__}: {error}', flush=True)
            result.update(error=str(error)[:1500], retryAfter=(datetime.now(timezone.utc)+timedelta(hours=20)).isoformat())
        finally:
            batch['results'][video_id] = result
            write_json(directory / 'batch.json', batch)
            # Only this batch's disposable downloaded recording, not staged clips.
            for path in work.glob('source.*'):
                if path.is_file() and path.suffix in ('.mp4', '.webm', '.mkv', '.part', '.ytdl'): path.unlink()
    print(f'{len(candidate_rows(batch))} candidates staged locally. No uploads yet.', flush=True)
    return directory


def publish_batch(cloud, directory, batch, skip_review=False):
    if batch.get('publishedAt'):
        print('This batch was already published.'); return
    rows = approved_rows(directory, batch, skip_review)
    # Validate every file BEFORE the first upload, and upload only approved media.
    names = sorted({name for row in rows for name in row['objects']})
    for name in names:
        if not media_path(directory, name).is_file(): raise ValueError(f'Missing staged media: {name}')
    for name in names:
        cloud.upload(name, media_path(directory, name), mimetypes.guess_type(name)[0] or 'application/octet-stream')
    ledger = cloud.read('processing/state.json', private=True, default={'videos': {}})
    approved_ids = {h['id'] for h in rows}
    for video_id, result in batch['results'].items():
        if ledger['videos'].get(video_id, {}).get('status') == 'complete' and not batch.get('reprocess'): continue
        ledger['videos'][video_id] = {k: v for k, v in result.items() if k != 'highlights'}
        ledger['videos'][video_id]['publishedHighlights'] = sum(h['id'] in approved_ids for h in result.get('highlights', []))
    count = cloud.publish(rows, ledger, batch['config'])
    batch.update(publishedAt=now(), publishedIds=sorted(approved_ids))
    write_json(directory / 'batch.json', batch)
    print(f'Published {len(rows)} highlights; {count} retained. Reload the website to see them.')
    if failed := sum(r['status'] != 'complete' for r in batch['results'].values()):
        print(f'{failed} recordings failed and will be retried on your next update.')


def local_store():
    from pipeline.local_auth import credentials
    for key, value in DEFAULTS.items(): os.environ.setdefault(key, value)
    return CloudStore(credentials=credentials())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['update', 'reprocess', 'resume', 'review', 'publish', 'check'])
    parser.add_argument('--max-videos', type=int, default=20, choices=range(1, 21))
    parser.add_argument('--batch', type=Path, action='append', default=[])
    parser.add_argument('--skip-review', action='store_true')
    args = parser.parse_args()
    if args.skip_review and args.action not in ('update', 'reprocess', 'resume', 'publish'): parser.error('--skip-review does not apply to this action')
    if args.action in ('review', 'publish', 'resume') and len(args.batch) != 1: parser.error('Exactly one --batch is required')
    if args.action == 'reprocess' and not args.batch: parser.error('Give one or more old --batch folders to reprocess')
    with exclusive_update():
        if args.action == 'check':
            cloud = local_store()
            feed = cloud.read('feed.json', default={'highlights': []})
            cloud.read('processing/state.json', private=True)
            print(f"Google login and both buckets readable. {len(feed['highlights'])} live highlights. No changes made.")
            return
        directory = args.batch[0] if args.batch else None
        if args.action in ('update', 'reprocess'):
            if args.action == 'update' and args.batch: parser.error('Use resume to finish a pending batch or reprocess to analyze old recordings again')
            pending = [p for p in BATCHES.glob('*/batch.json') if not json.loads(p.read_text(encoding='utf-8')).get('publishedAt')]
            if pending: raise RuntimeError(f'An unpublished batch exists. Resume it with -Action review -Batch "{pending[0].parent}", then -Action publish; do not redownload it.')
            cloud = local_store()
            matches = None
            if args.action == 'reprocess':
                matches = list({m['videoId']:m for path in args.batch for m in load_batch(path)[1]['matches']}.values())
                if len(matches) > args.max_videos: parser.error('Increase --max-videos to include every recording in the chosen batches')
            directory = stage_batch(cloud, config(), args.max_videos, matches=matches,
                reprocess=args.action == 'reprocess', for_review=not args.skip_review)
            if directory is None: return
        directory, batch = load_batch(directory)
        if batch.get('publishedAt'): print('This batch was already published.'); return
        if args.action in ('update', 'reprocess', 'resume', 'review') and not args.skip_review and candidate_rows(batch):
            from pipeline.review import review_batch
            review_batch(directory, batch)
        if args.action in ('update', 'reprocess', 'resume', 'publish'):
            publish_batch(cloud if args.action in ('update', 'reprocess') else local_store(), directory, batch, args.skip_review)


if __name__ == '__main__':
    try: main()
    except KeyboardInterrupt: print('\nStopped. Any staged batch is kept for review/publish later.'); raise SystemExit(130)
    except Exception as error: print(f'Update stopped: {error}'); raise SystemExit(1)
