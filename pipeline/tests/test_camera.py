import unittest
import cv2
import numpy as np
from pipeline.camera import stable_table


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


if __name__=='__main__':unittest.main()
