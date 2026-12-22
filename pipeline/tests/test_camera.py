import unittest
import cv2
import numpy as np
import tempfile
from pathlib import Path
from unittest.mock import patch, MagicMock
from pipeline.camera import stable_table
from pipeline.tracker import load_extractor


class CameraTests(unittest.TestCase):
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
