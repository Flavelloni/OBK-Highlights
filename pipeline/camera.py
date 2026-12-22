"""Estimate a stable cloth quadrilateral for each new recording."""
from pathlib import Path
import cv2
import numpy as np


def order_corners(points):
    points = np.asarray(points, np.float32)
    top = points[np.argsort(points[:, 1])[:2]]
    bottom = points[np.argsort(points[:, 1])[2:]]
    top = top[np.argsort(top[:, 0])]; bottom = bottom[np.argsort(bottom[:, 0])]
    return np.array([top[0], top[1], bottom[1], bottom[0]], np.float32)


def calibrate(video, duration, output):
    cap = cv2.VideoCapture(str(video)); quads = []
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
        hull = cv2.convexHull(contour); quad = None
        for epsilon in [.012, .018, .025, .035, .045]:
            polygon = cv2.approxPolyDP(hull, cv2.arcLength(hull, True) * epsilon, True)
            if len(polygon) == 4: quad = order_corners(polygon.reshape(4, 2)); break
        if quad is None: continue
        quad /= [w, h]
        if np.min(quad) < .035 or np.max(quad) > .96: continue
        quads.append(quad)
    cap.release()
    if len(quads) < 4: raise ValueError('Not enough unobscured frames to calibrate the table')
    median = np.median(quads, axis=0)
    deviations = np.max(np.linalg.norm(np.asarray(quads) - median, axis=2), axis=1)
    stable = np.asarray(quads)[deviations < .035]
    if len(stable) < 4 or len(stable) / len(quads) < .75:
        raise ValueError('Camera changes or inconsistent table geometry; skipped automatically')
    corners = np.median(stable, axis=0)
    # This pipeline expects the long table axis roughly vertical. Horizontal views
    # require separate calibration rather than silently swapping table dimensions.
    width = (np.linalg.norm(corners[1] - corners[0]) + np.linalg.norm(corners[2] - corners[3])) / 2
    height = (np.linalg.norm(corners[3] - corners[0]) + np.linalg.norm(corners[2] - corners[1])) / 2
    if height < width * .65: raise ValueError('Horizontal table camera is not calibrated by this version')
    return corners.tolist()


def crop_bounds(corners, width, height):
    p = np.asarray(corners) * [width, height]
    return (max(0, int(p[:, 0].min() - width * .035) // 2 * 2),
            max(0, int(p[:, 1].min() - height * .045) // 2 * 2),
            min(width // 2 * 2, int(p[:, 0].max() + width * .035) // 2 * 2),
            min(height // 2 * 2, int(p[:, 1].max() + height * .045) // 2 * 2))
