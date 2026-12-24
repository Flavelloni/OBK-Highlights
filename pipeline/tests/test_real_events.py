"""Replay visually labelled trajectories; not a measurement of detector recall."""
import base64
import json
from pathlib import Path
import unittest
import zlib
import numpy as np
from pipeline import tracker
from pipeline.selection import review_highlights, automatic_highlights


def fixture(name):
    r=json.loads((Path(__file__).parent/'fixtures'/f'{name}.json').read_text(encoding='utf-8'))
    r['tracks']=json.loads(zlib.decompress(base64.b64decode(r.pop('tracksZlibBase64'))))
    return r


def classify_fixture(name, review=True):
    r=fixture(name)
    tracks=[tracker.Track(t['id'],t['samples'],np.array(t['colour']),[t['white']]*len(t['samples'])) for t in r['tracks']]
    result=tracker.classify(tracks,r['motionStart'],r['end'],for_review=review)
    result.update(tracks=r['tracks'],end=r['end'],clearFraction=r['clearFraction'])
    return result


class RealEventTests(unittest.TestCase):
    def test_supplied_side_pocket_banks_reach_review(self):
        for name in ('bank-side-pocket', 'bank-other-camera'):
            with self.subTest(name=name):
                rows = review_highlights(classify_fixture(name))
                self.assertTrue(any('bank' in h['tags'] for h in rows))

    def test_user_corrected_false_banks_are_not_labelled_bank(self):
        for name in ('negative-bank-tap-in', 'negative-bank-identity', 'negative-bank-actually-kick'):
            with self.subTest(name=name):
                result = classify_fixture(name)
                self.assertFalse(any('bank' in h['tags'] for h in result['pots']))

    def test_neutral_hue_histogram_does_not_swap_cue_and_black_ball(self):
        colour = np.zeros(13); colour[12] = 1
        cue = tracker.Track(0, [[0,.2,1]], colour.copy(), [1.])
        black = tracker.Track(1, [[0,.24,1]], colour.copy(), [0.])
        detections = [dict(point=np.array([.2,1]),colour=colour.copy(),white=0.),
                      dict(point=np.array([.24,1]),colour=colour.copy(),white=1.)]
        tracker.match_tracks([cue,black],detections,.0333)
        self.assertAlmostEqual(cue.samples[-1][1],.24)
        self.assertAlmostEqual(black.samples[-1][1],.2)

    def test_obk_confirmed_bank_reaches_review_with_explicit_inference_warnings(self):
        result=classify_fixture('obk-confirmed-bank')
        rows=review_highlights(result)
        self.assertEqual(len(rows),1)
        self.assertIn('bank',rows[0]['tags']);self.assertNotIn('kick',rows[0]['tags'])
        self.assertTrue(rows[0]['potInferred'])
        self.assertTrue(any(e.get('inferred') for e in rows[0]['banks']))
        self.assertGreaterEqual(len(rows[0]['reviewWarnings']),2)
        self.assertEqual(automatic_highlights(result),[])
        self.assertEqual(automatic_highlights(classify_fixture('obk-confirmed-bank',review=False)),[])

    def test_real_post_contact_rebound_is_not_a_kick(self):
        result=classify_fixture('obk-post-contact-rebound')
        self.assertFalse(any('kick' in p['tags'] for p in result['pots']))

    def test_real_cue_ball_positioning_is_not_a_highlight(self):
        result=classify_fixture('obk-cue-ball-positioning')
        self.assertEqual(review_highlights(result),[])

    def test_duplicate_frame_timing_does_not_remove_fast_rebound_review_leads(self):
        for speed in (1,2,3,4):
            for phase in np.linspace(0,1/30,12,endpoint=False):
                times=np.arange(-.2+phase,.201,1/30)
                samples=np.column_stack([times,.015+np.abs(times)*speed,.5+times*.2])
                self.assertTrue(tracker.cushion_events(samples,allow_inferred=True))

    def test_motion_turn_in_middle_of_table_is_not_cushion_contact(self):
        times=np.arange(-.2,.201,1/30)
        samples=np.column_stack([times,.3+np.abs(times)*2,.5+times*.2])
        self.assertEqual(tracker.cushion_events(samples,allow_inferred=True),[])

    def test_review_pocket_projection_rejects_sideways_departure_and_long_gaps(self):
        for last in ([.86,1.88],[.86,1.86],[.5,1.5]):
            times=np.arange(0,.301,1/30)
            samples=np.column_stack([times,np.linspace(last[0]-.2,last[0],len(times)),np.full(len(times),last[1])])
            self.assertIsNone(tracker.projected_pocket_entry(samples,np.array([1,2]),2))
        times=np.array([0,.033,.067,.30])
        samples=np.column_stack([times,np.linspace(.7,.9,4),np.linspace(1.7,1.9,4)])
        self.assertIsNone(tracker.projected_pocket_entry(samples,np.array([1,2]),2))
