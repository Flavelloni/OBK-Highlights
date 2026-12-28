"""Synthetic geometry/safety regressions, not a real-jump accuracy benchmark."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

from pipeline import jump, tracker
from pipeline.run import export_clip
from pipeline.selection import review_highlights, automatic_highlights
from pipeline.tests.test_tracker import track


SIZE = (960, 540)
INVERSE = cv2.getPerspectiveTransform(np.array([[0, 0], [1, 0], [1, 2], [0, 2]], np.float32),
    np.array([[300, 100], [600, 100], [800, 500], [100, 500]], np.float32))
ORIGIN = np.array([.5, 1.2])
BALL, BACK = jump.project(INVERSE, [ORIGIN, ORIGIN + [.35, 0]])
FLAT = (BACK - BALL) / np.linalg.norm(BACK - BALL)
UP = jump.table_up(INVERSE, SIZE, ORIGIN)


def scene(raised=True, offset=(0, 0), thickness=5, side=1):
    image = np.zeros((SIZE[1], SIZE[0], 3), np.uint8)
    image[:] = [140, 85, 20]
    shaft = FLAT * side + (UP * 1.6 if raised else 0)
    shaft /= np.linalg.norm(shaft)
    start = BALL + offset
    cv2.line(image, tuple(np.rint(start + shaft * 12).astype(int)),
        tuple(np.rint(start + shaft * 180).astype(int)), (190, 210, 225), thickness)
    cv2.circle(image, tuple(np.rint(BALL).astype(int)), 6, (245, 245, 245), -1)
    return image


def short_pot(scratch=False):
    cue = track(0, [(0, .5, 1.2), (1, .5, 1.2), (1.35, .3, 1.2), (1.7, .2, 1.3), (3, .2, 1.3)], True)
    if scratch:
        cue = track(0, [(0, .5, 1.2), (1, .5, 1.2), (1.35, .3, 1.2), (2.2, .99, 1.99)], True)
    obj = track(1, [(0, .3, 1.2), (1.35, .3, 1.2), (2, .02, 1.01)])
    result = tracker.classify([cue, obj], 1, 3, for_review=True)
    result.update(start=0, end=3, motionStart=1, motionEnd=2.3, clearFraction=1,
        tracks=[dict(id=t.id, samples=t.samples, colour=t.colour.tolist(), white=float(t.whites[0])) for t in (cue, obj)])
    return result


class ShaftTests(unittest.TestCase):
    def detect(self, frame, flat=FLAT, up=UP):
        return jump.shaft_in_frame(frame, BALL, flat, up, 6)

    def test_raised_thin_shaft_is_a_proxy_not_3d_proof(self):
        found = self.detect(scene())
        self.assertIsNotNone(found)
        self.assertGreater(found['departureDegrees'], 18)

    def test_flat_cue_is_rejected_even_if_it_looks_steep_in_image(self):
        self.assertIsNone(self.detect(scene(False)))
        rotation = cv2.getRotationMatrix2D(tuple(BALL), -60, 1)
        rotated = cv2.warpAffine(scene(False), rotation, SIZE)
        self.assertIsNone(self.detect(rotated, rotation[:, :2] @ FLAT, rotation[:, :2] @ UP))

    def test_camera_roll_preserves_relative_geometry(self):
        rotation = cv2.getRotationMatrix2D(tuple(BALL), -20, 1)
        self.assertIsNotNone(self.detect(cv2.warpAffine(scene(), rotation, SIZE),
            rotation[:, :2] @ FLAT, rotation[:, :2] @ UP))

    def test_broad_arm_or_unrelated_line_or_wrong_direction_rejected(self):
        for frame in (scene(thickness=35), scene(offset=(90, 60)), scene(side=-1)):
            with self.subTest(): self.assertIsNone(self.detect(frame))

    def test_parallel_projection_is_ambiguous_not_a_jump(self):
        self.assertIsNone(self.detect(scene(), up=FLAT))

    def test_blank_frame_is_not_evidence(self):
        frame = np.zeros((540, 960, 3), np.uint8)
        self.assertIsNone(self.detect(frame))

    def test_initial_travel_needs_still_history_and_contiguous_movement(self):
        result = short_pot()
        pot = result['pots'][0]
        cue = result['tracks'][0]
        self.assertIsNotNone(jump.initial_direction(cue, pot['cueStart'], pot['contactTime']))
        self.assertIsNone(jump.initial_direction(dict(cue, samples=cue['samples'][35:]), pot['cueStart'], pot['contactTime']))


class JumpPipelineTests(unittest.TestCase):
    def video(self, directory, mode='raised'):
        path = Path(directory) / 'test.avi'
        writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*'MJPG'), 30, SIZE)
        self.assertTrue(writer.isOpened())
        try:
            for i in range(60):
                image = scene(mode != 'flat')
                if mode == 'one-frame' and i not in (3, 4): image = scene(False)
                if mode != 'frozen':
                    cv2.rectangle(image, (10, 10), (40, 40), (i * 4, i * 4, i * 4), -1)
                writer.write(image)
        finally: writer.release()
        return path

    def test_decoded_short_pot_becomes_review_candidate_with_warning(self):
        result = short_pot()
        self.assertFalse(result['accepted'])
        self.assertEqual(result['pots'][0]['tags'], [])
        with tempfile.TemporaryDirectory() as directory:
            jump.scan(self.video(directory), result, INVERSE, SIZE)
        self.assertTrue(result['accepted'])
        pot = result['pots'][0]
        self.assertEqual(pot['tags'], ['jump'])
        self.assertTrue(pot['reviewOnly'])
        self.assertFalse(pot['jumpEvidence']['airborneVerified'])
        self.assertGreaterEqual(len(pot['jumpEvidence']['frames']), 3)
        selected = review_highlights(result)
        self.assertEqual(len(selected), 1)
        self.assertIn(jump.WARNING, selected[0]['reviewWarnings'])
        self.assertEqual(automatic_highlights(result), [])

    def test_flat_or_transient_or_frozen_video_is_not_jump(self):
        for mode in ('flat', 'one-frame', 'frozen'):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as directory:
                result = short_pot()
                jump.scan(self.video(directory, mode), result, INVERSE, SIZE)
                self.assertFalse(result['accepted'])
                self.assertNotIn('jumpEvidence', result['pots'][0])

    def test_unreliable_cue_or_contact_never_decodes_or_guesses_jump(self):
        for changes in ({'cueTrackId': None}, {'contactInferred': True}, {'contactSeparation': .15}):
            result = short_pot(); result['pots'][0].update(changes)
            with self.subTest(changes=changes), patch('pipeline.jump.cv2.VideoCapture') as capture:
                jump.scan('unused', result, INVERSE, SIZE)
                capture.assert_not_called()
                self.assertNotIn('jumpEvidence', result['pots'][0])

    def test_no_pot_or_excluded_scatter_cannot_be_promoted(self):
        with patch('pipeline.jump.cv2.VideoCapture') as capture:
            for result in (dict(accepted=False, pots=[], tracks=[]),
                           tracker.classify([track(i, [(0, .5, 1), (.5, .5, 1), (1, .1 + i * .08, .2)]) for i in range(9)], .5, 3, True)):
                jump.scan('unused', result, INVERSE, SIZE)
                self.assertFalse(result['accepted'])
            capture.assert_not_called()

    def test_review_keeps_existing_object_long_path_fallback_and_cue_evidence(self):
        cue = track(0, [(0, .5, 1.15), (.5, .5, 1.15), (.9, .5, 1), (1.2, .6, 1.05), (3, .6, 1.05)], True)
        obj = track(1, [(0, .5, 1), (.9, .5, 1), (2, .02, .02)])
        result = tracker.classify([cue, obj], .5, 3, for_review=True)
        self.assertTrue(result['accepted'])
        self.assertIn('long-pot', result['pots'][0]['tags'])
        self.assertEqual(result['pots'][0]['cueTrackId'], cue.id)

    def test_tracker_wires_scan_only_for_review_and_keeps_strict_mode_unchanged(self):
        class Extractor:
            Settings = staticmethod(lambda **kwargs: None)
        item = dict(folder='000001', clip_start_seconds=0, clip_end_seconds=2,
            motion_start_seconds=1, motion_end_seconds=1.8)
        with tempfile.TemporaryDirectory() as directory:
            source = self.video(directory)
            corners = jump.project(INVERSE, [[0, 0], [1, 0], [1, 2], [0, 2]]) / SIZE
            for review in (False, True):
                config = dict(source=source, tableCorners=corners, analysisWidth=960,
                    sampleFps=30, maxClipSeconds=25, forReview=review)
                with self.subTest(review=review), patch('pipeline.tracker.detect', return_value=([], 1)), \
                     patch('pipeline.tracker.classify', return_value=short_pot()) as classify, \
                     patch('pipeline.jump.scan') as scan:
                    tracker.analyze_shot(config, Extractor(), item)
                    self.assertEqual(classify.call_args.kwargs['for_review'], review)
                    self.assertEqual(scan.call_count, int(review))
                    if review: self.assertEqual(scan.call_args.args[0], source)

    def test_jump_proposal_retains_pocket_and_scratch_rejections(self):
        for scratch in (False, True):
            result = short_pot(scratch)
            pot = result['pots'][0]
            pot.update(tags=['jump'], reviewOnly=True, jumpEvidence={'airborneVerified': False})
            result['accepted'] = True
            if not scratch: pot['objectInitial'] = [.02, 1.01]
            self.assertEqual(review_highlights(result), [])

    def test_automatic_rejects_proxy_even_when_also_long_pot_or_bank(self):
        for signal in ({'reviewOnly': True}, {'jumpEvidence': {'airborneVerified': False}}, {'tags': ['long-pot', 'jump']}):
            result = short_pot(); result['accepted'] = True
            result['pots'][0].update(tags=['long-pot', 'bank'], **{k: v for k, v in signal.items() if k != 'tags'})
            if 'tags' in signal: result['pots'][0]['tags'] = signal['tags']
            with patch('pipeline.selection.reliable_track', return_value=True):
                self.assertEqual(automatic_highlights(result), [])

    def test_clip_lead_in_uses_actual_object_start_and_zero_cue_start(self):
        for cue_start, object_start, frames, expected in ((None, 1518.13, [], 1516.63), (0, 1, [], 0),
                (1519, 1519.5, [{'time': 1518}], 1516.5)):
            extractor = type('Extractor', (), {'probe': lambda _, source: dict(duration=1600, width=960, height=540)})()
            result = dict(motionStart=1520, motionEnd=1523)
            pot = dict(cueStart=cue_start, objectStart=object_start, time=1521, jumpEvidence={'frames': frames})
            if cue_start == 0: result.update(motionStart=2, motionEnd=4); pot['time'] = 3
            with self.subTest(cue=cue_start), patch('pipeline.tracker.load_extractor', return_value=extractor), patch('pipeline.run.subprocess.run'):
                _, _, start, _ = export_clip(Path('unused.mp4'), result, pot,
                    [[.3, .1], [.6, .1], [.8, .9], [.1, .9]], Path('.'), 'test')
                self.assertAlmostEqual(start, expected)


if __name__ == '__main__': unittest.main()
