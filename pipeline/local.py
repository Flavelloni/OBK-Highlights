"""Manually discover, stage, optionally review, and publish from this computer."""
from __future__ import annotations
import argparse
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import json
import mimetypes
import os
from pathlib import Path
import re
import shutil
import sys
import uuid

from pipeline import discovery
from pipeline.run import ROOT, analyze_match, config, now
from pipeline.storage import CloudStore, publishable_rows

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


def batch_progress(batch):
    ids = [m['videoId'] for m in batch.get('matches', [])] or list(batch['results'])
    states = [batch['results'].get(v, {}).get('status') for v in ids]
    return dict(total=len(ids), completed=states.count('complete'), failed=states.count('failed'),
                notAttempted=sum(s not in ('complete', 'failed') for s in states), candidates=len(candidate_rows(batch)))


def progress_text(batch):
    p = batch_progress(batch)
    return (f"{p['completed']}/{p['total']} recordings completed; {p['failed']} failed; "
            f"{p['notAttempted']} not attempted; {p['candidates']} candidate clips")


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


def cleanup_published_batch(directory):
    """Remove generated bulk files only after durable, fully successful publication.

    Keep batch/review receipts and compact JSON diagnostics for history and
    reprocessing. Never follow directory junctions/symlinks or clean failed work.
    """
    directory, batch = load_batch(directory)
    if directory.parent != BATCHES.resolve(): raise ValueError('Cleanup requires a direct batch folder')
    video_ids = {m['videoId'] for m in batch['matches']}
    if (not batch.get('publishedAt') or not video_ids
            or any(batch['results'].get(v, {}).get('status') != 'complete' for v in video_ids)):
        return 0
    if batch.get('cleanedAt'): return 0

    def link(path):
        return path.is_symlink() or (hasattr(path, 'is_junction') and path.is_junction())

    targets = []
    for parent, dirs, files in os.walk(directory, followlinks=False):
        parent = Path(parent)
        dirs[:] = [d for d in dirs if not link(parent / d) and (parent / d).resolve().is_relative_to(directory)]
        for name in files:
            path = parent / name
            if link(path) or not path.resolve().is_relative_to(directory): continue
            parts = path.relative_to(directory).parts
            media = (len(parts) >= 3 and parts[0] == 'media' and parts[1] in ('clips', 'posters', 'players')
                     and path.suffix.lower() in ('.mp4', '.webm', '.mkv', '.jpg', '.jpeg', '.png'))
            worker = (len(parts) == 2 and parts[0] in video_ids and (
                name in ('motion.csv', 'tracks.json.gz', 'table-preview.jpg')
                or (name.startswith(('source.', 'player-', parts[0] + '-'))
                    and path.suffix.lower() in ('.mp4', '.webm', '.mkv', '.part', '.ytdl', '.jpg', '.jpeg', '.png'))))
            calibration = (len(parts) == 3 and parts[0] in video_ids and parts[1] == 'calibration-debug'
                and re.fullmatch(r'(?:frame-\d{2}\.jpg|mask-\d{2}\.png|consensus\.png|fitted\.jpg)', name))
            if media or worker or calibration: targets.append(path)
    removed, errors = 0, 0
    for path in targets:
        try:
            if link(path) or not path.resolve().is_relative_to(directory):
                raise ValueError('Cleanup target changed or escaped the batch')
            size = path.stat().st_size
            path.unlink()
            removed += size
        except OSError as error:
            errors += 1
            print(f'Cleanup deferred for {path.name}: {error}')
    if not errors:
        batch.update(cleanedAt=now(), cleanupBytes=batch.get('cleanupBytes', 0) + removed)
        write_json(directory / 'batch.json', batch)
    if removed: print(f'Cleaned {removed / 1024**2:.1f} MiB from {directory.name}; small JSON receipts/reports kept.')
    return removed


def cleanup_completed_batches():
    removed = 0
    for path in sorted(BATCHES.iterdir()):
        if not path.is_dir() or path.is_symlink() or (hasattr(path, 'is_junction') and path.is_junction()): continue
        if not (path / 'batch.json').is_file(): continue
        try: removed += cleanup_published_batch(path)
        except (OSError, ValueError, KeyError) as error:
            print(f'Cleanup skipped for {path.name}: {error}')
    return removed


def player_query(value):
    value = ' '.join(discovery.clean_text(str(value)).split())
    if not value: raise ValueError('Player must be a full name or Cuescore ID, not blank')
    return value


def filter_player_matches(matches, queries):
    """Select match participants, not an inferred shooter; preserve feed order."""
    if not queries: return matches
    queries = [player_query(query) for query in queries]
    def keys(match):
        return {' '.join(discovery.clean_text(str(player[key])).split()).casefold()
                for player in match.get('players', []) for key in ('name', 'id')
                if player.get(key) is not None}
    participants = [keys(match) for match in matches]
    available = set().union(*participants)
    missing = [query for query in queries if query.casefold() not in available]
    if missing:
        raise ValueError('No match participant found for: ' + ', '.join(missing)
            + '. Use the full SportBlox name or Cuescore ID. Only configured recent tournaments are searched; no downloads started.')
    requested = {query.casefold() for query in queries}
    return [match for match, people in zip(matches, participants) if people & requested]


def stage_batch(cloud, cfg, max_videos, matches=None, reprocess=False, for_review=True, player_filters=None):
    matches = discovery.discover(cfg) if matches is None else matches
    player_filters = [player_query(query) for query in player_filters or []]
    matches = filter_player_matches(matches, player_filters)
    if player_filters:
        print('Player filter (match participants): ' + ', '.join(player_filters)
              + f'; {len(matches)} matching recordings discovered.', flush=True)
    ledger = cloud.read('processing/state.json', private=True, default={'videos': {}})
    # A deliberate local run can retry failed GitHub downloads immediately.
    selected = [m for m in matches if (reprocess or ledger['videos'].get(m['videoId'], {}).get('status') != 'complete')
                and (m.get('duration') or 0) <= cfg['maxVideoSeconds']][:max_videos]
    if not selected:
        print('No new eligible recordings. Website unchanged.'); return None
    directory = BATCHES / (datetime.now().strftime('%Y%m%d-%H%M%S') + '-' + uuid.uuid4().hex[:6])
    directory.mkdir(parents=True)
    batch = dict(schemaVersion=1, createdAt=now(), config=cfg, matches=selected, results={},
                 reprocess=reprocess, selectionMode='review' if for_review else 'automatic', playerFilters=player_filters)
    write_json(directory / 'batch.json', batch)
    print(f'Batch: {directory}', flush=True)
    process_batch(cloud, directory, batch)
    return directory


def process_batch(cloud, directory, batch):
    """Resume only incomplete videos. Abort on the FIRST failure, before uploads."""
    cfg = batch['config']
    batch.setdefault('selectionMode', 'review')
    for index, match in enumerate(batch['matches']):
        video_id = match['videoId']
        if batch['results'].get(video_id, {}).get('status') == 'complete': continue
        work = directory / video_id; work.mkdir(exist_ok=True)
        print(f"[{index+1}/{len(batch['matches'])}] {match['tournament']}: " + ' vs '.join(p['name'] for p in match['players']), flush=True)
        result = dict(status='failed', attemptedAt=now(), pipelineVersion=cfg['pipelineVersion'])
        try:
            rows = analyze_match(StagingStore(directory, cloud), match, work, cfg,
                for_review=batch.get('selectionMode') != 'automatic')
            result.update(status='complete', highlights=rows, completedAt=now())
        except Exception as error:
            message = re.sub(r'\x1b\[[0-9;]*[A-Za-z]', '', str(error))[:1500]
            result.update(error=message, errorType=type(error).__name__,
                retryAfter=(datetime.now(timezone.utc)+timedelta(hours=20)).isoformat())
        finally:
            batch['results'][video_id] = result
            batch['progress'] = batch_progress(batch)
            if result['status'] != 'complete':
                batch.update(stoppedAt=now(), stoppedVideoId=video_id)
            write_json(directory / 'batch.json', batch)
            # Only this batch's disposable downloaded recording, not staged clips.
            for path in work.glob('source.*'):
                if path.is_file() and path.suffix in ('.mp4', '.webm', '.mkv', '.part', '.ytdl'): path.unlink()
        if result['status'] != 'complete':
            raise RuntimeError(f"First failure: {video_id}: {result.get('error', 'Processing interrupted')}.\n"
                f"BATCH STOPPED: {progress_text(batch)}. Nothing uploaded or published.\n"
                f"Completed local work is preserved. After resolving the error, resume with:\n"
                f'.\\update-highlights.ps1 -Action resume -Batch "{directory}"')
    batch.pop('stoppedAt', None); batch.pop('stoppedVideoId', None)
    batch['progress'] = batch_progress(batch)
    write_json(directory / 'batch.json', batch)
    print(f'Analysis finished: {progress_text(batch)}. No uploads yet.', flush=True)


def publish_batch(cloud, directory, batch, skip_review=False):
    if batch.get('publishedAt'):
        p = batch_progress(batch)
        if p['completed'] != p['total']:
            raise ValueError(f'This older batch was only partially processed: {progress_text(batch)}. '
                             'Its publication marker does not mean all recordings completed. Explicit reprocessing is required.')
        cleanup_published_batch(directory)
        print('This batch was already published.'); return
    progress = batch_progress(batch)
    if progress['completed'] != progress['total']:
        raise ValueError(f'Cannot publish an incomplete batch: {progress_text(batch)}. '
                         'Nothing uploaded. Use -Action resume to retry failed/unprocessed recordings.')
    rows = approved_rows(directory, batch, skip_review)
    feed = cloud.read('feed.json', default={'highlights': []})
    rows = publishable_rows(feed.get('highlights', []), rows)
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
    try: cleanup_published_batch(directory)
    except (OSError, ValueError, KeyError) as error: print(f'Published successfully; local cleanup will retry later: {error}')


def local_store():
    from pipeline.local_auth import credentials
    for key, value in DEFAULTS.items(): os.environ.setdefault(key, value)
    return CloudStore(credentials=credentials())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['update', 'reprocess', 'resume', 'review', 'publish', 'check', 'check-cookies', 'cleanup'])
    parser.add_argument('--cookies-file', type=Path, help='Authorized Netscape export outside the repository; never saved in batch metadata')
    parser.add_argument('--max-videos', type=int, default=20, choices=range(1, 21))
    parser.add_argument('--batch', type=Path, action='append', default=[])
    parser.add_argument('--player', type=player_query, action='append', default=[],
                        help='Update only: exact full participant name or Cuescore ID; repeat to match any selected player')
    parser.add_argument('--skip-review', action='store_true')
    args = parser.parse_args()
    if args.player and args.action != 'update':
        parser.error('--player is only supported with update. Resume keeps the saved batch and its player selection unchanged.')
    if args.cookies_file is not None: os.environ['YOUTUBE_COOKIES_FILE'] = str(args.cookies_file.resolve())
    if args.action in ('update', 'reprocess', 'resume', 'check-cookies'):
        from pipeline.youtube_session import cookie_file
        session = cookie_file()
        if args.action == 'check-cookies':
            if not session: raise ValueError('No cookie file configured. Pass -CookiesFile with the path to your export.')
            print('Cookie export format, YouTube domains and expiry checked locally. No cookie values displayed. '
                  'No network requests made; this does not prove YouTube will accept the session.')
            return
    if args.skip_review and args.action not in ('update', 'reprocess', 'resume', 'publish'): parser.error('--skip-review does not apply to this action')
    if args.action in ('review', 'publish', 'resume') and len(args.batch) != 1: parser.error('Exactly one --batch is required')
    if args.action == 'reprocess' and not args.batch: parser.error('Give one or more old --batch folders to reprocess')
    if args.action == 'cleanup' and args.batch: parser.error('cleanup scans finished batches; no --batch is needed')
    with exclusive_update():
        if args.action == 'cleanup':
            removed = cleanup_completed_batches()
            print(f'Local cleanup finished: {removed / 1024**2:.1f} MiB removed. Pending/failed batches untouched.')
            return
        if args.action == 'check':
            cloud = local_store()
            feed = cloud.read('feed.json', default={'highlights': []})
            cloud.read('processing/state.json', private=True)
            print(f"Google login and both buckets readable. {len(feed['highlights'])} live highlights. No changes made.")
            return
        directory = args.batch[0] if args.batch else None
        if args.action in ('update', 'reprocess'):
            if args.action == 'update' and args.batch: parser.error('Use resume to finish a pending batch or reprocess to analyze old recordings again')
            cleanup_completed_batches()
            pending = [p for p in BATCHES.glob('*/batch.json') if not json.loads(p.read_text(encoding='utf-8')).get('publishedAt')]
            if pending: raise RuntimeError(f'An unfinished batch exists. Resume it with -Action resume -Batch "{pending[0].parent}". Completed recordings will not be processed again.')
            cloud = local_store()
            matches = None
            if args.action == 'reprocess':
                matches = list({m['videoId']:m for path in args.batch for m in load_batch(path)[1]['matches']}.values())
                if len(matches) > args.max_videos: parser.error('Increase --max-videos to include every recording in the chosen batches')
            directory = stage_batch(cloud, config(), args.max_videos, matches=matches,
                reprocess=args.action == 'reprocess', for_review=not args.skip_review, player_filters=args.player)
            if directory is None: return
        directory, batch = load_batch(directory)
        if batch.get('publishedAt'):
            p = batch_progress(batch)
            if p['completed'] != p['total']:
                raise ValueError(f'This older batch was only partially processed: {progress_text(batch)}. '
                                 'It must be explicitly reprocessed; it is not a completed batch.')
            cleanup_published_batch(directory)
            print('This batch was already published.'); return
        if args.action == 'resume':
            if args.skip_review and batch.get('selectionMode') == 'review':
                parser.error('This batch requires review; resume without --skip-review')
            cloud = local_store()
            process_batch(cloud, directory, batch)
        elif args.action == 'review':
            print(f'Reviewing local results: {progress_text(batch)}. This action does not publish.', flush=True)
        if args.action in ('update', 'reprocess', 'resume', 'review') and not args.skip_review and candidate_rows(batch):
            from pipeline.review import review_batch
            # Keep the review request alive until publication succeeds/fails so
            # the browser can distinguish a saved selection from a live feed.
            publisher = (lambda: publish_batch(local_store(), directory, batch)) if args.action != 'review' else None
            review_batch(directory, batch, publisher=publisher)
            return
        if args.action in ('update', 'reprocess', 'resume', 'publish'):
            publish_batch(cloud if args.action in ('update', 'reprocess', 'resume') else local_store(), directory, batch, args.skip_review)


def cli():
    try:
        main()
        return 0
    except KeyboardInterrupt:
        print('\nStopped. Any staged batch is kept for review/publish later.', file=sys.stderr, flush=True)
        return 130
    except Exception as error:
        print(f'ERROR: Update stopped: {error}', file=sys.stderr, flush=True)
        return 1


if __name__ == '__main__': raise SystemExit(cli())
