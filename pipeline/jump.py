"""Review-only raised-cue proposals, NOT airborne-ball detection.

A thin shaft near the stationary cue ball must depart from its table-plane
aiming line towards the estimated camera projection of table-up, in several
pre-strike frames. Monocular geometry, occlusion and spin remain ambiguous.
No elevation angle, probability, legal jump or successful pot is inferred here.
"""
import cv2
import numpy as np

WARNING = 'Possible jump shot — please verify the raised cue, successful pot and any foul'


def cross2(a, b):
    return a[..., 0] * b[..., 1] - a[..., 1] * b[..., 0]


def project(matrix, points):
    return cv2.perspectiveTransform(np.asarray(points, np.float32).reshape(1, -1, 2), matrix)[0].astype(float)


def table_up(inverse, size, point):
    """Approximate upright direction, not calibrated 3-D cue reconstruction.

    A rectangular table and approximate intrinsics account for a skewed/rolled
    camera. Ambiguous front-on views are rejected by the later geometry gate.
    """
    width, height = size
    plane = np.array([[0, 0, 0], [1, 0, 0], [1, 2, 0], [0, 2, 0]], float)
    image = project(inverse, plane[:, :2])
    intrinsics = np.array([[width, 0, width / 2], [0, width, height / 2], [0, 0, 1]], float)
    ok, rotation, translation = cv2.solvePnP(plane, image, intrinsics, np.zeros(4), flags=cv2.SOLVEPNP_IPPE)
    if not ok: return None
    matrix = cv2.Rodrigues(rotation)[0]
    position = np.r_[point, 0.]
    normal = matrix[:, 2]
    facing = -1 if np.dot(normal, matrix @ position + translation.ravel()) > 0 else 1
    elevated = position + [0, 0, facing * .25]
    pixels = cv2.projectPoints(np.array([position, elevated]), rotation, translation, intrinsics, np.zeros(4))[0][:, 0]
    up = pixels[1] - pixels[0]
    return up / np.linalg.norm(up) if np.linalg.norm(up) > 3 else None


def initial_direction(track, strike, contact):
    samples = np.asarray(track['samples'], float)
    still = samples[samples[:, 0] <= strike - .08]
    moving = samples[(samples[:, 0] >= strike - .06) & (samples[:, 0] <= min(strike + .22, contact - .02))]
    if len(still) < 5 or len(moving) < 4: return None
    if np.max(np.diff(moving[:, 0])) > .14: return None
    origin = np.median(still[-8:, 1:], axis=0)
    if np.max(np.linalg.norm(still[-8:, 1:] - origin, axis=1)) > .035: return None
    delta = moving[-1, 1:] - origin
    length = np.linalg.norm(delta)
    if not .05 < length < .65: return None
    direction = delta / length
    residual = np.abs(cross2(moving[:, 1:] - origin, direction))
    if np.max(residual) > .035: return None
    return origin, direction


def shaft_in_frame(frame, ball, flat, up, radius):
    """Paired thin edges anchored near the ball, not a generic steep Hough line."""
    determinant = float(np.linalg.det(np.column_stack([flat, up])))
    if abs(determinant) < .30: return None  # projected flat and raised cues indistinguishable
    radius = float(np.clip(radius, 3, 12))
    reach = int(min(frame.shape[1] * .38, radius * 38))
    x0, y0 = np.maximum(0, np.floor(ball - reach)).astype(int)
    x1, y1 = np.minimum([frame.shape[1], frame.shape[0]], np.ceil(ball + reach)).astype(int)
    crop = frame[y0:y1, x0:x1]
    if not crop.size: return None
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(cv2.GaussianBlur(gray, (3, 3), 0), 40, 110)
    lines = cv2.HoughLinesP(edges, 1, np.pi / 180, 25, minLineLength=max(35, radius * 9), maxLineGap=9)
    if lines is None: return None
    candidates = []
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    for raw in lines.reshape(-1, 4):
        a, b = raw.reshape(2, 2).astype(float) + [x0, y0]
        if np.linalg.norm(a - ball) > np.linalg.norm(b - ball): a, b = b, a
        length = np.linalg.norm(b - a)
        direction = (b - a) / length
        offset = ball - a
        gap = float(-np.dot(offset, direction))
        miss = abs(float(cross2(offset, direction)))
        if miss > radius * 1.8 or not -radius * 2 <= gap <= radius * 7: continue
        departure = float(np.degrees(np.arccos(np.clip(np.dot(flat, direction), -1, 1))))
        # Positive components mean cue points backwards along the aiming line,
        # with an additional raised-butt component. A random upright rail fails.
        horizontal, raised = np.linalg.solve(np.column_stack([flat, up]), direction)
        if not 18 <= departure <= 80 or horizontal < .15 or raised < .30: continue
        if np.dot(b - ball, up) < radius * 5: continue
        candidates.append((a, b, direction, length, departure, miss))
    for a, b, direction, length, departure, miss in sorted(candidates, key=lambda c: c[3], reverse=True):
        # Both sides of a slim shaft, rather than an arm, shadow or single rail.
        paired = any(abs(cross2(other[0] - a, direction)) >= 1.5
                     and abs(cross2(other[0] - a, direction)) <= radius * 1.3
                     and np.dot(direction, other[2]) > .99
                     and min(np.dot(other[1] - a, direction), length)
                         - max(np.dot(other[0] - a, direction), 0) > length * .55
                     for other in candidates)
        if not paired: continue
        pixels = np.rint(a + np.linspace(.1, .9, 24)[:, None] * (b - a)).astype(int)
        pixels[:, 0] = np.clip(pixels[:, 0], 0, frame.shape[1] - 1)
        pixels[:, 1] = np.clip(pixels[:, 1], 0, frame.shape[0] - 1)
        # Sample just inside the edge; reject cloth lines/most player silhouettes.
        normal = np.array([-direction[1], direction[0]]) * 2
        colours = []
        for side in (-1, 1):
            inside = np.rint(pixels + side * normal).astype(int)
            inside[:, 0] = np.clip(inside[:, 0], 0, frame.shape[1] - 1)
            inside[:, 1] = np.clip(inside[:, 1], 0, frame.shape[0] - 1)
            values = hsv[inside[:, 1], inside[:, 0]]
            colours.append(float(np.mean((values[:, 1] < 155) & (values[:, 2] > 95))))
        if max(colours) < .65: continue
        return dict(shaft=[a.round(1).tolist(), b.round(1).tolist()],
                    departureDegrees=round(departure, 1), direction=direction.tolist())
    return None


def scan(source, result, inverse, size):
    """Decode at most five pre-strike frames for each cue-linked successful pot.

    Called ONLY in review mode. Existing pot/contact/scatter gates supply the
    candidate; the normal selection stage still rejects near-pocket pots/fouls.
    """
    by_id = {t['id']: t for t in result.get('tracks', [])}
    cache = {}
    for pot in result.get('pots', []):
        cue = by_id.get(pot.get('cueTrackId'))
        strike, contact = pot.get('cueStart'), pot.get('contactTime')
        if cue is None or cue['white'] < .78 or strike is None or contact is None: continue
        if pot.get('contactInferred') or pot.get('contactSeparation', 9) > .09: continue
        key = (cue['id'], strike, contact)
        if key not in cache:
            geometry = initial_direction(cue, strike, contact)
            cache[key] = None
            if geometry is None: continue
            origin, direction = geometry
            ball, backward, sideways = project(inverse, [origin, origin - direction * .35, origin + [.022, 0]])
            flat = backward - ball
            if np.linalg.norm(flat) < 5: continue
            flat /= np.linalg.norm(flat)
            up = table_up(inverse, size, origin)
            if up is None: continue
            targets = [float(t) for t in np.linspace(strike - 1.0, strike - .12, 5)
                       if t >= max(result['start'], cue['samples'][0][0]) + .02]
            if len(targets) < 3: continue
            cap = cv2.VideoCapture(str(source))
            try:
                fps = cap.get(cv2.CAP_PROP_FPS)
                if not cap.isOpened() or fps <= 0: raise ValueError('Cannot decode pre-strike jump evidence')
                first = max(0, int(targets[0] * fps))
                cap.set(cv2.CAP_PROP_POS_FRAMES, first)
                hits, previous, i, count = [], None, 0, first
                while i < len(targets):
                    ok, frame = cap.read()
                    if not ok: break
                    timestamp = count / fps
                    count += 1
                    if timestamp + .5 / fps < targets[i]: continue
                    i += 1
                    frame = cv2.resize(frame, size, interpolation=cv2.INTER_AREA)
                    # Repeated source frames are not independent observations.
                    if previous is not None and np.array_equal(frame, previous): continue
                    previous = frame
                    hit = shaft_in_frame(frame, ball, flat, up, np.linalg.norm(sideways - ball))
                    if hit: hits.append(dict(time=round(timestamp, 4), **hit))
                for reference in hits:
                    consistent = [h for h in hits if np.dot(h['direction'], reference['direction']) > .978]
                    if len(consistent) >= 3 and consistent[-1]['time'] - consistent[0]['time'] >= .3:
                        cache[key] = dict(method='raised-cue-proxy-v1', airborneVerified=False,
                            frames=[{k: v for k, v in h.items() if k != 'direction'} for h in consistent])
                        break
            finally:
                cap.release()
        if cache[key]:
            pot['jumpEvidence'] = cache[key]
            pot['reviewOnly'] = True
            if 'jump' not in pot['tags']:
                pot['tags'].append('jump')
                pot['score'] = round(pot['score'] + 30, 2)
    if any('jump' in p['tags'] for p in result.get('pots', [])):
        result['accepted'] = True
        result['reason'] = 'Possible raised-cue pot; human verification required'
