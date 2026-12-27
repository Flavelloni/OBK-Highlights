"""Estimate a stable cloth quadrilateral for each new recording."""
from pathlib import Path
import json
import cv2
import numpy as np


def order_corners(points):
    points = np.asarray(points, np.float32)
    top = points[np.argsort(points[:, 1])[:2]]
    bottom = points[np.argsort(points[:, 1])[2:]]
    top = top[np.argsort(top[:, 0])]; bottom = bottom[np.argsort(bottom[:, 0])]
    return np.array([top[0], top[1], bottom[1], bottom[0]], np.float32)


def shallow_corner_seed(hull):
    """Remove only small, almost-straight bumps; never invent a bounding box.

    RDP can jump directly from five vertices to three on a trapezoid with a
    shallow bump on its short rail. Four fitted cushion lines still need to pass
    the independent, multi-frame boundary checks in stable_table().
    """
    points = cv2.approxPolyDP(hull, cv2.arcLength(hull, True) * .025, True).reshape(-1, 2).astype(np.float32)
    limit = max(3., np.sqrt(abs(cv2.contourArea(hull))) * .06)
    while len(points) > 4:
        previous, following = np.roll(points, 1, axis=0), np.roll(points, -1, axis=0)
        chord = following - previous
        relative = points - previous
        lengths = np.linalg.norm(chord, axis=1)
        distance = np.abs(chord[:, 0]*relative[:, 1] - chord[:, 1]*relative[:, 0]) / np.maximum(lengths, 1e-6)
        before, after = points - previous, following - points
        cosine = np.sum(before*after, axis=1) / np.maximum(np.linalg.norm(before, axis=1)*np.linalg.norm(after, axis=1), 1e-6)
        allowed = (distance <= limit) & (cosine > np.cos(np.deg2rad(25)))
        if not np.any(allowed): raise ValueError('Cloth boundary is not a quadrilateral')
        index = int(np.argmin(np.where(allowed, distance, np.inf)))
        points = np.delete(points, index, axis=0)
    if len(points) != 4: raise ValueError('Cloth boundary is not a quadrilateral')
    return order_corners(points)


def quadrilateral(mask):
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not contours: raise ValueError('No table cloth found')
    contour = max(contours, key=cv2.contourArea)
    hull = cv2.convexHull(contour); quad = None
    for epsilon in [.012, .018, .025, .035, .045]:
        polygon = cv2.approxPolyDP(hull, cv2.arcLength(hull, True) * epsilon, True)
        if len(polygon) == 4: quad = order_corners(polygon.reshape(4, 2)); break
    if quad is None: quad = shallow_corner_seed(hull)
    # Fit the middle of each rail rather than using pocket-jaw vertices as corners.
    points = contour.reshape(-1, 2).astype(np.float64); lines = []
    for a, b in zip(quad, np.roll(quad, -1, axis=0)):
        direction = b-a; length = np.linalg.norm(direction); unit = direction / length
        relative = points-a; projection = relative @ unit
        normal = np.abs(relative[:, 0] * unit[1] - relative[:, 1] * unit[0])
        chosen = points[(normal < max(14,length*.09)) & (projection > length*.15) & (projection < length*.85)]
        if len(chosen) < 12: raise ValueError('Not enough visible cushion edge')
        vx, vy, x, y = cv2.fitLine(chosen.astype(np.float32), cv2.DIST_HUBER, 0, .01, .01).reshape(-1)
        lines.append((np.array([x,y]), np.array([vx,vy])))
    corners = []
    for i in range(4):
        p, v = lines[i-1]; q, w = lines[i]
        try: distance = np.linalg.solve(np.column_stack([v, -w]), q-p)[0]
        except np.linalg.LinAlgError: raise ValueError('Cushion edges are parallel') from None
        corners.append(p + distance*v)
    result = np.asarray(corners, np.float32)
    if not cv2.isContourConvex(result.reshape(-1,1,2)): raise ValueError('Invalid table corners')
    return result


def stable_table(masks):
    if len(masks) < 4: raise ValueError('Not enough unobscured frames to calibrate the table')
    # Clothing and cue/player occlusions move; the cloth edges remain in place.
    majority = (np.mean(np.asarray(masks)>0,axis=0) > .55).astype(np.uint8)*255
    majority = cv2.morphologyEx(majority,cv2.MORPH_CLOSE,np.ones((5,5),np.uint8))
    quad = quadrilateral(majority)
    h,w = majority.shape
    area = abs(cv2.contourArea(quad))
    if not .055 < area/(w*h) < .85: raise ValueError('Table coverage is implausible')
    # Each rail must have a consistent cloth/non-cloth boundary in most samples.
    center = np.mean(quad,axis=0); inner,outer = [],[]
    for a,b in zip(quad,np.roll(quad,-1,axis=0)):
        edge = b-a; unit = edge/np.linalg.norm(edge); normal = np.array([-unit[1],unit[0]])
        midpoint = (a+b)/2
        if np.dot(normal,center-midpoint)<0:normal=-normal
        for fraction in np.linspace(.2,.8,8):
            point = a+(b-a)*fraction
            inner.append(point+normal*5);outer.append(point-normal*7)
    inner=np.rint(inner).astype(int);outer=np.rint(outer).astype(int)
    if np.any(inner<0) or np.any(outer<0) or np.any(inner[:,0]>=w) or np.any(outer[:,0]>=w) or np.any(inner[:,1]>=h) or np.any(outer[:,1]>=h):
        raise ValueError('Table is clipped by the camera frame')
    agreement=[float(np.min(np.mean(((m[inner[:,1],inner[:,0]]>0)&(m[outer[:,1],outer[:,0]]==0)).reshape(4,8),axis=1))) for m in masks]
    if sum(score>.40 for score in agreement)<max(4,len(masks)*.60):
        raise ValueError('Camera changes or inconsistent cushion edges; skipped automatically')
    return quad/[w,h],agreement


def cloth_mask(frame, minimum_saturation=65, minimum_value=55):
    h, w = frame.shape[:2]
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    cloth = cv2.inRange(hsv, np.array([35, minimum_saturation, minimum_value]), np.array([120, 255, 255]))
    cloth[:round(h * .07)] = 0; cloth[round(h * .96):] = 0
    cloth[:, :round(w * .06)] = 0; cloth[:, round(w * .94):] = 0
    return cv2.morphologyEx(cloth, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))


def refine_cushion_seams(corners, frames):
    """Find a persistent inner cushion seam when cushion and cloth share blue.

    Colour masks can include the cushion top. Only move a fitted edge inward
    when a second dark seam has bright material on BOTH sides in most frames.
    A plain colour boundary or a passing player is not sufficient evidence.
    """
    h, w = frames[0].shape[:2]
    quad = np.asarray(corners) * [w, h]
    center = quad.mean(axis=0)
    values = [cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)[:, :, 2] for frame in frames]
    lines, insets = [], []
    for a, b in zip(quad, np.roll(quad, -1, axis=0)):
        unit = (b-a) / np.linalg.norm(b-a)
        normal = np.array([-unit[1], unit[0]])
        if np.dot(normal, center-(a+b)/2) < 0: normal = -normal
        points = np.rint([a+(b-a)*t+normal*d for d in range(1, 21) for t in np.linspace(.2, .8, 21)]).astype(int)
        inset = 0
        if (points >= 0).all() and (points[:, 0] < w).all() and (points[:, 1] < h).all():
            profiles = np.array([np.median(v[points[:, 1], points[:, 0]].reshape(20, 21), axis=1) for v in values])
            candidates = []
            for i in range(4, 16):
                contrast = (np.mean(profiles[:, i-4:i-1], axis=1) + np.mean(profiles[:, i+2:i+5], axis=1))/2 - profiles[:, i]
                if np.median(contrast) > 30 and np.mean(contrast > 20) >= .75:
                    candidates.append((float(np.median(contrast)), i+1))
            if candidates: inset = max(candidates)[1]
        lines.append((a+normal*inset, unit)); insets.append(inset)
    fitted = []
    for i in range(4):
        p, v = lines[i-1]; q, u = lines[i]
        fitted.append(p + np.linalg.solve(np.column_stack([v, -u]), q-p)[0]*v)
    return np.asarray(fitted)/[w,h], insets


def calibrate(video, duration, output):
    output = Path(output); output.mkdir(parents=True, exist_ok=True)
    diagnostic = output / 'calibration-debug'; diagnostic.mkdir(exist_ok=True)
    samples, frames = [], []
    cap = cv2.VideoCapture(str(video)); masks = []
    for index, t in enumerate(np.linspace(min(20, duration * .1), max(1, duration - 10), 14)):
        cap.set(cv2.CAP_PROP_POS_MSEC, float(t) * 1000)
        ok, frame = cap.read()
        if not ok: continue
        frame = cv2.resize(frame, (960, round(frame.shape[0] * 960 / frame.shape[1])))
        h, w = frame.shape[:2]
        frames.append((index, frame))
        cloth = cloth_mask(frame)
        cv2.imwrite(str(diagnostic / f'frame-{index:02}.jpg'), frame)
        cv2.imwrite(str(diagnostic / f'mask-{index:02}.png'), cloth)
        samples.append(dict(index=index, seconds=float(t)))
        contours, _ = cv2.findContours(cloth, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not contours: continue
        contour = max(contours, key=cv2.contourArea)
        if not .055 < cv2.contourArea(contour) / (w * h) < .85: continue
        masks.append(cloth)
    cap.release()
    if masks:
        majority = (np.mean(np.asarray(masks)>0,axis=0) > .55).astype(np.uint8)*255
        cv2.imwrite(str(diagnostic / 'consensus.png'), majority)
    attempts = []
    try:
        # Dark, saturated blue chairs can attach to the far cushion even after
        # the saturation retry. Only try a brighter mask when the earlier fits
        # fail; dim but otherwise valid cloth keeps the original thresholds.
        # Every attempt must pass the SAME geometry and multi-frame checks.
        for saturation, minimum_value in ((65, 55), (90, 55), (90, 90)):
            retry = masks if saturation == 65 else [cloth_mask(frame, saturation, minimum_value) for _, frame in frames]
            if saturation != 65:
                for (index, _), mask in zip(frames, retry):
                    cv2.imwrite(str(diagnostic / f'mask-{index:02}.png'), mask)
                cv2.imwrite(str(diagnostic / 'consensus.png'), (np.mean(np.asarray(retry)>0,axis=0)>.55).astype(np.uint8)*255)
            attempt = dict(saturationThreshold=saturation, valueThreshold=minimum_value)
            try:
                corners,agreement = stable_table(retry)
            except ValueError as error:
                attempts.append(dict(attempt, accepted=False, error=str(error)))
                if not masks or minimum_value == 90: raise
            else:
                attempts.append(dict(attempt, accepted=True))
                masks = retry
                break
        # Horizontal views require separate calibration rather than silently
        # swapping the dimensions used for shot-distance and cushion analysis.
        width = (np.linalg.norm(corners[1] - corners[0]) + np.linalg.norm(corners[2] - corners[3])) / 2
        height = (np.linalg.norm(corners[3] - corners[0]) + np.linalg.norm(corners[2] - corners[1])) / 2
        if height < width * .65: raise ValueError('Horizontal table camera is not calibrated by this version')
        corners, seam_insets = refine_cushion_seams(corners, [frame for _, frame in frames])
    except ValueError as error:
        (diagnostic/'failure.json').write_text(json.dumps(dict(error=str(error), samples=samples, maskAttempts=attempts), indent=2), encoding='utf-8')
        raise ValueError(f'{error}. Calibration diagnostics: {diagnostic}') from None
    (diagnostic/'failure.json').unlink(missing_ok=True)
    (diagnostic/'samples.json').write_text(json.dumps(samples, indent=2), encoding='utf-8')
    preview = cv2.imread(str(diagnostic / f"frame-{samples[0]['index']:02}.jpg")) if samples else None
    if preview is not None:
        pixels = np.rint(corners * [preview.shape[1], preview.shape[0]]).astype(np.int32)
        cv2.polylines(preview, [pixels], True, (0, 0, 255), 2)
        cv2.imwrite(str(diagnostic/'fitted.jpg'), preview)
    (output/'calibration.json').write_text(json.dumps(dict(corners=corners.tolist(),edgeAgreement=agreement,saturationThreshold=saturation,valueThreshold=minimum_value,maskAttempts=attempts,seamInsets=seam_insets),indent=2),encoding='utf-8')
    return corners.tolist()


def crop_bounds(corners, width, height):
    p = np.asarray(corners) * [width, height]
    return (max(0, int(p[:, 0].min() - width * .035) // 2 * 2),
            max(0, int(p[:, 1].min() - height * .045) // 2 * 2),
            min(width // 2 * 2, int(p[:, 0].max() + width * .035) // 2 * 2),
            min(height // 2 * 2, int(p[:, 1].max() + height * .045) // 2 * 2))
