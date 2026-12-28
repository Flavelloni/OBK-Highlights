"""Conservative publication gates on top of the POC's trajectory classifier."""
import math
import numpy as np
from pipeline import tracker


def reliable_track(track, movement, pot_time):
    """Reject identity jumps, long detector gaps and implausible trajectories."""
    samples = np.asarray(track['samples'], float)
    path = samples[(samples[:, 0] >= movement - .3) & (samples[:, 0] <= pot_time + .05)]
    if len(path) < 10: return False
    dt = np.diff(path[:, 0]); dxy = np.diff(path[:, 1:], axis=0)
    lengths = np.linalg.norm(dxy, axis=1)
    if np.any(dt <= 0) or np.max(dt) > .14: return False
    if np.max(lengths) > .22 or np.max(lengths / dt) > 6: return False
    steps = dxy[lengths > .012]
    if len(steps) > 2:
        # A teleport between two still balls usually introduces a sharp unexplained turn.
        turns = [tracker.angle(a, b) for a, b in zip(steps, steps[1:])]
        if sum(t > 95 for t in turns) > 1: return False
    displacement = np.linalg.norm(path[-1, 1:] - path[0, 1:])
    return displacement > .07 and np.sum(lengths) < max(.5, displacement * 2.7)


def passes_pocket_gate(pot, minimum):
    """Banks are exempt from proximity, but still need a valid table position."""
    initial = pot.get('objectInitial')
    if initial is None: return False
    point = np.asarray(initial, float)
    return (point.shape == (2,) and np.isfinite(point).all()
            and -.05 <= point[0] <= 1.05 and -.05 <= point[1] <= 2.05
            and ('bank' in pot.get('tags', [])
                 or float(np.min(np.linalg.norm(tracker.POCKETS - point, axis=1))) >= minimum))


def review_highlights(result, max_count=5, min_object_pocket_distance=.30):
    """Plausible candidates, NOT permission to publish without human review.

    Missing cue contact or imperfect visibility is shown as a warning. Keep
    pocket proximity (except banks), pot evidence and break/scatter exclusions mandatory.
    """
    if not result.get('accepted') or result.get('clearFraction', 0) < .60: return []
    by_id = {t['id']: t for t in result.get('tracks', [])}
    selected = []
    for pot in result.get('pots', []):
        if not pot.get('tags') or not passes_pocket_gate(pot, min_object_pocket_distance): continue
        obj = by_id.get(pot['trackId'])
        if obj is None or len(obj['samples']) < 8 or obj['white'] > .65: continue
        if result['end'] - pot['time'] < .3: continue
        warnings = []
        if 'jump' in pot.get('tags', []) or pot.get('jumpEvidence'):
            from pipeline.jump import WARNING
            warnings.append(WARNING)
        if pot.get('potInferred'):
            warnings.append('Pocket entry inferred from a short approach and disappearance; verify the successful pot')
        if any(e.get('inferred') for e in pot.get('banks',[])+pot.get('kicks',[])):
            warnings.append('Cushion contact falls between sampled frames; verify the bank/kick')
        if result['clearFraction'] < .88: warnings.append('Partial table visibility; check the pot and crop')
        if not reliable_track(obj, pot['objectStart'], pot['time']):
            warnings.append('Object tracking uncertain; verify it is the same ball throughout')
        cue = by_id.get(pot.get('cueTrackId'))
        if cue is None:
            warnings.append('Cue ball not tracked reliably; confirm the shot and that there is no scratch')
        else:
            if cue['white'] < .78 or pot.get('contactInferred') or (pot.get('contactSeparation') or 0) > .09:
                warnings.append('Cue-ball identity/contact uncertain; check the shot type')
            elif not reliable_track(cue, pot['cueStart'], pot['contactTime'] + .1):
                warnings.append('Cue tracking uncertain; check the shot type and any foul')
            tr = tracker.Track(cue['id'], cue['samples'], np.array(cue['colour']), [cue['white']] * len(cue['samples']))
            tracks = [tracker.Track(t['id'], t['samples'], np.array(t['colour']), [t['white']] * len(t['samples'])) for t in result['tracks']]
            if cue['white'] >= .78 and tracker.pot_evidence(tr, result['end'], tracks): continue
        selected.append(dict(pot, reviewWarnings=warnings))
    return sorted(selected, key=lambda p: p['score'], reverse=True)[:max_count]


def automatic_highlights(result, max_count=5, min_object_pocket_distance=.30):
    if not result.get('accepted') or result.get('clearFraction', 0) < .88: return []
    by_id = {t['id']: t for t in result['tracks']}
    selected = []
    for pot in result.get('pots', []):
        # A raised-cue proxy is never evidence for unattended publication,
        # even when the same pot also qualifies as a long pot or bank.
        if pot.get('reviewOnly') or pot.get('jumpEvidence') or 'jump' in pot.get('tags', []): continue
        # Rectified coordinates are table-width units (table is 1 x 2).
        # Check every pocket for direct pots/kicks. A bank can be worthwhile
        # even when the object ball starts near a pocket; its other gates remain.
        if not passes_pocket_gate(pot, min_object_pocket_distance): continue
        if pot.get('potInferred') or any(e.get('inferred') for e in pot.get('banks',[])+pot.get('kicks',[])): continue
        if not pot['tags'] or pot.get('cueTrackId') is None or pot.get('contactInferred'): continue
        if pot.get('contactSeparation', 9) > .09: continue
        obj, cue = by_id.get(pot['trackId']), by_id.get(pot['cueTrackId'])
        if obj is None or cue is None or cue['white'] < .78 or obj['white'] > .55: continue
        if not reliable_track(obj, pot['objectStart'], pot['time']): continue
        if not reliable_track(cue, pot['cueStart'], pot['contactTime'] + .1): continue
        # A scratch anywhere in this shot invalidates an automatic highlight.
        tr = tracker.Track(cue['id'], cue['samples'], np.array(cue['colour']), [cue['white']] * len(cue['samples']))
        tracks = [tracker.Track(t['id'], t['samples'], np.array(t['colour']), [t['white']] * len(t['samples'])) for t in result['tracks']]
        if tracker.pot_evidence(tr, result['end'], tracks): continue
        # Pocket disappearance must be followed by at least 0.6s of observed recording.
        if result['end'] - pot['time'] < .6: continue
        selected.append(pot)
    return sorted(selected, key=lambda p: p['score'], reverse=True)[:max_count]
