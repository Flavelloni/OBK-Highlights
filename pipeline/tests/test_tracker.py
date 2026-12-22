"""Synthetic event-order tests; these do NOT measure accuracy on real video."""
import unittest
import numpy as np
from pipeline.tracker import Track,POCKETS,angle,classify,cushion_events,pot_evidence
from pipeline.camera import crop_bounds


def track(identity,knots,white=False):
    times=np.arange(knots[0][0],knots[-1][0]+.001,1/30)
    colour=np.zeros(13);colour[12 if white else 0]=1
    points=np.column_stack([np.interp(times,[k[0] for k in knots],[k[1] for k in knots]),
                            np.interp(times,[k[0] for k in knots],[k[2] for k in knots])])
    return Track(identity,[[float(t),float(p[0]),float(p[1])] for t,p in zip(times,points)],colour,[float(white)]*len(times))


class EventTests(unittest.TestCase):
    def direct(self):
        cue=track(0,[(0,.2,1.85),(.5,.2,1.85),(1,.7,1.05),(1.6,.85,.5),(3,.85,.5)],True)
        obj=track(1,[(0,.7,1.05),(1,.7,1.05),(1.8,.99,.02)])
        return cue,obj

    def test_successful_long_pot(self):
        r=classify(self.direct(),.5,3)
        self.assertTrue(r['accepted']);self.assertIn('long-pot',r['pots'][0]['tags'])

    def test_object_ball_cushion_is_bank(self):
        cue=track(0,[(0,.8,1.3),(.5,.8,1.3),(1.1,.5,.8),(2,.8,1.5),(3,.8,1.5)],True)
        obj=track(1,[(0,.5,.8),(1.1,.5,.8),(1.6,.02,.5),(2.5,.99,.01)])
        r=classify([cue,obj],.5,3)
        self.assertIn('bank',r['pots'][0]['tags']);self.assertNotIn('kick',r['pots'][0]['tags'])

    def test_cue_ball_cushion_before_object_contact_is_kick(self):
        cue=track(0,[(0,.8,1.5),(.5,.8,1.5),(1,.02,1.25),(1.6,.6,.7),(2.2,.7,1),(3,.7,1)],True)
        obj=track(1,[(0,.6,.7),(1.6,.6,.7),(2.3,.99,.01)])
        r=classify([cue,obj],.5,3)
        self.assertIn('kick',r['pots'][0]['tags']);self.assertNotIn('bank',r['pots'][0]['tags'])

    def test_cue_ball_rail_after_object_contact_is_not_kick(self):
        cue=track(0,[(0,.2,1.5),(.5,.2,1.5),(1,.5,1),(1.5,.98,1.3),(2.2,.5,1.5),(3,.5,1.5)],True)
        obj=track(1,[(0,.5,1),(1,.5,1),(2,.99,.01)])
        r=classify([cue,obj],.5,3)
        self.assertTrue(r['pots']);self.assertNotIn('kick',r['pots'][0]['tags'])

    def test_disappearing_ball_in_middle_is_not_pot(self):
        tr=track(0,[(0,.2,1),(.5,.2,1),(1,.5,.5)])
        self.assertIsNone(pot_evidence(tr,3,[tr]))

    def test_stationary_ball_by_pocket_is_not_pot(self):
        tr=track(0,[(0,.02,.02),(2,.02,.02)])
        self.assertIsNone(pot_evidence(tr,3,[tr]))

    def test_reidentified_track_is_not_pot(self):
        _,obj=self.direct()
        continuation=track(2,[(1.9,.99,.02),(2.8,.99,.02)])
        self.assertIsNone(pot_evidence(obj,3,[obj,continuation]))

    def test_preexisting_pocket_texture_is_not_reidentification(self):
        _,obj=self.direct()
        texture=track(3,[(0,.99,.02),(3,.99,.02)])
        self.assertIsNotNone(pot_evidence(obj,3,[obj,texture]))

    def test_short_cue_dropout_with_duplicated_frames_is_recorded(self):
        cue,obj=self.direct()
        cue.samples=[s for s in cue.samples if s[0]<=.9001]
        cue.samples[-1][1:]=cue.samples[-2][1:]
        result=classify([cue,obj],.5,3)
        self.assertTrue(result['accepted'])
        self.assertEqual(result['pots'][0]['cueTrackId'],0)
        self.assertTrue(result['pots'][0]['contactInferred'])

    def test_cue_ball_scratch_is_not_highlight(self):
        cue=track(0,[(0,.2,1.7),(.5,.2,1.7),(1,.99,.01)],True)
        self.assertFalse(classify([cue],.5,3)['accepted'])

    def test_break_scatter_is_not_a_bank_highlight(self):
        balls=[track(i,[(0,.5,1.5),(.5,.5,1.5),(1,.05+i*.1,.2+i*.15)]) for i in range(9)]
        result=classify(balls,.5,3)
        self.assertFalse(result['accepted']);self.assertIn('scatter',result['reason'])

    def test_corner_pocket_entry_does_not_count_as_rail_bounce(self):
        tr=track(0,[(0,.5,.5),(.5,.02,.02),(1,.3,.3)])
        self.assertEqual(cushion_events(tr.samples),[])

    def test_cut_angle(self):
        self.assertAlmostEqual(angle(np.array([1,0]),np.array([1,1])),45)

    def test_crop_keeps_all_corners_and_encoder_even_dimensions(self):
        corners=[[.38,.15],[.64,.16],[.77,.78],[.21,.77]]
        x0,y0,x1,y1=crop_bounds(corners,1920,1080)
        self.assertEqual((x1-x0)%2,0);self.assertEqual((y1-y0)%2,0)
        for x,y in corners:
            self.assertTrue(x0<x*1920<x1 and y0<y*1080<y1)


if __name__=='__main__': unittest.main()
