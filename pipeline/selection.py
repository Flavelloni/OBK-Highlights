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


def automatic_highlights(result, max_count=5, min_object_pocket_distance=.30):
    if not result.get('accepted') or result.get('clearFraction', 0) < .88: return []
    by_id = {t['id']: t for t in result['tracks']}
    selected = []
    for pot in result.get('pots', []):
        # Rectified coordinates are table-width units (table is 1 x 2).
        # Check EVERY pocket, even for bank/kick shots or long cue approaches.
        initial = pot.get('objectInitial')
        if initial is None: continue
        point = np.asarray(initial, float)
        if point.shape != (2,) or not np.isfinite(point).all(): continue
        if np.min(np.linalg.norm(tracker.POCKETS - point, axis=1)) < min_object_pocket_distance: continue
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
