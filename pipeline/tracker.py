"""Experimental pool highlight ranking; never edits the source or its shot report.

Output is auditable JSON for an independent HTML/Kobweb frontend. Scores are
ranking heuristics, not calibrated probabilities or proof of a legal shot.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass, field
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import sys
import time

import cv2
import numpy as np

VERSION = 5
RULES_VERSION = 9
POCKETS = np.array([[0, 0], [1, 0], [0, 1], [1, 1], [0, 2], [1, 2]], float)


def load_config(path):
    path = Path(path).resolve()
    config = json.loads(path.read_text(encoding="utf-8"))
    for key in ("source", "shotsReport", "sourceInfo", "toolsRoot", "output"):
        config[key] = (path.parent / config[key]).resolve()
    return config


def write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".partial")
    temporary.write_text(json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
    temporary.replace(path)


def load_extractor(root):
    spec = importlib.util.spec_from_file_location("highlight_shot_extractor", root / "extract_pool_shots.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def distance(a, b):
    return float(np.linalg.norm(np.asarray(a) - np.asarray(b)))


def angle(a, b):
    denominator = np.linalg.norm(a) * np.linalg.norm(b)
    if denominator < 1e-8:
        return 0.0
    return math.degrees(math.acos(float(np.clip(np.dot(a, b) / denominator, -1, 1))))


@dataclass
class Track:
    id: int
    samples: list = field(default_factory=list)
    colour: np.ndarray | None = None
    whites: list = field(default_factory=list)

    def add(self, t, detection):
        self.samples.append([round(t, 4), *map(float, detection["point"])])
        self.colour = detection["colour"] if self.colour is None else self.colour * .8 + detection["colour"] * .2
        self.whites.append(detection["white"])

    def predict(self, t):
        last = np.array(self.samples[-1][1:])
        if len(self.samples) < 2:
            return last
        a, b = self.samples[-2:]
        dt = b[0] - a[0]
        if not 0 < dt < .13:
            return last
        velocity = (np.array(b[1:]) - a[1:]) / dt
        speed = np.linalg.norm(velocity)
        if speed > 5:
            velocity *= 5 / speed
        return last + velocity * min(t-b[0], .1)


def detect(frame, t, extractor, settings, mask, homography, hue, value):
    observation = extractor.observe(frame, t, mask, hue, value, settings)
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    output = []
    hue_delta = np.abs(hsv[:,:,0].astype(float)-hue)
    hue_delta = np.minimum(hue_delta,180-hue_delta)
    cloth = (hue_delta<17)&(hsv[:,:,1]>105)&(hsv[:,:,2]>value*.68)
    objects = np.where((mask>0)&~cloth,255,0).astype(np.uint8)
    objects = cv2.morphologyEx(objects,cv2.MORPH_OPEN,cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(3,3)))
    contours,_ = cv2.findContours(objects,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)
    candidates = [list(map(float,b)) for b in observation.balls]
    # The still-layout detector intentionally rejects elongated contours. Fast
    # potted balls have motion blur, so accept compact ellipses while tracking.
    for contour in contours:
        area = cv2.contourArea(contour)
        x,y,w,h = cv2.boundingRect(contour)
        if not 18<=area<=600 or not .22<=w/h<=4.5 or max(w,h)>44 or min(w,h)<4:
            continue
        if area/max(cv2.contourArea(cv2.convexHull(contour)),1)<.73:
            continue
        moments = cv2.moments(contour)
        cx,cy = moments['m10']/max(moments['m00'],1),moments['m01']/max(moments['m00'],1)
        radius = math.sqrt(area/math.pi)
        r = max(4,round(radius*1.7))
        patch = cloth[max(0,round(cy)-r):round(cy)+r+1,max(0,round(cx)-r):round(cx)+r+1]
        if patch.size and np.mean(patch)>.40 and not any(math.hypot(cx-a,cy-b)<radius for a,b,_ in candidates):
            candidates.append([cx,cy,radius])
    for x, y, radius in candidates:
        point = cv2.perspectiveTransform(np.array([[[x, y]]], np.float32), homography)[0, 0]
        if not (-.025 <= point[0] <= 1.025 and -.025 <= point[1] <= 2.025):
            continue
        r = max(2, round(float(radius)*.72))
        cx, cy = round(float(x)), round(float(y))
        patch = hsv[max(0,cy-r):cy+r+1, max(0,cx-r):cx+r+1]
        yy, xx = np.ogrid[:patch.shape[0], :patch.shape[1]]
        pixels = patch[(xx-(patch.shape[1]-1)/2)**2 + (yy-(patch.shape[0]-1)/2)**2 <= r*r]
        if not len(pixels):
            continue
        neutral = pixels[:, 1] < 65
        bins = np.where(neutral, 12, np.minimum(11, pixels[:,0].astype(int)//15))
        hist = np.bincount(bins, minlength=13).astype(float)
        hist /= hist.sum()
        white = float(np.mean((pixels[:,1] < 70) & (pixels[:,2] > 155)))
        output.append(dict(point=point, image=[float(x),float(y)], colour=hist, white=white))
    return output, observation.clear_fraction


def match_tracks(tracks, detections, t):
    pairs = []
    for i, track in enumerate(tracks):
        gap = t-track.samples[-1][0]
        if gap > .42:
            continue
        prediction = track.predict(t)
        # Hue histograms put black and white in the same neutral bin. Keep the
        # initial brightness identity, especially while balls cross at impact.
        initial_white = float(np.median(track.whites[:8]))
        for j, detection in enumerate(detections):
            white = detection['white']
            if (initial_white > .70 and white < .25) or (initial_white < .25 and white > .75):
                continue
            d = distance(prediction, detection["point"])
            colour = float(np.sum(np.abs(track.colour-detection["colour"]))) / 2
            if d < .12+min(.36,gap*5) and colour < .80:
                pairs.append((d+colour*.055+abs(initial_white-white)*.10+gap*.02, i, j))
    used_tracks, used_detections = set(), set()
    for _, i, j in sorted(pairs):
        if i in used_tracks or j in used_detections:
            continue
        tracks[i].add(t,detections[j])
        used_tracks.add(i)
        used_detections.add(j)
    for j, detection in enumerate(detections):
        if j not in used_detections:
            track = Track(len(tracks))
            track.add(t,detection)
            tracks.append(track)


def movement_start(track):
    p = np.asarray(track.samples)
    if len(p) < 6:
        return None
    initial = np.median(p[:5,1:],axis=0)
    departed = np.linalg.norm(p[:,1:]-initial,axis=1) > .04
    for i in range(len(departed)-1):
        if departed[i:i+2].all():
            return float(p[i,0])
    return None


def cushion_events(samples, allow_inferred=False):
    """Observed approach/reversal/departure, not just a reflected aiming line."""
    events = []
    p = np.asarray(samples,float)
    for i in range(3,len(p)-3):
        before,middle,after = p[i-3],p[i],p[i+3]
        if after[0]-before[0] > .36:
            continue
        incoming,outgoing = middle[1:]-before[1:],after[1:]-middle[1:]
        if np.linalg.norm(incoming) < (.01 if allow_inferred else .025) or np.linalg.norm(outgoing) < .025:
            continue
        x,y = middle[1:]
        wall = None
        limit = .11 if allow_inferred else .055
        if min(abs(x),abs(1-x)) < limit and incoming[0]*outgoing[0] < 0:
            wall = "left" if x < .5 else "right"
        elif min(abs(y),abs(2-y)) < limit and incoming[1]*outgoing[1] < 0:
            wall = "far" if y < 1 else "near"
        if wall and angle(incoming,outgoing)>35 and min(distance([x,y],q) for q in POCKETS)>.11:
            if not events or middle[0]-events[-1]["time"]>.3:
                rail_distance = min(abs(x),abs(1-x)) if wall in ('left','right') else min(abs(y),abs(2-y))
                events.append(dict(time=float(middle[0]),wall=wall,point=[float(x),float(y)],
                    inferred=bool(rail_distance >= .055 or np.linalg.norm(incoming) < .025)))
    return events


def projected_pocket_entry(samples, pocket, end):
    """Bounded review-only hypothesis when a moving ball vanishes at a jaw.

    Fit several distinct observations, not duplicate encoded frames. Reject
    sideways/curved paths and long extrapolations. This is not proof of a pot.
    """
    last = samples[-1]
    if end-last[0] < .6 or distance(last[1:],pocket) > .18: return None
    recent = samples[samples[:,0] >= last[0]-.28]
    if len(recent) < 4: return None
    unique = recent[np.r_[True,np.linalg.norm(np.diff(recent[:,1:],axis=0),axis=1)>.002]]
    if len(unique) < 4 or np.max(np.diff(unique[:,0])) > .14: return None
    times=unique[:,0]-last[0]
    design=np.column_stack([times,np.ones(len(times))])
    velocity,intercept=np.linalg.lstsq(design,unique[:,1:],rcond=None)[0]
    speed=float(np.linalg.norm(velocity))
    if not .15<speed<6: return None
    residual=float(np.max(np.linalg.norm(design@np.array([velocity,intercept])-unique[:,1:],axis=1)))
    if residual>.02: return None
    dt=float(np.dot(pocket-last[1:],velocity)/(speed*speed))
    miss=distance(last[1:]+velocity*dt,pocket)
    # Half a corner-pocket mouth, in table-width units; still review-only.
    if not 0<dt<=.30 or speed*dt>.15 or miss>.045: return None
    return dict(predictedPocketTime=float(last[0]+dt),projectionMiss=round(miss,4))


def pot_evidence(track, end, tracks, allow_inferred=False):
    p = np.asarray(track.samples)
    if len(p)<8 or p[-1,0]>end-.3 or movement_start(track) is None:
        return None
    last = p[-1,1:]
    pocket_index = int(np.argmin(np.linalg.norm(POCKETS-last,axis=1)))
    pocket = POCKETS[pocket_index]
    inference = None
    if distance(last,pocket)>.105:
        if not allow_inferred: return None
        inference = projected_pocket_entry(p,pocket,end)
        if inference is None: return None
    recent = p[p[:,0]>=p[-1,0]-.25]
    if len(recent)<3 or distance(recent[0,1:],pocket)-distance(last,pocket)<.035:
        return None
    # A new track continuing nearby with matching appearance is an identity loss,
    # not evidence that a ball was potted.
    for other in tracks:
        if other.id==track.id:
            continue
        if other.samples[0][0]<p[-1,0]-.1:
            continue
        later = np.asarray(other.samples)
        continued = later[(later[:,0]>p[-1,0]) & (later[:,0]<p[-1,0]+.5)]
        if len(continued) and np.min(np.linalg.norm(continued[:,1:]-last,axis=1))<.09:
            if float(np.sum(np.abs(track.colour-other.colour)))/2<.45:
                return None
    return dict(pocket=pocket.tolist(),pocketIndex=pocket_index,time=float(p[-1,0]),lastDistance=distance(last,pocket),
        potInferred=inference is not None,**(inference or {}))


def object_only_candidate(tracks,start,end,for_review=False):
    """A visibly long object-ball pot/bank does not require guessing an unseen
    cue position. Never use this fallback to claim a kick or a cut angle."""
    pots=[]
    for tr in tracks:
        if len(tr.samples)<8 or tr.samples[0][0]>start+.6 or np.median(tr.whites[:8])>.60:
            continue
        begun=movement_start(tr)
        pot=pot_evidence(tr,end,tracks,allow_inferred=for_review)
        if begun is None or pot is None: continue
        initial=np.median(np.asarray(tr.samples)[:5,1:],axis=0)
        length=distance(initial,pot['pocket'])
        # Without cue/object identity we cannot distinguish a cue-ball kick
        # from an object-ball bank reliably. Keep a generic long-path proposal,
        # but do not turn a guessed identity into a bank label/proximity waiver.
        banks=[]
        tags=['long-pot'] if length>=.95 else []
        if not tags: continue
        pots.append(dict(trackId=tr.id,cueTrackId=None,**pot,objectStart=begun,cueStart=None,
                         cueDistance=None,objectDistance=round(length,3),cutAngle=None,
                         cueInitial=None,objectInitial=initial.tolist(),contactTime=None,contactInferred=True,
                         contactSeparation=None,banks=banks,kicks=[],tags=tags,score=round(length*25+len(banks)*32,2),
                         measurementScope='object-only'))
    pots.sort(key=lambda p:p['score'],reverse=True)
    return dict(accepted=bool(pots),reason='Object path candidate; cue track incomplete' if pots else 'No verifiable long object-ball path',pots=pots)


def classify(tracks, start, end, for_review=False):
    scatter=sum(1 for tr in tracks if len(tr.samples)>=8 and tr.samples[0][0]<start+.3
                and movement_start(tr) is not None and movement_start(tr)<start+.4)
    if scatter>=8:
        return dict(accepted=False,reason='Break or multi-ball scatter excluded from shot highlights',pots=[])
    moving = [(tr,movement_start(tr)) for tr in tracks if len(tr.samples)>=8]
    moving = [(tr,t) for tr,t in moving if t is not None and tr.samples[0][0]<start+.6]
    cue_candidates = [(tr,t) for tr,t in moving if np.median(tr.whites[:8])>.65]
    if not cue_candidates:
        return object_only_candidate(tracks,start,end,for_review=for_review)
    cue,cue_start = min(cue_candidates,key=lambda pair:pair[1])
    cp = np.asarray(cue.samples)
    pots = []
    for tr,object_start in moving:
        if tr.id==cue.id:
            continue
        pot = pot_evidence(tr,end,tracks,allow_inferred=for_review)
        if not pot:
            continue
        initial = np.median(np.asarray(tr.samples)[:5,1:],axis=0)
        near = cp[(cp[:,0]>=object_start-.45)&(cp[:,0]<=object_start+.2)]
        separation = float(np.min(np.linalg.norm(near[:,1:]-initial,axis=1))) if len(near) else 9
        inferred_contact = False
        # A brief detector dropout at collision may hide the final few centimetres
        # of the cue path. Permit bounded linear continuation, recorded explicitly.
        if separation>.09 and len(near)>=2 and 0<object_start-near[-1,0]<.18:
            b = near[-1]
            b_frame = b
            for previous in near[-2:-6:-1]:
                if distance(previous[1:],b[1:])<.005: b_frame=previous
                else: break
            a = next((p for p in near[-2:-6:-1] if distance(p[1:],b[1:])>.01),near[-2])
            dt = b_frame[0]-a[0]
            if .015<dt<.15:
                velocity = (b[1:]-a[1:])/dt
                speed_squared = float(np.dot(velocity,velocity))
                projected_time = float(np.dot(initial-b[1:],velocity)/max(speed_squared,1e-9))
                if 0<projected_time<.18:
                    projected = b[1:]+velocity*projected_time
                    if distance(projected,initial)<separation:
                        separation = distance(projected,initial)
                        inferred_contact = True
        if separation>.14 or object_start<cue_start-.08:
            continue
        cue_initial = np.median(cp[:5,1:],axis=0)
        contact_samples = near[np.linalg.norm(near[:,1:]-initial,axis=1)<.10] if len(near) else []
        contact = float(contact_samples[0,0]) if len(contact_samples) else object_start
        banks = []
        path = np.asarray(tr.samples)
        for event in cushion_events(tr.samples,allow_inferred=for_review):
            if not contact-(.04 if for_review else 0)<event['time']<pot['time']: continue
            departure = path[(path[:,0]>event['time']) & (path[:,0]<=pot['time'])]
            # Tiny jaw jitter on a direct tap-in is not a worthwhile bank path.
            if len(departure) and np.max(np.linalg.norm(departure[:,1:]-event['point'],axis=1))>=.25:
                banks.append(event)
        kicks = [e for e in cushion_events(cue.samples,allow_inferred=for_review) if cue_start<e["time"]<contact-.07]
        cue_distance,object_distance = distance(cue_initial,initial),distance(initial,pot["pocket"])
        cut = angle(initial-cue_initial,np.asarray(pot["pocket"])-initial)
        tags = []
        if banks: tags.append("bank")
        if kicks: tags.append("kick")
        if max(cue_distance,object_distance)>=.95 and cue_distance+object_distance>=1.45:
            tags.append("long-pot")
        score = (cue_distance+object_distance)*22+min(cut,85)*.32+len(banks)*32+len(kicks)*38
        pots.append(dict(trackId=tr.id,cueTrackId=cue.id,**pot,objectStart=object_start,cueStart=cue_start,
                         cueDistance=round(cue_distance,3),objectDistance=round(object_distance,3),cutAngle=round(cut,1),
                         cueInitial=cue_initial.tolist(),objectInitial=initial.tolist(),
                         contactTime=contact,contactInferred=inferred_contact,contactSeparation=round(separation,3),banks=banks,kicks=kicks,tags=tags,score=round(score,2)))
    pots.sort(key=lambda pot:pot["score"],reverse=True)
    if not pots:
        return object_only_candidate(tracks,start,end,for_review=for_review)
    if not pots[0]['tags']:
        fallback=object_only_candidate(tracks,start,end,for_review=for_review)
        if fallback['accepted']:
            if not for_review: return fallback
            # Preserve the existing object-path fallback AND cue-linked short
            # pots for the raised-cue scan; do not drop either kind of evidence.
            by_id = {p['trackId']: p for p in pots}
            for candidate in fallback['pots']:
                existing = by_id.get(candidate['trackId'])
                if existing is None: pots.append(candidate)
                elif not existing['tags']:
                    existing['tags'] = candidate['tags'][:]
                    existing['score'] = max(existing['score'], candidate['score'])
    accepted = any(p['tags'] for p in pots) if for_review else bool(pots[0]['tags'])
    return dict(accepted=accepted,reason="Highlight candidate" if accepted else "Successful pot below highlight thresholds",pots=pots)


def analyze_shot(config, extractor, item):
    width = config["analysisWidth"]
    cap = cv2.VideoCapture(str(config["source"]))
    fps = cap.get(cv2.CAP_PROP_FPS)
    if not cap.isOpened() or fps<=0:
        raise ValueError("Source video cannot be decoded")
    start = max(0,item["clip_start_seconds"]-.2)
    end = min(item["clip_end_seconds"]+1,start+config["maxClipSeconds"])
    first = max(0,int(start*fps))
    cap.set(cv2.CAP_PROP_POS_FRAMES,first)
    ok,frame = cap.read()
    if not ok:
        raise ValueError("Cannot decode shot "+item["folder"])
    height = round(frame.shape[0]*width/frame.shape[1])
    corners = np.asarray(config["tableCorners"],np.float32)*[width,height]
    homography = cv2.getPerspectiveTransform(corners.astype(np.float32),np.array([[0,0],[1,0],[1,2],[0,2]],np.float32))
    mask = np.zeros((height,width),np.uint8)
    cv2.fillConvexPoly(mask,np.rint(corners).astype(np.int32),255)
    settings = extractor.Settings(analysis_width=width)
    hsv = cv2.cvtColor(cv2.resize(frame,(width,height)),cv2.COLOR_BGR2HSV)
    cloth = (mask>0)&(hsv[:,:,1]>120)&(hsv[:,:,0]>70)&(hsv[:,:,0]<120)
    hue = float(np.median(hsv[:,:,0][cloth])) if cloth.any() else 100
    value = float(np.median(hsv[:,:,2][cloth])) if cloth.any() else 200
    tracks,clear = [],[]
    count = first
    stride = max(1,round(fps/config["sampleFps"]))
    while ok and count/fps<=end:
        if (count-first)%stride==0:
            resized = cv2.resize(frame,(width,height),interpolation=cv2.INTER_AREA)
            detections,fraction = detect(resized,count/fps,extractor,settings,mask,homography,hue,value)
            match_tracks(tracks,detections,count/fps)
            clear.append(fraction)
        count+=1
        ok,frame = cap.read()
    cap.release()
    result = classify(tracks,item["motion_start_seconds"],end,for_review=config.get('forReview',False))
    result.update(folder=item["folder"],start=start,end=end,motionStart=item["motion_start_seconds"],motionEnd=item["motion_end_seconds"],
                  clearFraction=round(float(np.median(clear)),3),
                  tracks=[dict(id=t.id,samples=t.samples,white=round(float(np.median(t.whites[:8])),3),colour=t.colour.tolist()) for t in tracks if len(t.samples)>=5])
    if config.get('forReview', False) and result.get('pots'):
        from pipeline import jump
        jump.scan(config['source'], result, np.linalg.inv(homography), (width, height))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config",type=Path,default=Path(__file__).with_name("config.json"))
    parser.add_argument("--limit",type=int)
    parser.add_argument("--folder",action="append")
    parser.add_argument("--reclassify",action="store_true",help="Re-score saved tracks without decoding video again")
    args = parser.parse_args()
    config = load_config(args.config)
    cv2.setNumThreads(2)
    extractor = load_extractor(config["toolsRoot"])
    report = json.loads(config["shotsReport"].read_text(encoding="utf-8"))
    items = report["shots"]
    if args.folder: items = [s for s in items if s["folder"] in args.folder]
    if args.limit: items = items[:args.limit]
    fingerprint = hashlib.sha256((str(VERSION)+repr(config)+str(config["source"].stat().st_size)).encode()).hexdigest()[:16]
    output = config["output"]
    results = []
    for i,item in enumerate(items,1):
        path = output/"analysis"/(item["folder"]+".json")
        result = json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
        if args.reclassify and (not result or result.get("fingerprint")!=fingerprint):
            print(f"Skipping uncached shot {item['folder']}",flush=True)
            continue
        if not result or result.get("fingerprint")!=fingerprint:
            begin = time.monotonic()
            result = analyze_shot(config,extractor,item)
            result.update(fingerprint=fingerprint,processingSeconds=round(time.monotonic()-begin,2))
            write_json(path,result)
        if args.reclassify or result.get('rulesVersion')!=RULES_VERSION:
            tracks=[Track(t['id'],t['samples'],np.array(t['colour']),[t['white']]*len(t['samples'])) for t in result['tracks']]
            if result.get('accepted') and result.get('pots'):
                result.setdefault('priorProposal',result['pots'][0])
            result.update(classify(tracks,result['motionStart'],result['end']),rulesVersion=RULES_VERSION)
            write_json(path,result)
        results.append(result)
        best = result["pots"][0] if result.get("pots") else None
        print(f"{i}/{len(items)} {item['folder']}: {result['reason']} {best['tags'] if best else ''} {best['score'] if best else ''}",flush=True)
    write_json(output/"analysis.json",dict(schemaVersion=1,source=str(config["source"]),shots=len(results),
        candidates=sum(r["accepted"] for r in results),results=results,
        caveat="Heuristic candidates; visual verification required. Scores are not probabilities."))


if __name__=="__main__":
    main()
