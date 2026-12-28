"""GitHub stages: discover -> parallel video workers -> one feed publisher."""
from __future__ import annotations
import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import gzip
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import traceback
import urllib.request

from pipeline import discovery
from pipeline.storage import CloudStore

ROOT = Path(__file__).resolve().parents[1]


def now(): return datetime.now(timezone.utc).isoformat()


def run_id():
    value = os.environ.get('PIPELINE_RUN_ID', 'local')
    if not value.replace('-', '').replace('_', '').isalnum(): raise ValueError('Invalid run ID')
    return value


def config(): return json.loads((ROOT / 'pipeline/config.json').read_text(encoding='utf-8'))


def discover_stage(store, cfg, max_videos=None):
    matches = discovery.discover(cfg)
    ledger = store.read('processing/state.json', private=True, default={'videos': {}})
    eligible = []
    for match in matches:
        previous = ledger['videos'].get(match['videoId'], {})
        if previous.get('status') == 'complete': continue
        if previous.get('retryAfter', '') > now(): continue
        if (match.get('duration') or 0) > cfg['maxVideoSeconds']: continue
        eligible.append(match)
    selected = eligible[:max_videos or cfg['maxVideosPerRun']]
    manifest = dict(schemaVersion=1, runId=run_id(), discoveredAt=now(), matches=selected)
    store.write(f'processing/runs/{run_id()}/manifest.json', manifest, private=True)
    matrix = {'include': [{'videoId': m['videoId']} for m in selected]}
    if path := os.environ.get('GITHUB_OUTPUT'):
        with open(path, 'a', encoding='utf-8') as output:
            output.write('matrix=' + json.dumps(matrix, separators=(',', ':')) + '\n')
            output.write('has_work=' + str(bool(selected)).lower() + '\n')
    print(json.dumps(dict(discovered=len(matches), queued=len(selected), videos=[m['videoId'] for m in selected])))


def download(match, destination, cfg):
    import yt_dlp
    from pipeline.youtube_session import cookie_file, authentication_hint
    session = cookie_file()
    opts = dict(format=f"bv[height<={cfg['maxDownloadHeight']}][ext=mp4]/b[height<={cfg['maxDownloadHeight']}][ext=mp4]/bv[height<={cfg['maxDownloadHeight']}]/b[height<={cfg['maxDownloadHeight']}]",
        outtmpl=str(destination / 'source.%(ext)s'), noplaylist=True, quiet=True, no_warnings=False,
        retries=5, fragment_retries=5, socket_timeout=45, concurrent_fragment_downloads=2,
        js_runtimes={'node': {}}, remote_components={'ejs:github'},
        match_filter=lambda info, *, incomplete: 'Live broadcasts are not processed' if info.get('is_live') else None)
    if session: opts['cookiefile'] = str(session)
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(match['sourceUrl'], download=False)
            if info.get('is_live') or info.get('live_status') == 'is_upcoming': raise ValueError('Recording is not complete')
            if not info.get('duration') or info['duration'] > cfg['maxVideoSeconds']: raise ValueError('Recording duration exceeds the processing limit')
            ydl.download([match['sourceUrl']])
    except yt_dlp.utils.DownloadError as error:
        message = str(error).lower()
        if any(s in message for s in ('not a bot', 'sign in', 'sign-in', 'login required', 'cookies are no longer valid')):
            raise RuntimeError(authentication_hint(bool(session))) from None
        raise
    files = [p for p in destination.glob('source.*') if p.suffix in ('.mp4', '.webm', '.mkv')]
    if len(files) != 1: raise ValueError('Expected one downloaded recording')
    return files[0]


def player_image(store, player, directory):
    url = player.get('imageUrl')
    if not url or not url.startswith('https://img.cuescore.com/'): return player, None
    try:
        import cv2
        import numpy as np
        request = urllib.request.Request(url, headers={'User-Agent': 'OBK-Highlights/1.0'})
        with urllib.request.urlopen(request, timeout=20) as response:
            if response.url.split('/')[2] != 'img.cuescore.com': raise ValueError('Unexpected image redirect')
            data = response.read(5_000_001)
        if len(data) > 5_000_000: raise ValueError('Oversized profile image')
        image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
        if image is None: raise ValueError('Not an image')
        h, w = image.shape[:2]; side = min(h, w)
        image = image[(h-side)//2:(h+side)//2, (w-side)//2:(w+side)//2]
        target = directory / ('player-' + hashlib.sha256(player['id'].encode()).hexdigest()[:12] + '.jpg')
        cv2.imwrite(str(target), cv2.resize(image, (160, 160)), [cv2.IMWRITE_JPEG_QUALITY, 88])
        name = 'players/' + hashlib.sha256(data).hexdigest()[:24] + '.jpg'
        return dict(player, imageUrl=store.upload(name, target, 'image/jpeg')), name
    except (OSError, ValueError) as error:
        print('Profile image unavailable; using person icon:', player['name'], type(error).__name__)
        return dict(player, imageUrl=None), None


def export_clip(source, result, pot, corners, directory, identity):
    from pipeline import camera, tracker
    extractor = tracker.load_extractor(ROOT / 'pipeline/vendor')
    info = extractor.probe(source)
    # Segmentation can start late. Preserve the actual stroke, including when
    # the cue was lost, and show the pre-strike raised-cue evidence for review.
    beginnings = [result['motionStart']]
    beginnings.extend(pot[key] for key in ('cueStart', 'objectStart') if pot.get(key) is not None)
    beginnings.extend(frame['time'] for frame in pot.get('jumpEvidence', {}).get('frames', []))
    start = max(0, min(beginnings) - 1.5)
    end = min(info['duration'], max(pot['time'] + 1.4, result['motionStart'] + 2.5), result['motionEnd'] + .6)
    if not 2 < end - start < 25: raise ValueError('Invalid highlight duration')
    x0, y0, x1, y1 = camera.crop_bounds(corners, info['width'], info['height'])
    video = directory / f'{identity}.mp4'; poster = directory / f'{identity}.jpg'
    subprocess.run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-nostdin', '-y', '-ss', str(start), '-i', str(source), '-t', str(end-start),
        '-map', '0:v:0', '-an', '-vf', f'crop={x1-x0}:{y1-y0}:{x0}:{y0},scale=960:-2', '-c:v', 'libx264',
        '-preset', 'veryfast', '-crf', '21', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', str(video)], check=True)
    subprocess.run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-nostdin', '-y', '-i', str(video), '-frames:v', '1', '-q:v', '2', str(poster)], check=True)
    return video, poster, start, end


def choose_proposals(proposals, cfg, for_review=False):
    """Review all qualifying shots; cap only unattended automatic selection."""
    limit = None if for_review else cfg['maxHighlightsPerMatch']
    chosen, times = [], []
    for result, pot in sorted(proposals, key=lambda p: p[1]['score'], reverse=True):
        if any(abs(pot['time'] - t) < 8 for t in times): continue
        chosen.append((result, pot)); times.append(pot['time'])
        if limit is not None and len(chosen) >= limit: break
    return chosen


def analyze_match(store, match, directory, cfg, local_source=None, local_report=None, local_corners=None, for_review=False):
    from pipeline import camera, tracker
    from pipeline.selection import automatic_highlights, review_highlights
    cv2 = __import__('cv2'); cv2.setNumThreads(2)
    source = Path(local_source).resolve() if local_source else download(match, directory, cfg)
    extractor = tracker.load_extractor(ROOT / 'pipeline/vendor')
    info = extractor.probe(source)
    corners = local_corners or camera.calibrate(source, info['duration'], directory)
    tracker.write_json(directory / 'camera.json', dict(corners=corners, sourceSize=[info['width'], info['height']]))
    if local_report:
        report = json.loads(Path(local_report).read_text(encoding='utf-8'))
    else:
        report = extractor.analyze(source, directory, info, extractor.Settings(sample_fps=6, analysis_width=960,
            min_clear_fraction=cfg.get('segmentationMinClearFraction', .82)), corners)
        extractor.assign_folders(report, 0)
    tracker.write_json(directory / 'shots.json', report)
    if not report['shots']:
        raise ValueError('No shots detected: analysis/calibration needs retry; recording will NOT be marked completed')
    settings = dict(source=source, toolsRoot=ROOT / 'pipeline/vendor', tableCorners=corners,
                    analysisWidth=960, sampleFps=30, maxClipSeconds=25, forReview=for_review)
    proposals, diagnostics = [], []
    for i, shot in enumerate(report['shots']):
        result = tracker.analyze_shot(settings, extractor, shot)
        diagnostics.append(result)
        select = review_highlights if for_review else automatic_highlights
        for pot in select(result, min_object_pocket_distance=cfg.get('minObjectPocketDistance', .30)): proposals.append((result, pot))
        if i % 10 == 0: print(f"{match['videoId']}: tracked {i+1}/{len(report['shots'])} shots; {len(proposals)} qualifying", flush=True)
    with gzip.open(directory / 'tracks.json.gz', 'wt', encoding='utf-8') as stream:
        json.dump(diagnostics, stream, separators=(',', ':'), allow_nan=False)
    tracker.write_json(directory / 'analysis.json', dict(version=cfg['pipelineVersion'],
        selectionMode='review' if for_review else 'automatic',
        results=[{k:v for k,v in r.items() if k!='tracks'} for r in diagnostics]))
    # At most one highlight per shot, with a gap to avoid overlapping same-shot pots.
    chosen = choose_proposals(proposals, cfg, for_review=for_review)
    players, image_objects = [], []
    if chosen:
        for player in match['players']:
            profile, name = player_image(store, player, directory); players.append(profile)
            if name: image_objects.append(name)
    rows = []
    for result, pot in chosen:
        identity = match['videoId'] + '-' + str(round(pot['time'] * 1000))
        video, poster, start, end = export_clip(source, result, pot, corners, directory, identity)
        vn, pn = f'clips/{identity}.mp4', f'posters/{identity}.jpg'
        video_url = store.upload(vn, video, 'video/mp4')
        poster_url = store.upload(pn, poster, 'image/jpeg')
        rows.append(dict(id=identity, videoId=match['videoId'], videoUrl=video_url, posterUrl=poster_url,
            players=players, tags=pot['tags'], duration=round(end-start, 3), startSeconds=round(start, 3),
            sourceUrl=match['sourceUrl'] + '&t=' + str(int(start)), matchUrl=match['matchUrl'],
            tournament=match['tournament'], tournamentId=match['tournamentId'], playedAt=match['playedAt'],
            createdAt=now(), selection='needs-review' if for_review else 'automatic', pipelineVersion=cfg['pipelineVersion'],
            reviewWarnings=pot.get('reviewWarnings', []),
            objects=[vn, pn] + image_objects,
            mediaBytes=video.stat().st_size + poster.stat().st_size + sum(p.stat().st_size for p in directory.glob('player-*.jpg')),
            evidence=dict(score=pot['score'], cueDistance=pot['cueDistance'], objectDistance=pot['objectDistance'], cutAngle=pot['cutAngle'],
                objectInitial=pot['objectInitial'], clearFraction=result['clearFraction'],
                **({'jump': pot['jumpEvidence']} if pot.get('jumpEvidence') else {}))))
    return rows


def process_stage(store, cfg, video_id):
    if not discovery.VIDEO_ID.fullmatch(video_id): raise ValueError('Invalid video ID')
    manifest = store.read(f'processing/runs/{run_id()}/manifest.json', private=True)
    match = next(m for m in manifest['matches'] if m['videoId'] == video_id)
    directory = ROOT / '.work' / video_id; directory.mkdir(parents=True, exist_ok=True)
    began = time.monotonic()
    result = dict(videoId=video_id, status='failed', attemptedAt=now(), pipelineVersion=cfg['pipelineVersion'])
    try:
        rows = analyze_match(store, match, directory, cfg)
        result.update(status='complete', highlights=rows, completedAt=now())
    except Exception as error:
        traceback.print_exc()
        result.update(error=str(error)[:1500], retryAfter=(datetime.now(timezone.utc) + timedelta(hours=20)).isoformat())
    finally:
        result['elapsedSeconds'] = round(time.monotonic() - began, 1)
        (directory / 'status.json').write_text(json.dumps(result, ensure_ascii=False, allow_nan=False), encoding='utf-8')
        # Keep metadata for the workflow artifact, remove only this worker's raw
        # download and generated local clips after cloud upload/report persistence.
        try:
            store.write(f'processing/runs/{run_id()}/{video_id}.json', result, private=True)
        finally:
            for path in directory.iterdir():
                if path.is_file() and path.suffix in ('.mp4', '.webm', '.mkv', '.part', '.ytdl'): path.unlink()
    print(json.dumps({k: v for k, v in result.items() if k != 'highlights'}), flush=True)
    if result['status'] != 'complete': raise RuntimeError('Video processing failed; a retry is recorded')


def publish_stage(store, cfg):
    manifest = store.read(f'processing/runs/{run_id()}/manifest.json', private=True)
    ledger = store.read('processing/state.json', private=True, default={'videos': {}})
    rows, failed = [], 0
    for match in manifest['matches']:
        result = store.read(f"processing/runs/{run_id()}/{match['videoId']}.json", private=True)
        if not result:
            result = dict(status='failed', error='Worker was interrupted', attemptedAt=now(), retryAfter=(datetime.now(timezone.utc) + timedelta(hours=20)).isoformat())
        if result['status'] == 'complete': rows.extend(result.get('highlights', []))
        else: failed += 1
        ledger['videos'][match['videoId']] = {k: v for k, v in result.items() if k != 'highlights'}
    count = store.publish(rows, ledger, cfg)
    summary = f"Published {len(rows)} new highlights; {count} retained; {failed} video workers need retry."
    print(summary)
    if path := os.environ.get('GITHUB_STEP_SUMMARY'):
        with open(path, 'a', encoding='utf-8') as output: output.write(summary + '\n')
    # Explicit failure makes missed downloads/selection crashes visible in Actions.
    if failed: raise RuntimeError(summary)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stage', choices=['discover', 'process', 'publish'])
    parser.add_argument('--max-videos', type=int)
    parser.add_argument('--video-id')
    args = parser.parse_args(); cfg = config(); store = CloudStore()
    if args.stage == 'discover': discover_stage(store, cfg, args.max_videos)
    elif args.stage == 'process': process_stage(store, cfg, args.video_id)
    else: publish_stage(store, cfg)


if __name__ == '__main__': main()
