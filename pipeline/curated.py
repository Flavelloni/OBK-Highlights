"""Stage/publish explicitly user-confirmed examples without marking matches processed.

No downloads, detection overrides or automatic approvals of other candidates.
The manifest is a reproducible edit list; source files remain local and ignored.
"""
import argparse
import json
import re
from pathlib import Path

from pipeline import camera, discovery, tracker
from pipeline.local import StagingStore, exclusive_update, local_store, media_path
from pipeline.run import config, export_clip, now, player_image


def match_metadata(url):
    match = re.fullmatch(re.escape(discovery.ORIGIN) + r'/turneringer/(\d+)/match/(\d+)', url)
    if not match: raise ValueError('Expected a public Sportblox match URL')
    html = discovery.fetch(discovery.ORIGIN + '/turneringer/' + match[1])
    objects = [o for r in discovery.flight_objects(html) for o in discovery.dictionaries(r)]
    tournament = next(o for o in objects if str(o.get('id')) == match[1] and 'startsAt' in o and 'name' in o)
    return [m for m in discovery.parse_matches(html, tournament) if m['matchId'] == match[2]]


def stage(manifest, sources, directory, cloud):
    sources, directory = Path(sources).resolve(), Path(directory).resolve()
    directory.mkdir(parents=True, exist_ok=True)
    staged, rows, metadata, calibrations = StagingStore(directory, cloud), [], {}, {}
    cfg = config()
    for spec in manifest['examples']:
        if spec.get('approval') != 'user-confirmed-bank': raise ValueError('Example lacks explicit user confirmation')
        source = (sources/spec['sourceFile']).resolve()
        if not source.is_relative_to(sources) or not source.is_file(): raise ValueError('Missing or unsafe local source')
        url, video = spec['matchUrl'], spec['videoId']
        if url not in metadata: metadata[url] = match_metadata(url)
        match = next(m for m in metadata[url] if m['videoId'] == video)
        # A stable camera may be calibrated from another section of the SAME
        # recording; never transfer coordinates between different videos.
        calibration_file = spec.get('calibrationSourceFile', spec['sourceFile'])
        calibration_source = (sources/calibration_file).resolve()
        if (not calibration_source.is_relative_to(sources) or not calibration_source.is_file()
                or not calibration_source.name.startswith(video+'-')):
            raise ValueError('Calibration must come from the same recording')
        key = str(calibration_source)
        if key not in calibrations:
            calibrations[key] = camera.calibrate(calibration_source, float(spec.get('calibrationDuration',20)), directory/('camera-'+calibration_source.stem))
        corners = calibrations[key]
        event = spec['sourceOffsetSeconds'] + spec['potLocalSeconds']
        identity = video + '-' + str(round(event*1000))
        work = directory/identity; work.mkdir(exist_ok=True)
        result = dict(motionStart=spec['motionLocalSeconds'], motionEnd=spec['potLocalSeconds']+1)
        pot = dict(time=spec['potLocalSeconds'], cueStart=spec['motionLocalSeconds'])
        clip, poster, start, end = export_clip(source, result, pot, corners, work, identity)
        players, image_objects = [], []
        for player in match['players']:
            profile, name = player_image(staged, player, work)
            players.append(profile)
            if name: image_objects.append(name)
        vn, pn = f'clips/{identity}.mp4', f'posters/{identity}.jpg'
        staged.upload(vn,clip,'video/mp4'); staged.upload(pn,poster,'image/jpeg')
        absolute_start = spec['sourceOffsetSeconds']+start
        objects = [vn,pn]+image_objects
        rows.append(dict(id=identity,videoId=video,videoUrl=cloud.url(vn),posterUrl=cloud.url(pn),
            players=players,tags=['bank'],duration=round(end-start,3),startSeconds=round(absolute_start,3),
            eventSeconds=round(event,3),sourceUrl=match['sourceUrl']+'&t='+str(int(absolute_start)),
            matchUrl=url,tournament=match['tournament'],tournamentId=match['tournamentId'],playedAt=match['playedAt'],
            createdAt=now(),selection='human-reviewed',verification='user-confirmed-bank',reviewWarnings=[],
            pipelineVersion=cfg['pipelineVersion'],objects=objects,
            mediaBytes=sum(media_path(directory,n).stat().st_size for n in objects),
            evidence=dict(scope='explicit-user-example', suppliedTimestamp=spec['userTimestamp'])))
    tracker.write_json(directory/'curated.json', dict(createdAt=now(),manifest=manifest,highlights=rows))
    return rows


def publish(cloud, directory, rows):
    directory = Path(directory)
    names = sorted({name for h in rows for name in h['objects']})
    for name in names:
        if not media_path(directory,name).is_file(): raise ValueError('Missing staged media: '+name)
    for name in names:
        cloud.upload(name,media_path(directory,name),'video/mp4' if name.endswith('.mp4') else 'image/jpeg')
    # Partial, curated examples must NEVER mark the full source videos complete.
    ledger = cloud.read('processing/state.json',private=True,default={'videos':{}})
    count = cloud.publish(rows,ledger,config())
    tracker.write_json(directory/'published.json',dict(publishedAt=now(),ids=[h['id'] for h in rows],retained=count))
    return count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest',type=Path,required=True)
    parser.add_argument('--sources',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--publish',action='store_true')
    args = parser.parse_args()
    with exclusive_update():
        cloud = local_store()
        rows = stage(json.loads(args.manifest.read_text(encoding='utf-8')),args.sources,args.output,cloud)
        print(f'Staged {len(rows)} explicitly confirmed banks at {args.output}',flush=True)
        if args.publish: print(f'Published {len(rows)} confirmed banks; {publish(cloud,args.output,rows)} retained.',flush=True)
        else: print('Nothing uploaded. Inspect local clips, then rerun with --publish only when approved.')


if __name__ == '__main__': main()
