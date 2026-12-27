import unittest
import cv2
import numpy as np
import tempfile
from pathlib import Path
import json
from unittest.mock import patch, MagicMock
from pipeline.camera import stable_table, calibrate, cloth_mask, refine_cushion_seams
from pipeline.tracker import load_extractor


class CameraTests(unittest.TestCase):
    def dark_furniture_frames(self):
        fixture=json.loads((Path(__file__).parent/'fixtures'/'camera-dark-furniture.json').read_text())
        frames=[]
        for row in fixture['samples']:
            hsv=np.full((540,960,3),[0,0,20],np.uint8)
            for key,value in [('dim',75),('bright',210)]:
                cv2.fillPoly(hsv,[np.array(row[key],np.int32)],(105,180,value))
            frames.append(cv2.cvtColor(hsv,cv2.COLOR_HSV2BGR))
        return frames,np.asarray(fixture['expectedCorners'])/[960,540]

    def test_brightness_retry_repairs_real_far_rail_without_weakening_validation(self):
        frames,expected=self.dark_furniture_frames()
        for saturation in (65,90):
            with self.assertRaisesRegex(ValueError,'inconsistent cushion'):
                stable_table([cloth_mask(frame,saturation) for frame in frames])
        cap=MagicMock();cap.read.side_effect=[(True,frame) for frame in frames]
        with tempfile.TemporaryDirectory() as tmp,patch('pipeline.camera.cv2.VideoCapture',return_value=cap):
            corners=calibrate(Path('source.mp4'),2442,Path(tmp))
            report=json.loads((Path(tmp)/'calibration.json').read_text())
            np.testing.assert_allclose(corners,expected,atol=.015)
            self.assertEqual(report['valueThreshold'],90)
            self.assertEqual([a['accepted'] for a in report['maskAttempts']],[False,False,True])
            self.assertGreaterEqual(sum(score>.4 for score in report['edgeAgreement']),9)
            self.assertTrue((Path(tmp)/'calibration-debug'/'fitted.jpg').is_file())

    def test_brightness_retry_still_rejects_a_camera_switch(self):
        frames,_=self.dark_furniture_frames()
        frames[:7]=[np.roll(frame,110,axis=1) for frame in frames[:7]]
        cap=MagicMock();cap.read.side_effect=[(True,frame) for frame in frames]
        with tempfile.TemporaryDirectory() as tmp,patch('pipeline.camera.cv2.VideoCapture',return_value=cap):
            with self.assertRaisesRegex(ValueError,'Calibration diagnostics'):
                calibrate(Path('source.mp4'),2442,Path(tmp))
            report=json.loads((Path(tmp)/'calibration-debug'/'failure.json').read_text())
            self.assertEqual(len(report['maskAttempts']),3)
            self.assertTrue(all(not a['accepted'] for a in report['maskAttempts']))

    def test_dim_valid_cloth_keeps_original_brightness_threshold(self):
        frame,_=self.colour_frame(104)
        hsv=cv2.cvtColor(frame,cv2.COLOR_BGR2HSV);hsv[:,:,2]=np.minimum(hsv[:,:,2],75)
        frame=cv2.cvtColor(hsv,cv2.COLOR_HSV2BGR)
        cap=MagicMock();cap.read.return_value=(True,frame)
        with tempfile.TemporaryDirectory() as tmp,patch('pipeline.camera.cv2.VideoCapture',return_value=cap):
            calibrate(Path('source.mp4'),600,Path(tmp))
            report=json.loads((Path(tmp)/'calibration.json').read_text())
            self.assertEqual(report['valueThreshold'],55)
            self.assertEqual(len(report['maskAttempts']),1)

    def test_persistent_inner_seam_refines_blue_cushion_not_outer_colour_edge(self):
        frame=np.full((200,200,3),30,np.uint8)
        cv2.rectangle(frame,(40,40),(160,160),(220,220,220),-1)
        cv2.line(frame,(40,50),(160,50),(60,60,60),1)
        q=np.array([[.2,.2],[.8,.2],[.8,.8],[.2,.8]])
        refined,insets=refine_cushion_seams(q,[frame]*14)
        self.assertEqual(insets,[10,0,0,0])
        self.assertAlmostEqual(refined[0,1],.25)

    def test_transient_dark_occlusion_does_not_move_cushion(self):
        plain=np.full((200,200,3),220,np.uint8)
        covered=plain.copy();cv2.line(covered,(40,50),(160,50),(60,60,60),1)
        q=np.array([[.2,.2],[.8,.2],[.8,.8],[.2,.8]])
        refined,insets=refine_cushion_seams(q,[covered]*3+[plain]*11)
        np.testing.assert_allclose(refined,q)
        self.assertEqual(insets,[0,0,0,0])

    def test_saturated_cloth_retry_excludes_muted_blue_surroundings(self):
        hsv=np.full((450,500,3),[0,0,30],np.uint8)
        quad=np.array([[180,70],[310,70],[370,360],[110,360]],np.int32)
        surroundings=np.zeros((450,500),np.uint8)
        cv2.fillConvexPoly(surroundings,np.array([[180,70],[310,70],[420,200],[370,360],[110,360]],np.int32),255)
        hsv[surroundings>0]=[100,75,90]
        mask=np.zeros((450,500),np.uint8);cv2.fillConvexPoly(mask,quad,255)
        hsv[mask>0]=[100,180,220]
        frame=cv2.cvtColor(hsv,cv2.COLOR_HSV2BGR)
        cap=MagicMock();cap.read.return_value=(True,frame)
        with tempfile.TemporaryDirectory() as tmp,patch('pipeline.camera.cv2.VideoCapture',return_value=cap):
            corners=calibrate(Path('source.mp4'),600,Path(tmp))
            self.assertEqual(json.loads((Path(tmp)/'calibration.json').read_text())['saturationThreshold'],90)
            np.testing.assert_allclose(corners,quad/[500,450],atol=.02)

    def masks(self):
        quad=np.array([[180,70],[310,70],[370,360],[110,360]],np.int32)
        masks=[]
        for i in range(12):
            mask=np.zeros((450,500),np.uint8);cv2.fillConvexPoly(mask,quad,255)
            # Different blue sleeves can touch the cloth; occasional bodies hide an edge.
            if i<4:cv2.rectangle(mask,(260+i*8,35),(285+i*8,100),255,-1)
            if i in (4,5):cv2.rectangle(mask,(100,150),(160,280),0,-1)
            masks.append(mask)
        return quad/[500,450],masks
    def test_temporal_consensus_ignores_moving_clothing_and_occlusion(self):
        expected,masks=self.masks();quad,scores=stable_table(masks)
        self.assertLess(np.max(np.abs(quad-expected)),.015)
        self.assertGreater(sum(s>.5 for s in scores),8)
    def test_camera_switch_is_rejected(self):
        _,masks=self.masks()
        for i in range(6):masks[i]=np.roll(masks[i],110,axis=1)
        with self.assertRaises(ValueError):stable_table(masks)

    def test_shallow_fifth_vertex_on_short_rail_uses_validated_line_fit(self):
        # Reduced contour geometry from the failed recording: the far rail has
        # an 11-pixel bump. RDP skips four vertices, going from five to three.
        points=np.array([[701,427],[680,443],[300,440],[282,419],[386,183],[497,172],[599,183]],np.int32)
        mask=np.zeros((540,960),np.uint8);cv2.fillConvexPoly(mask,points,255)
        hull=cv2.convexHull(points)
        self.assertFalse(any(len(cv2.approxPolyDP(hull,cv2.arcLength(hull,True)*e,True))==4
                             for e in [.012,.018,.025,.035,.045]))
        corners,scores=stable_table([mask.copy() for _ in range(14)])
        expected=np.array([[386,179],[597,179],[710,446],[272,442]])/[960,540]
        self.assertLess(np.max(np.abs(corners-expected)),.025)
        self.assertGreaterEqual(sum(score>.4 for score in scores),9)

    def test_real_fifth_corner_is_not_silently_forced_into_rectangle(self):
        points=np.array([[200,60],[340,150],[300,330],[100,330],[60,150]],np.int32)
        mask=np.zeros((400,400),np.uint8);cv2.fillConvexPoly(mask,points,255)
        with self.assertRaisesRegex(ValueError,'quadrilateral'):
            stable_table([mask.copy() for _ in range(14)])

    def test_failure_saves_frames_masks_and_reason_before_source_cleanup(self):
        frame=np.zeros((540,960,3),np.uint8)
        cap=MagicMock();cap.read.return_value=(True,frame)
        with tempfile.TemporaryDirectory() as tmp,patch('pipeline.camera.cv2.VideoCapture',return_value=cap):
            with self.assertRaisesRegex(ValueError,'Calibration diagnostics'):
                calibrate(Path('source.mp4'),600,Path(tmp))
            debug=Path(tmp)/'calibration-debug'
            self.assertTrue((debug/'frame-00.jpg').is_file())
            self.assertTrue((debug/'mask-00.png').is_file())
            self.assertIn('Not enough',json.loads((debug/'failure.json').read_text())['error'])
            cap.release.assert_called_once()

    def colour_frame(self,hue):
        hsv=np.zeros((300,400,3),np.uint8);hsv[:]=[15,40,70]
        mask=np.zeros((300,400),np.uint8)
        cv2.fillConvexPoly(mask,np.array([[130,45],[260,45],[330,260],[60,260]],np.int32),255)
        hsv[mask>0]=[hue,180,200]
        return cv2.cvtColor(hsv,cv2.COLOR_HSV2BGR),mask

    def test_rejects_full_frame_green_decoder_corruption_but_allows_green_cloth(self):
        extractor=load_extractor(Path(__file__).resolve().parents[1]/'vendor')
        real,mask=self.colour_frame(60)
        self.assertAlmostEqual(extractor.cloth_colour(real,mask)[0],60,delta=1)
        corrupt=np.full_like(real,[0,220,0])
        self.assertIsNone(extractor.cloth_colour(corrupt,mask))

    def test_colour_calibration_uses_consistent_later_frames_not_green_startup(self):
        extractor=load_extractor(Path(__file__).resolve().parents[1]/'vendor')
        blue,mask=self.colour_frame(104);green=np.full_like(blue,[0,220,0])
        cap=MagicMock();cap.read.side_effect=[(True,green)]+[(True,blue)]*20
        corners=[[.325,.15],[.65,.15],[.825,.8667],[.15,.8667]]
        with tempfile.TemporaryDirectory() as tmp,patch.object(extractor,'open_video',return_value=cap):
            _,hue,_=extractor.find_table(Path('source.mp4'),dict(width=400,height=300,duration=600),
                extractor.Settings(analysis_width=400),corners,Path(tmp))
        self.assertAlmostEqual(hue,104,delta=1)

    def test_zero_detected_shots_raise_instead_of_completing_a_recording(self):
        from pipeline.run import analyze_match
        with tempfile.TemporaryDirectory() as tmp:
            extractor=MagicMock();extractor.probe.return_value=dict(width=400,height=300,duration=600)
            extractor.analyze.return_value={'shots':[]}
            with patch('pipeline.tracker.load_extractor',return_value=extractor):
                with self.assertRaisesRegex(ValueError,'NOT be marked completed'):
                    analyze_match(None,{},Path(tmp),{},local_source=Path(tmp)/'source.mp4',local_corners=[[0,0],[1,0],[1,1],[0,1]])


if __name__=='__main__':unittest.main()
