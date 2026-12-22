"""Find settled pool layouts and export the following shots using OpenCV + FFmpeg.

Edit VIDEO_PATH below, or pass a video on the command line. See pool_shots.md.
Timestamps in output folder names refer to the ORIGINAL broadcast when an
offset is supplied (or a download sidecar is present). No ball/player answers
are guessed; review the outputs before adding application meta.json files.
"""

from __future__ import annotations

import argparse
from collections import deque
import csv
from concurrent.futures import ThreadPoolExecutor
import copy
from dataclasses import asdict, dataclass
import json
import hashlib
import math
from pathlib import Path
import shutil
import subprocess
import time
import uuid

import cv2
import numpy as np


ROOT = Path(__file__).resolve().parents[1]
# Change these for another recording. Command-line arguments override them.
VIDEO_PATH = ROOT / "MagicCitySlate/AMDgls4nJhQ/robhall_vs_lanceireland/source.mp4"
OUTPUT_DIR = None  # None means timestamp folders alongside the input video.
SOURCE_OFFSET_SECONDS = None  # None reads <video>.download.json, otherwise 0.
# Optional normalized cloth corners (clockwise); None detects blue/green cloth.
TABLE_POLYGON = None


@dataclass
class Settings:
    sample_fps: float = 8.0
    analysis_width: int = 960
    still_seconds: float = 2.0
    motion_confirm_seconds: float = 0.125
    move_pixels: float = 0.9  # At analysis resolution, over a 0.375s baseline.
    before_seconds: float = 2.0
    after_seconds: float = 0.5
    min_shot_seconds: float = 0.25
    max_shot_seconds: float = 90.0
    min_clear_fraction: float = 0.87
    cloth_hue_tolerance: int = 17


@dataclass
class Observation:
    t: float
    balls: np.ndarray  # x, y, radius; analysis image coordinates.
    clear_fraction: float
    gray: np.ndarray | None = None
    occlusion: np.ndarray | None = None
    cloth: np.ndarray | None = None


@dataclass
class Shot:
    layout_seconds: float
    motion_start_seconds: float
    motion_end_seconds: float
    clip_start_seconds: float
    clip_end_seconds: float
    balls_before: int
    balls_after: int
    review: list[str]


def hms(value: str) -> float:
    total = 0.0
    for part in value.split(":"):
        total = 60 * total + float(part)
    return total


def timestamp(seconds: float) -> str:
    total = max(0, math.floor(seconds + 1e-6))
    return f"{total // 3600:02d}{total // 60 % 60:02d}{total % 60:02d}"


def open_video(path: Path):
    capture = cv2.VideoCapture(str(path))
    if not capture.isOpened():
        raise ValueError(f"Cannot open video: {path}")
    return capture


def probe(path: Path) -> dict:
    result = subprocess.run(
        [shutil.which("ffprobe") or "ffprobe", "-v", "error", "-show_streams",
         "-show_format", "-of", "json", str(path)],
        check=True, capture_output=True, text=True, encoding="utf-8")
    data = json.loads(result.stdout)
    stream = next(s for s in data["streams"] if s["codec_type"] == "video")
    numerator, denominator = stream["avg_frame_rate"].split("/")
    return {"width": int(stream["width"]), "height": int(stream["height"]),
            "duration": float(data["format"]["duration"]),
            "fps": float(numerator) / float(denominator)}


def resize(frame: np.ndarray, width: int) -> np.ndarray:
    height = round(frame.shape[0] * width / frame.shape[1])
    return cv2.resize(frame, (width, height), interpolation=cv2.INTER_AREA)


def cloth_colour(frame, mask):
    """Dominant cloth colour, rejecting all-green decoder/startup artefacts."""
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    inside = mask > 0
    coloured = (hsv[:, :, 1] > 100) & (hsv[:, :, 2] > 55)
    pixels = hsv[inside & coloured & (hsv[:, :, 0] >= 35) & (hsv[:, :, 0] <= 120)]
    if len(pixels) < np.count_nonzero(inside) * .45: return None
    histogram = np.bincount(pixels[:, 0], minlength=180)
    peak = int(np.argmax(np.convolve(histogram, np.ones(9), mode='same')))
    delta = np.abs(hsv[:, :, 0].astype(float) - peak)
    matches = coloured & (np.minimum(delta, 180-delta) < 13)
    # Corrupt startup frames tint the table AND surroundings the same green.
    # A real table has a distinct cloth / cushion-background boundary.
    outside = ~inside
    if np.any(outside) and np.mean(matches[outside]) > .70: return None
    sample = hsv[inside & matches]
    coverage = len(sample) / max(1, np.count_nonzero(inside))
    if coverage < .55: return None
    return float(np.median(sample[:, 0])), float(np.median(sample[:, 2])), coverage


def find_table(video: Path, info: dict, settings: Settings,
               polygon: list | None, output: Path) -> tuple[np.ndarray, float, float]:
    """Find the largest central cloth region across several frames, avoiding standby."""
    capture = open_video(video)
    width = settings.analysis_width
    height = round(info["height"] * width / info["width"])
    candidates = []
    # Do not learn a permanent colour from the first decodable frame. Include
    # the whole match and require agreement between multiple distinct samples.
    times = sorted({min(info['duration'] * .9, t) for t in (15, 30, 60, 120, 180, 240, 360, 600)}
                   | {info['duration'] * f for f in (.15, .35, .55, .75, .85)})
    for t in times:
        capture.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
        ok, frame = capture.read()
        if not ok:
            continue
        frame = resize(frame, width)
        hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
        cloth = cv2.inRange(hsv, np.array([35, 75, 65]), np.array([115, 255, 255]))
        if polygon is None:
            # Peripheral tables/signs are not the main playing surface.
            cloth[:round(height * 0.25), :] = 0
            cloth[round(height * 0.9):, :] = 0
            cloth[:, :round(width * 0.15)] = 0
            cloth[:, round(width * 0.85):] = 0
            contours, _ = cv2.findContours(cloth, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            if not contours:
                continue
            contour = max(contours, key=cv2.contourArea)
            hull = cv2.convexHull(contour)
            area = cv2.contourArea(contour)
            if area < width * height * 0.035:
                continue
            corners = cv2.approxPolyDP(hull, cv2.arcLength(hull, True) * 0.025, True)
            table = corners.reshape(-1, 2)
        else:
            table = np.rint(np.array(polygon) * [width, height]).astype(np.int32)
            mask = np.zeros((height, width), np.uint8)
            cv2.fillPoly(mask, [table], 255)
            area = np.count_nonzero(cloth & mask)
        mask = np.zeros((height, width), np.uint8)
        cv2.fillPoly(mask, [table], 255)
        colour = cloth_colour(frame, mask)
        if colour is not None:
            candidates.append((area, table, frame, t, colour))
    capture.release()
    if len(candidates) < 2:
        raise ValueError('No consistent blue/green cloth across multiple frames; recording needs retry or calibration')
    clusters = [[c for c in candidates if abs(c[4][0] - anchor[4][0]) < 13] for anchor in candidates]
    consistent = max(clusters, key=lambda group: (len(group), sum(c[4][2] for c in group)))
    if len(consistent) < 2 or len(consistent) < len(candidates) * .6:
        raise ValueError('Table colour changes across frames; recording needs retry or calibration')
    _, table, frame, t, _ = max(consistent, key=lambda c: c[4][2])
    mask = np.zeros((height, width), np.uint8)
    cv2.fillPoly(mask, [table.astype(np.int32)], 255)
    # Ignore the rails but retain balls touching cushions.
    mask = cv2.erode(mask, np.ones((3, 3), np.uint8))
    hue = float(np.median([c[4][0] for c in consistent]))
    value = float(np.median([c[4][1] for c in consistent]))
    preview = frame.copy()
    cv2.polylines(preview, [table.astype(np.int32)], True, (0, 0, 255), 2)
    detected = observe(frame, t, mask, hue, value, settings)
    for x, y, radius in detected.balls[:, :3]:
        cv2.circle(preview, (round(float(x)), round(float(y))), round(float(radius)),
                   (0, 255, 0), 1)
    cv2.putText(preview, f"Table mask, local time {t:.1f}s", (15, 25),
                cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)
    cv2.imwrite(str(output / "table-preview.jpg"), preview)
    return mask, hue, value


def observe(frame: np.ndarray, t: float, mask: np.ndarray,
            cloth_hue: float, cloth_value: float, settings: Settings) -> Observation:
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    hue_delta = np.abs(hsv[:, :, 0].astype(np.float32) - cloth_hue)
    hue_delta = np.minimum(hue_delta, 180 - hue_delta)
    cloth = ((hue_delta < settings.cloth_hue_tolerance) &
             (hsv[:, :, 1] > 105) & (hsv[:, :, 2] > cloth_value * 0.68))
    inside = mask > 0
    clear_fraction = np.count_nonzero(cloth & inside) / np.count_nonzero(inside)
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    ys, xs = np.where(inside)
    x0, y0 = int(xs.min()), int(ys.min())
    x1, y1 = int(xs.max()) + 1, int(ys.max()) + 1
    balls = []
    scale = settings.analysis_width / 960
    objects = np.where(inside & ~cloth, 255, 0).astype(np.uint8)
    # A disk-shaped opening separates a thin cue from a touching ball, unlike
    # raw contours or circle voting, whose center shifts as a player feathers.
    kernel_size = max(3, round(7 * scale) | 1)
    objects = cv2.morphologyEx(objects, cv2.MORPH_OPEN,
                              cv2.getStructuringElement(cv2.MORPH_ELLIPSE,
                                                        (kernel_size, kernel_size)))
    contours, _ = cv2.findContours(objects[y0:y1, x0:x1], cv2.RETR_EXTERNAL,
                                   cv2.CHAIN_APPROX_SIMPLE)
    occlusion = np.zeros_like(mask)
    for contour in contours:
        if cv2.contourArea(contour) > 1000 * scale**2:
            cv2.drawContours(occlusion[y0:y1, x0:x1], [contour], -1, 255, -1)
    occlusion = cv2.dilate(occlusion, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11)))
    circles = []
    for contour in contours:
        area = cv2.contourArea(contour)
        if not 25 * scale**2 <= area <= 700 * scale**2:
            continue
        _, _, w, h = cv2.boundingRect(contour)
        if not 0.6 <= w / h <= 1.65:
            continue
        perimeter = cv2.arcLength(contour, True)
        if 4 * math.pi * area / max(perimeter**2, 1) < 0.50:
            continue
        (cx, cy), radius = cv2.minEnclosingCircle(contour)
        if radius <= 15 * scale:
            circles.append((cx + x0, cy + y0, radius))
    for cx, cy, radius in circles:
        if not inside[round(cy), round(cx)]:
            continue
        xa, xb = max(0, int(cx - 1.8 * radius)), min(frame.shape[1], int(cx + 1.8 * radius + 1))
        ya, yb = max(0, int(cy - 1.8 * radius)), min(frame.shape[0], int(cy + 1.8 * radius + 1))
        yy, xx = np.ogrid[ya:yb, xa:xb]
        dist = (xx - cx)**2 + (yy - cy)**2
        disk = dist < (radius * 0.7)**2
        ring = (dist > (radius * 1.15)**2) & (dist < (radius * 1.75)**2)
        local_cloth = cloth[ya:yb, xa:xb] & inside[ya:yb, xa:xb]
        # Circular textures on clothes/heads are not balls on the cloth.
        if np.mean(local_cloth[disk]) > 0.75 or np.mean(local_cloth[ring]) < 0.45:
            continue
        balls.append((cx, cy, radius))
    return Observation(t, np.array(balls, dtype=np.float32).reshape(-1, 3), clear_fraction,
                       gray, occlusion, cloth & inside)


def match_balls(a: np.ndarray, b: np.ndarray, max_distance: float) -> list[tuple[int, int, float]]:
    """Greedy one-to-one geometric matches, anchoring unchanged balls first."""
    if not len(a) or not len(b):
        return []
    distances = np.linalg.norm(a[:, None, :2] - b[None, :, :2], axis=2)
    radius_ratio = a[:, None, 2] / b[None, :, 2]
    distances[(radius_ratio < 0.55) | (radius_ratio > 1.8)] = np.inf
    matches = []
    for flat in np.argsort(distances, axis=None):
        i, j = np.unravel_index(flat, distances.shape)
        distance = distances[i, j]
        if distance > max_distance:
            break
        if not any(old_i == i or old_j == j for old_i, old_j, _ in matches):
            matches.append((int(i), int(j), float(distance)))
    return matches


def moving_count(previous: Observation, current: Observation, settings: Settings) -> int:
    scale = settings.analysis_width / 960
    fast_count = 0
    if previous.gray is not None and current.gray is not None:
        if not len(previous.balls) or not len(current.balls):
            return 0
        blocked = cv2.bitwise_or(previous.occlusion, current.occlusion)
        delta = cv2.absdiff(previous.gray, current.gray)
        changed = np.where((delta > 18) & (blocked == 0), 255, 0).astype(np.uint8)
        changed = cv2.morphologyEx(changed, cv2.MORPH_OPEN,
                                   cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5)))
        contours, _ = cv2.findContours(changed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        ball_positions = np.vstack((previous.balls[:, :3], current.balls[:, :3]))
        for contour in contours:
            area = cv2.contourArea(contour)
            x, y, w, h = cv2.boundingRect(contour)
            if not 12 * scale**2 <= area <= 700 * scale**2 or not 0.45 <= w / h <= 2.2:
                continue
            center = np.array([x + w / 2, y + h / 2])
            distances = np.linalg.norm(ball_positions[:, :2] - center, axis=1)
            if np.any(distances < ball_positions[:, 2] * 1.5):
                fast_count += 1
        points = previous.balls[:, :2].reshape(-1, 1, 2).copy()
        tracked, status, error = cv2.calcOpticalFlowPyrLK(
            previous.gray, current.gray, points, None, winSize=(21, 21), maxLevel=3)
        back, back_status, _ = cv2.calcOpticalFlowPyrLK(
            current.gray, previous.gray, tracked, None, winSize=(21, 21), maxLevel=3)
        count = 0
        for i, point in enumerate(tracked[:, 0]):
            old_x, old_y = np.rint(points[i, 0]).astype(int)
            new_x, new_y = np.rint(point).astype(int)
            height, width = blocked.shape
            if not (0 <= old_x < width and 0 <= old_y < height and
                    0 <= new_x < width and 0 <= new_y < height):
                continue
            if blocked[old_y, old_x] or blocked[new_y, new_x]:
                continue
            if not status[i, 0] or not back_status[i, 0] or error[i, 0] > 25:
                continue
            if np.linalg.norm(back[i, 0] - points[i, 0]) > 0.8 * scale:
                continue
            distance = np.linalg.norm(point - points[i, 0])
            distances = np.linalg.norm(current.balls[:, :2] - point, axis=1)
            j = int(np.argmin(distances))
            if distance >= settings.move_pixels * scale and distances[j] < 3.5 * scale:
                count += 1
        return max(count, fast_count)
    pairs = match_balls(previous.balls, current.balls, 90 * scale)
    return sum(distance >= settings.move_pixels * scale for _, _, distance in pairs)


def layout_changed(before: Observation, after: Observation, settings: Settings) -> bool:
    # An arm passing over the table should not produce a saved shot if the balls
    # finish in the same places. A potted ball legitimately disappears.
    if before.gray is not None and after.gray is not None:
        for x, y, radius in before.balls[:, :3]:
            ix, iy = round(float(x)), round(float(y))
            if after.occlusion is not None and after.occlusion[iy, ix]:
                continue
            r = max(2, round(float(radius) * 0.65))
            first = before.gray[iy-r:iy+r+1, ix-r:ix+r+1]
            last = after.gray[iy-r:iy+r+1, ix-r:ix+r+1]
            if first.size and first.shape == last.shape:
                if np.median(cv2.absdiff(first, last)) > 22:
                    return True
        return False
    unchanged = match_balls(before.balls, after.balls, 8 * settings.analysis_width / 960)
    # Both an old and a new position must exist; a circle merely appearing or
    # disappearing when a cue passes over it is not evidence of a shot.
    return len(unchanged) < min(len(before.balls), len(after.balls))


def departed_count(reference: Observation | None, current: Observation) -> int:
    """A known settled ball reveals cloth at its old position when struck.

    Unlike an arbitrary moving contour, this does not fire for a cue passing
    over the cloth or a person occluding a ball. Keep the reference fixed during
    aiming so small center-estimation changes cannot follow an actual roll.
    """
    if reference is None or reference.gray is None or current.cloth is None:
        return 0
    count = 0
    for x, y, radius in reference.balls[:, :3]:
        ix, iy = round(float(x)), round(float(y))
        if current.occlusion[iy, ix] or (reference.occlusion is not None and reference.occlusion[iy, ix]):
            continue
        r = max(2, round(float(radius) * 0.60))
        patch = np.s_[iy-r:iy+r+1, ix-r:ix+r+1]
        if reference.cloth is not None and np.mean(reference.cloth[patch]) > 0.40:
            continue
        if np.mean(current.cloth[patch]) < 0.80:
            continue
        if np.median(cv2.absdiff(reference.gray[patch], current.gray[patch])) > 22:
            count += 1
    return count


class Segmenter:
    """Stable layout -> confirmed ball movement -> settled layout -> next shot."""

    def __init__(self, settings: Settings, duration: float):
        self.settings = settings
        self.duration = duration
        self.quiet_since = None
        self.layout = None
        self.reference = None
        self.shot_layout = None
        self.pending_motion = None
        self.active_start = None
        self.last_motion = None
        self.shots: list[Shot] = []
        self.rejected = []

    def feed(self, obs: Observation, moving: bool):
        cfg = self.settings
        clear = obs.clear_fraction >= cfg.min_clear_fraction and len(obs.balls) >= 1
        if moving:
            self.quiet_since = None
            if self.layout is not None:
                if self.pending_motion is None:
                    self.pending_motion = obs.t
                if obs.t - self.pending_motion >= cfg.motion_confirm_seconds:
                    if self.active_start is None:
                        self.active_start = self.pending_motion
                        self.shot_layout = self.layout
                    self.last_motion = obs.t
            return

        if self.quiet_since is None:
            self.quiet_since = obs.t
        if obs.t - self.quiet_since < cfg.still_seconds or not clear:
            return

        if self.active_start is not None:
            start, end = self.active_start, self.last_motion
            reasons = []
            if end - start < cfg.min_shot_seconds:
                reasons.append("motion_too_short")
            if end - start > cfg.max_shot_seconds:
                reasons.append("motion_too_long_possible_racking")
            if not layout_changed(self.shot_layout, obs, cfg):
                reasons.append("layout_unchanged_possible_player_movement")
            if reasons:
                self.rejected.append({"start": start, "end": end, "reasons": reasons})
            else:
                review = []
                if self.shot_layout.t < start - 15:
                    review.append("layout_is_more_than_15s_before_shot")
                if len(self.shot_layout.balls) - len(obs.balls) > 3:
                    review.append("many_balls_disappeared_possible_occlusion_or_racking")
                if start < cfg.before_seconds:
                    review.append("preroll_clamped_to_video_start")
                if end + cfg.after_seconds > self.duration:
                    review.append("postroll_clamped_to_video_end")
                self.shots.append(Shot(
                    self.shot_layout.t, start, end, max(0, start - cfg.before_seconds),
                    min(self.duration, end + cfg.after_seconds),
                    len(self.shot_layout.balls), len(obs.balls), review))
            self.reference = obs
            self.layout = obs
        elif (self.reference is None or obs.clear_fraction > self.reference.clear_fraction + 0.02
              or len(obs.balls) > len(self.reference.balls) + 2
              or obs.t - self.reference.t > 30):
            # Refresh after a new rack or a long aiming interval. Otherwise an
            # almost-empty end-of-rack reference can persist into the next rack.
            self.reference = obs
        # Pin the FIRST settled frame. Updating it while a player aims reveals
        # the next shot. Report selection below aligns it with the previous clip.
        if self.layout is None:
            self.layout = obs
        self.active_start = None
        self.last_motion = None
        self.pending_motion = None

    def finish(self):
        if self.active_start is not None:
            self.rejected.append({"start": self.active_start,
                                  "reasons": ["video_ended_before_confirmed_settle"]})


def analyze(video: Path, output: Path, info: dict, settings: Settings,
            polygon: list | None, start: float = 0, limit: float | None = None) -> dict:
    mask, hue, value = find_table(video, info, settings, polygon, output)
    ys, xs = np.where(mask > 0)
    x0, x1 = max(0, int(xs.min()) - 25), min(mask.shape[1], int(xs.max()) + 26)
    y0, y1 = max(0, int(ys.min()) - 25), min(mask.shape[0], int(ys.max()) + 26)
    analysis_mask = mask[y0:y1, x0:x1]
    duration = min(info["duration"], start + limit) if limit is not None else info["duration"]
    segmenter = Segmenter(settings, duration)
    history = deque()
    capture = open_video(video)
    capture.set(cv2.CAP_PROP_POS_MSEC, start * 1000)
    # Actual sample times come from the decoder, avoiding rounded frame-stride
    # drift for 29.97fps videos. Frames between samples are grabbed, not resized.
    next_sample = start
    next_report = start
    wall_start = time.monotonic()
    with (output / "motion.csv").open("w", newline="", encoding="utf-8") as csv_file:
        writer = csv.writer(csv_file)
        writer.writerow(["local_seconds", "balls", "moving_balls", "cloth_fraction", "shots"])
        while capture.grab():
            t = capture.get(cv2.CAP_PROP_POS_MSEC) / 1000
            if t >= duration:
                break
            if t + 1e-5 < next_sample:
                continue
            ok, frame = capture.retrieve()
            if not ok:
                raise RuntimeError(f"Could not decode frame at {t:.3f}s")
            next_sample += 1 / settings.sample_fps
            analysis_frame = resize(frame, settings.analysis_width)[y0:y1, x0:x1]
            obs = observe(analysis_frame, t, analysis_mask, hue, value, settings)
            while history and obs.t - history[0].t > 0.4:
                history.popleft()
            if segmenter.reference is not None and segmenter.active_start is None:
                count = departed_count(segmenter.reference, obs)
            else:
                count = moving_count(history[0], obs, settings) if history else 0
            segmenter.feed(obs, count > 0)
            history.append(obs)
            writer.writerow([f"{t:.3f}", len(obs.balls), count,
                             f"{obs.clear_fraction:.4f}", len(segmenter.shots)])
            if t >= next_report:
                elapsed = max(0.01, time.monotonic() - wall_start)
                print(f"Analyzed {t:.0f}/{duration:.0f}s; {len(segmenter.shots)} shots; "
                      f"{(t - start) / elapsed:.1f}x realtime", flush=True)
                next_report = t + 60
    capture.release()
    segmenter.finish()
    return {"video": str(video.resolve()), "video_info": info,
            "motion_csv": str((output / "motion.csv").resolve()),
            "settings": asdict(settings), "analysis_start_seconds": start,
            "analysis_end_seconds": duration,
            "table_polygon": (np.array(polygon).tolist() if polygon else None),
            "table_bounds_normalized": [float(xs.min() / mask.shape[1]),
                                        float(ys.min() / mask.shape[0]),
                                        float((xs.max() + 1) / mask.shape[1]),
                                        float((ys.max() + 1) / mask.shape[0])],
            "cloth_hue": hue, "shots": [asdict(s) for s in segmenter.shots],
            "rejected": segmenter.rejected,
            "elapsed_seconds": time.monotonic() - wall_start}


def select_early_layouts(report: dict):
    """Use the frame immediately after the previous clip, never late aiming.

    Allow at most two seconds for an obscured table to clear. If it stays
    obscured, retain the early frame and flag it instead of waiting until aiming.
    The first shot uses the first confirmed settled layout in the analyzed file.
    """
    with Path(report["motion_csv"]).open(newline="", encoding="utf-8") as file:
        rows = list(csv.DictReader(file))
    cfg = report["settings"]
    frame = 1 / report["video_info"]["fps"]
    sample = 1 / cfg["sample_fps"]
    quiet = []
    last_motion = report["analysis_start_seconds"]
    for row in rows:
        t = float(row["local_seconds"])
        if int(row["moving_balls"]):
            last_motion = t
        quiet.append(int(row["moving_balls"]) == 0 and int(row["balls"]) > 0
                     and float(row["cloth_fraction"]) >= cfg["min_clear_fraction"]
                     and t - last_motion >= cfg["still_seconds"] - sample - .002)
    for i, shot in enumerate(report["shots"]):
        if "postroll_trim" in shot:
            # An explicit re-export is selecting screenshots again, unlike the
            # clip-only migration which deliberately preserves old captures.
            shot["postroll_trim"]["screenshots_preserved"] = False
        target = (report["shots"][i-1]["clip_end_seconds"] + frame if i
                  else report["analysis_start_seconds"])
        end = shot["motion_start_seconds"]
        shot["review"] = [reason for reason in shot["review"]
                          if reason not in {"layout_is_more_than_15s_before_shot",
                                            "early_layout_table_obscured", "short_gap_between_shots"}]
        if target >= end:
            target = (report["shots"][i-1]["motion_end_seconds"] + end) / 2
            shot["review"].append("short_gap_between_shots")
        before = [j for j, row in enumerate(rows) if target <= float(row["local_seconds"]) < end]
        if not before:
            raise ValueError(f"No frame available before shot {i+1}")
        latest_allowed = min(end, target + 2) if i else end
        candidates = [j for j in before if quiet[j] and float(rows[j]["local_seconds"]) < latest_allowed]
        if candidates:
            j = candidates[0]
            # Preserve the exact clip boundary if its nearest sample is clear.
            chosen = target if i and float(rows[j]["local_seconds"]) - target <= sample + .002 else float(rows[j]["local_seconds"])
        else:
            j, chosen = before[0], target
            shot["review"].append("early_layout_table_obscured")
        shot["layout_seconds"] = chosen
        shot["layout_target_seconds"] = target
        shot["layout_reference"] = "previous_clip_end" if i else "first_settled_frame"
        shot["layout_delay_seconds"] = chosen - target
        shot["balls_before"] = int(rows[j]["balls"])
    report["layout_policy"] = "first_settled_frame_after_previous_clip_v1"


def assign_folders(report: dict, offset: float):
    used = set()
    for shot in report["shots"]:
        base = timestamp(offset + shot["layout_seconds"])
        name, suffix = base, 2
        while name in used:
            name = f"{base}_{suffix}"
            suffix += 1
        used.add(name)
        shot["folder"] = name
        shot["source_layout_seconds"] = offset + shot["layout_seconds"]
        shot["source_motion_start_seconds"] = offset + shot["motion_start_seconds"]
        shot["source_motion_end_seconds"] = offset + shot["motion_end_seconds"]


def refresh_existing_layouts(video: Path, output: Path, original: dict, report: dict, offset: float):
    """Stage new JPEGs, back up originals, rename folders, preserve MP4 bytes."""
    if any((output / shot["folder"] / "screenshot.jpg").exists() for shot in original["shots"]):
        raise ValueError("This output contains preserved screenshot.jpg files. Refresh into a new output folder "
                         "instead, then recalibrate/review schematics and rerun crop_pool_layouts.py.")
    assign_folders(report, offset)
    old_names = [shot["folder"] for shot in original["shots"]]
    new_names = [shot["folder"] for shot in report["shots"]]
    if len(set(old_names)) != len(old_names):
        raise ValueError("Duplicate source folders")
    for name in set(old_names + new_names):
        path = output / name
        if path.resolve().parent != output.resolve():
            raise ValueError(f"Folder outside output directory: {name}")
        if name in new_names and path.exists() and name not in old_names:
            raise FileExistsError(path)
    for name in old_names:
        for filename in ("layout.jpg", "clip.mp4"):
            if not (output / name / filename).is_file():
                raise FileNotFoundError(output / name / filename)
    backup = ROOT / ".tmp" / ("layout-refresh-" + uuid.uuid4().hex[:12])
    backup.mkdir(parents=True)
    staged = backup / "new-layouts"
    staged.mkdir()
    mapping = [{"old": old, "new": new} for old, new in zip(old_names, new_names)]
    (backup / "mapping.json").write_text(json.dumps(mapping, indent=2) + "\n", encoding="utf-8")
    for file in output.iterdir():
        if file.is_file() and (file.name in {"shots.json", "validation.json"} or file.name.startswith("review-")):
            shutil.copy2(file, backup / file.name)
    hashes = {}
    for name in old_names:
        saved = backup / name
        saved.mkdir()
        for filename in ("layout.jpg", "timing.json"):
            if (output / name / filename).exists():
                shutil.copy2(output / name / filename, saved / filename)
        with (output / name / "clip.mp4").open("rb") as file:
            hashes[name] = hashlib.file_digest(file, "sha256").hexdigest()
    (backup / "clip-hashes.json").write_text(json.dumps(hashes, indent=2) + "\n", encoding="utf-8")

    def screenshot(item):
        index, shot = item
        destination = staged / f"{index:04d}.jpg"
        subprocess.run([shutil.which("ffmpeg") or "ffmpeg", "-hide_banner", "-loglevel", "error",
                        "-nostdin", "-y", "-ss", str(shot["layout_seconds"]), "-i", str(video),
                        "-frames:v", "1", "-q:v", "2", str(destination)], check=True)
        image = cv2.imread(str(destination))
        if image is None or image.shape[:2] != (report["video_info"]["height"], report["video_info"]["width"]):
            raise RuntimeError(f"Invalid staged screenshot {index}")
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(screenshot, enumerate(report["shots"])))
    # Evacuate every old name first, so renames cannot collide with another pair.
    moves = output / (".layout-moves-" + uuid.uuid4().hex[:12])
    moves.mkdir()
    for index, name in enumerate(old_names):
        (output / name).rename(moves / str(index))
    for index, (old, shot) in enumerate(zip(old_names, report["shots"])):
        directory = output / shot["folder"]
        (moves / str(index)).rename(directory)
        (staged / f"{index:04d}.jpg").replace(directory / "layout.jpg")
        if (directory / "timing.json").exists():
            (directory / "timing.json").write_text(json.dumps(shot, indent=2) + "\n", encoding="utf-8")
        with (directory / "clip.mp4").open("rb") as file:
            if hashlib.file_digest(file, "sha256").hexdigest() != hashes[old]:
                raise RuntimeError(f"Clip changed during refresh: {old}")
    moves.rmdir()
    for file in list(output.iterdir()):
        if file.is_file() and (file.name == "validation.json" or file.name.startswith("review-")):
            file.replace(backup / file.name)
    report["layout_refresh_backup"] = str(backup)
    (output / "shots.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Refreshed {len(report['shots'])} screenshots; MP4 hashes unchanged. Backup: {backup}", flush=True)


def export(video: Path, output: Path, report: dict, offset: float, overwrite: bool):
    """Export silent H.264 clips; leave audio in the original recording untouched."""
    ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
    assign_folders(report, offset)
    for index, shot in enumerate(report["shots"], 1):
        name = shot["folder"]
        directory = output / name
        directory.mkdir(parents=True, exist_ok=True)
        shot["folder"] = name
        shot["source_layout_seconds"] = offset + shot["layout_seconds"]
        shot["source_motion_start_seconds"] = offset + shot["motion_start_seconds"]
        shot["source_motion_end_seconds"] = offset + shot["motion_end_seconds"]
        if (directory / "layout-crop.json").exists():
            raise ValueError(f"Refusing to overwrite cropped/annotated output: {directory}. Use a new output folder.")
        destinations = [directory / "screenshot.jpg", directory / "clip.mp4"]
        if not overwrite and any(p.exists() for p in [*destinations, directory / "timing.json", directory / "layout.jpg"]):
            raise FileExistsError(f"Output exists: {directory}. Use --overwrite intentionally.")
        # Accurate input seeking + re-encoding avoids stream-copy keyframe errors.
        subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
                        "-ss", str(shot["layout_seconds"]), "-i", str(video),
                        "-frames:v", "1", "-q:v", "2", str(destinations[0])], check=True)
        partial = directory / "clip.partial.mp4"
        subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
                        "-ss", str(shot["clip_start_seconds"]), "-i", str(video),
                        "-t", str(shot["clip_end_seconds"] - shot["clip_start_seconds"]),
                        "-map", "0:v:0", "-an", "-c:v", "libx264",
                        "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
                        "-movflags", "+faststart",
                        str(partial)], check=True)
        partial.replace(destinations[1])
        (directory / "timing.json").write_text(
            json.dumps(shot, indent=2) + "\n", encoding="utf-8")
        print(f"Exported {index}/{len(report['shots'])}: {name}", flush=True)


def main():
    cv2.setNumThreads(2)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video", nargs="?", type=Path, default=VIDEO_PATH)
    parser.add_argument("--output", type=Path, default=OUTPUT_DIR)
    parser.add_argument("--offset", type=hms, default=SOURCE_OFFSET_SECONDS)
    parser.add_argument("--table", help="Normalized corners, e.g. '0.35,0.41;0.62,0.41;0.73,0.78;0.27,0.78'")
    parser.add_argument("--sample-fps", type=float, default=8)
    parser.add_argument("--still-seconds", type=float, default=2.0)
    parser.add_argument("--move-pixels", type=float, default=0.9)
    parser.add_argument("--min-clear-fraction", type=float, default=0.87)
    parser.add_argument("--start", type=hms, default=0, help="Local analysis start, for calibration")
    parser.add_argument("--limit", type=float, help="Analyze only this many seconds")
    parser.add_argument("--analyze-only", action="store_true")
    parser.add_argument("--export-report", type=Path, help="Export a previously analyzed report")
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--refresh-layouts", action="store_true", help="Refresh existing JPEGs and folder timestamps, preserving clips with a backup")
    args = parser.parse_args()
    if args.refresh_layouts and (not args.export_report or args.analyze_only):
        parser.error("--refresh-layouts requires --export-report and cannot use --analyze-only")
    video = args.video.resolve()
    output = args.output.resolve() if args.output else video.parent
    output.mkdir(parents=True, exist_ok=True)
    offset = args.offset
    if offset is None:
        sidecar = video.with_suffix(".download.json")
        offset = (json.loads(sidecar.read_text(encoding="utf-8"))["source_offset_seconds"]
                  if sidecar.exists() else 0.0)
    if args.export_report:
        report = json.loads(args.export_report.read_text(encoding="utf-8"))
        report.setdefault("motion_csv", str((args.export_report.parent / "motion.csv").resolve()))
        if Path(report["video"]).resolve() != video:
            parser.error("The report was generated for a different input video")
        # A report records its source offset; an explicit --offset overrides it.
        if args.offset is None:
            offset = report.get("source_offset_seconds", offset)
    else:
        if args.sample_fps <= 0 or args.still_seconds <= 0 or args.move_pixels <= 0:
            parser.error("Sampling rate, still duration and movement threshold must be positive")
        if not 0 < args.min_clear_fraction <= 1:
            parser.error("Clear fraction must be in (0, 1]")
        info = probe(video)
        if args.start < 0 or args.start >= info["duration"] or (args.limit is not None and args.limit <= 0):
            parser.error("Analysis start must be within the video and limit must be positive")
        polygon = TABLE_POLYGON
        if args.table:
            polygon = [[float(v) for v in point.split(",")] for point in args.table.split(";")]
            if len(polygon) < 3 or any(len(p) != 2 or any(v < 0 or v > 1 for v in p) for p in polygon):
                parser.error("Table must contain at least three normalized x,y corners")
        settings = Settings(sample_fps=args.sample_fps, still_seconds=args.still_seconds,
                            move_pixels=args.move_pixels, min_clear_fraction=args.min_clear_fraction)
        report = analyze(video, output, info, settings, polygon, args.start, args.limit)
    report["source_offset_seconds"] = offset
    original = copy.deepcopy(report)
    select_early_layouts(report)
    if args.refresh_layouts:
        refresh_existing_layouts(video, output, original, report, offset)
        return
    report_path = output / "shots.json"
    report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if not args.analyze_only:
        export(video, output, report, offset, args.overwrite)
        report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Done: {len(report['shots'])} shots, {len(report['rejected'])} rejected events. "
          f"Report: {report_path}", flush=True)


if __name__ == "__main__":
    main()
