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


def quadrilateral(mask):
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not contours: raise ValueError('No table cloth found')
    contour = max(contours, key=cv2.contourArea)
    hull = cv2.convexHull(contour); quad = None
    for epsilon in [.012, .018, .025, .035, .045]:
        polygon = cv2.approxPolyDP(hull, cv2.arcLength(hull, True) * epsilon, True)
        if len(polygon) == 4: quad = order_corners(polygon.reshape(4, 2)); break
    if quad is None: raise ValueError('Cloth boundary is not a quadrilateral')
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


def calibrate(video, duration, output):
    cap = cv2.VideoCapture(str(video)); masks = []
    for t in np.linspace(min(20, duration * .1), max(1, duration - 10), 14):
        cap.set(cv2.CAP_PROP_POS_MSEC, float(t) * 1000)
        ok, frame = cap.read()
        if not ok: continue
        frame = cv2.resize(frame, (960, round(frame.shape[0] * 960 / frame.shape[1])))
        h, w = frame.shape[:2]; hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
        cloth = cv2.inRange(hsv, np.array([35, 65, 55]), np.array([120, 255, 255]))
        cloth[:round(h * .07)] = 0; cloth[round(h * .96):] = 0
        cloth[:, :round(w * .06)] = 0; cloth[:, round(w * .94):] = 0
        cloth = cv2.morphologyEx(cloth, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
        contours, _ = cv2.findContours(cloth, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not contours: continue
        contour = max(contours, key=cv2.contourArea)
        if not .055 < cv2.contourArea(contour) / (w * h) < .85: continue
        masks.append(cloth)
    cap.release()
    corners,agreement = stable_table(masks)
    # This pipeline expects the long table axis roughly vertical. Horizontal views
    # require separate calibration rather than silently swapping table dimensions.
    width = (np.linalg.norm(corners[1] - corners[0]) + np.linalg.norm(corners[2] - corners[3])) / 2
    height = (np.linalg.norm(corners[3] - corners[0]) + np.linalg.norm(corners[2] - corners[1])) / 2
    if height < width * .65: raise ValueError('Horizontal table camera is not calibrated by this version')
    output=Path(output);output.mkdir(parents=True,exist_ok=True)
    (output/'calibration.json').write_text(json.dumps(dict(corners=corners.tolist(),edgeAgreement=agreement),indent=2),encoding='utf-8')
    return corners.tolist()


def crop_bounds(corners, width, height):
    p = np.asarray(corners) * [width, height]
    return (max(0, int(p[:, 0].min() - width * .035) // 2 * 2),
            max(0, int(p[:, 1].min() - height * .045) // 2 * 2),
            min(width // 2 * 2, int(p[:, 0].max() + width * .035) // 2 * 2),
            min(height // 2 * 2, int(p[:, 1].max() + height * .045) // 2 * 2))
