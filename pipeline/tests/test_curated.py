import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from pipeline.curated import stage, publish
from pipeline.storage import same_shot, merge_highlights
from pipeline.discovery import clean_text


class CuratedTests(unittest.TestCase):
    def test_source_name_mojibake_is_repaired_without_damaging_correct_names(self):
        self.assertEqual(clean_text('P\u00c3\u00a5l'), 'P\u00e5l')
        self.assertEqual(clean_text('P\u00e5l'), 'P\u00e5l')
        self.assertEqual(clean_text('Kim Rui'), 'Kim Rui')

    def row(self, suffix='10000', **kw):
        return dict(id='ABCDEFGHIJK-'+suffix,videoId='ABCDEFGHIJK',startSeconds=7.,duration=6.,**kw)

    def test_shifted_timestamps_of_same_shot_merge(self):
        old=self.row();new=self.row('10100')
        self.assertTrue(same_shot(old,new))
        merged,removed=merge_highlights([old],[new])
        self.assertEqual(merged,[new]);self.assertEqual(removed,[old])

    def test_non_overlapping_or_different_video_shots_remain_separate(self):
        old=self.row();later=dict(self.row('11000'),startSeconds=20.)
        other=dict(self.row('10000'),id='LMNOPQRSTUV-10000',videoId='LMNOPQRSTUV')
        self.assertFalse(same_shot(old,later));self.assertFalse(same_shot(old,other))
        self.assertEqual(len(merge_highlights([old],[later,other])[0]),3)

    def test_confirmed_bank_is_not_downgraded_by_later_heuristic_detection(self):
        old=self.row(verification='user-confirmed-bank');new=self.row('10100')
        merged,removed=merge_highlights([old],[new])
        self.assertEqual(merged,[old]);self.assertEqual(removed,[new])

    def test_curated_publication_preserves_processing_ledger(self):
        ledger={'videos':{'OTHER_VIDEO':{'status':'complete'}}}
        class Store:
            def read(self,*a,**kw):return ledger
            def publish(self,rows,state,cfg):self.state=state;return 1
            def upload(self,*a):pass
        store=Store()
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'media/clips').mkdir(parents=True)
            (root/'media/clips/a.mp4').write_bytes(b'clip')
            rows=[dict(id='a',objects=['clips/a.mp4'])]
            self.assertEqual(publish(store,root,rows),1)
            self.assertIs(store.state,ledger)
            self.assertEqual(store.state,{'videos':{'OTHER_VIDEO':{'status':'complete'}}})
            self.assertTrue((root/'published.json').is_file())

    def test_curated_staging_requires_explicit_confirmation(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError,'confirmation'):
                stage({'examples':[{}]},Path(tmp),Path(tmp)/'output',None)

    def test_curated_staging_exports_source_timing_and_stays_local(self):
        class Store:
            def url(self,name):return 'https://media.test/'+name
            def upload(self,*a):raise AssertionError('Staging must not upload')
        metadata=dict(videoId='ABCDEFGHIJK',players=[],sourceUrl='https://www.youtube.com/watch?v=ABCDEFGHIJK',
                      tournament='OBK',tournamentId='123',playedAt='2026-12-16')
        spec=dict(approval='user-confirmed-bank',sourceFile='ABCDEFGHIJK-sample.mp4',
                  videoId='ABCDEFGHIJK',matchUrl='https://stream.sportblox.net/turneringer/123/match/456',
                  sourceOffsetSeconds=100,motionLocalSeconds=5,potLocalSeconds=7,userTimestamp='1:45')
        def export(source,result,pot,corners,directory,identity):
            video=directory/(identity+'.mp4');video.write_bytes(b'clip')
            poster=directory/(identity+'.jpg');poster.write_bytes(b'poster')
            return video,poster,3.5,8.4
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/spec['sourceFile']).write_bytes(b'source')
            with patch('pipeline.curated.match_metadata',return_value=[metadata]),patch('pipeline.curated.camera.calibrate',return_value=[]),patch('pipeline.curated.export_clip',side_effect=export):
                rows=stage({'examples':[spec]},root,root/'output',Store())
            self.assertEqual(rows[0]['startSeconds'],103.5)
            self.assertEqual(rows[0]['eventSeconds'],107)
            self.assertEqual(rows[0]['tags'],['bank'])
            self.assertEqual(rows[0]['verification'],'user-confirmed-bank')
            self.assertTrue((root/'output/curated.json').is_file())
