import json
from contextlib import redirect_stderr
import io
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
import urllib.error
import urllib.request

from pipeline import local
from pipeline.review import create_server
from pipeline.selection import automatic_highlights, review_highlights


class PocketGateTests(unittest.TestCase):
    def result(self, point):
        tracks = [dict(id=i, samples=[[j/30, .5+j*.005, 1] for j in range(20)], colour=[0]*13, white=w) for i, w in [(0, 1), (1, 0)]]
        pot = dict(trackId=1, cueTrackId=0, tags=['long-pot'], contactSeparation=.02,
            objectInitial=point, objectStart=1, cueStart=.5, contactTime=1, time=2, score=100,
            cueDistance=1.8, objectDistance=1.5, pocket=[1, 2])
        return dict(accepted=True, clearFraction=1, tracks=tracks, pots=[pot], end=3)

    def select(self, point, tags=None, threshold=.30):
        result = self.result(point)
        if tags: result['pots'][0]['tags'] = tags
        with patch('pipeline.selection.reliable_track', return_value=True), patch('pipeline.selection.tracker.pot_evidence', return_value=None):
            return automatic_highlights(result, min_object_pocket_distance=threshold)

    def test_near_any_pocket_excluded_despite_long_cue_path(self):
        for point in [[.02,.02],[.98,.02],[.02,1],[.98,1],[.02,1.98],[.98,1.98]]:
            with self.subTest(point=point): self.assertEqual(self.select(point), [])

    def test_banks_are_exempt_from_near_pocket_rule(self):
        for point in [[.02,.02],[.98,.02],[.02,1],[.98,1],[.02,1.98],[.98,1.98]]:
            for tags in [['bank'],['long-pot','bank'],['bank','kick']]:
                with self.subTest(point=point,tags=tags):self.assertEqual(len(self.select(point,tags)),1)

    def test_kicks_without_banks_still_obey_near_pocket_rule(self):
        for tags in [['kick'],['long-pot','kick']]:self.assertEqual(self.select([.05,1.02],tags),[])

    def test_review_mode_also_allows_near_pocket_banks(self):
        result=self.result([.05,1.02]);result['pots'][0]['tags']=['bank']
        result['pots'][0].update(cueTrackId=None,measurementScope='object-only',contactInferred=True)
        self.assertEqual(len(review_highlights(result)),1)
        result['pots'][0]['tags']=['kick']
        self.assertEqual(review_highlights(result),[])
        result['pots'][0]['tags']=['bank'];result['accepted']=False
        self.assertEqual(review_highlights(result),[])

    def test_center_object_ball_allowed_and_threshold_configurable(self):
        self.assertEqual(len(self.select([.5, .5])), 1)
        self.assertEqual(self.select([.2, .1]), [])
        self.assertEqual(len(self.select([.2,.1], threshold=.2)), 1)

    def test_missing_or_nonfinite_initial_position_rejected(self):
        for point in [None, [float('nan'),.5], [1,2,3],[-1,.5],[.5,3]]:
            for tags in [['long-pot'],['bank']]:self.assertEqual(self.select(point,tags), [])

    def test_partial_visibility_reaches_review_but_not_automatic_publication(self):
        result=self.result([.5,.5]);result['clearFraction']=.873
        with patch('pipeline.selection.reliable_track',return_value=True),patch('pipeline.selection.tracker.pot_evidence',return_value=None):
            self.assertEqual(automatic_highlights(result),[])
            candidates=review_highlights(result)
        self.assertEqual(len(candidates),1);self.assertTrue(candidates[0]['reviewWarnings'])

    def test_object_only_long_pot_can_be_reviewed_without_claiming_a_kick(self):
        result=self.result([.5,.5]);result['clearFraction']=.694
        result['pots'][0].update(cueTrackId=None,contactInferred=True,contactSeparation=None,measurementScope='object-only')
        result['pots'][0]['tags']=['long-pot']
        self.assertEqual(len(review_highlights(result)),1)
        self.assertEqual(automatic_highlights(result),[])

    def test_review_keeps_pocket_and_break_exclusions(self):
        self.assertEqual(review_highlights(self.result([.05,.05])),[])
        result=self.result([.5,.5]);result['accepted']=False
        self.assertEqual(review_highlights(result),[])


class Store:
    def __init__(self): self.uploads=[]; self.publications=[]; self.writes=[]
    def url(self, name): return 'https://storage.googleapis.com/test-obk-highlights/' + name
    def read(self, *args, **kwargs): return dict(videos={'alreadydone0':{'status':'complete'}})
    def upload(self, name, path, kind): self.uploads.append(name); return self.url(name)
    def publish(self, rows, ledger, cfg): self.publications.append((rows,ledger)); return len(rows)


def match(video):
    return dict(videoId=video, tournament='Test tournament', tournamentId='123', players=[dict(id='a', name='Alice')])


def fixture_analyze(store, match, directory, cfg, **kwargs):
    (directory / 'source.mp4').write_bytes(b'disposable recording')
    rows=[]
    for i in range(2):
        identity = match['videoId'] + '-' + str(i)
        video = directory / f'{identity}.mp4'; video.write_bytes(b'0123456789')
        poster = directory / f'{identity}.jpg'; poster.write_bytes(b'poster')
        objects = [f'clips/{identity}.mp4', f'posters/{identity}.jpg']
        rows.append(dict(id=identity, players=match['players'], tournament=match['tournament'], tags=['long-pot'],
            videoUrl=store.upload(objects[0],video,'video/mp4'), posterUrl=store.upload(objects[1],poster,'image/jpeg'),
            objects=objects, startSeconds=12.0))
    return rows


class LocalTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.store=Store()
        self.cfg=dict(maxVideoSeconds=10000, pipelineVersion='2', maxHighlights=200)
        patcher=patch('pipeline.local.BATCHES',self.root/'batches'); patcher.start(); self.addCleanup(patcher.stop)
        self.matches=[match('alreadydone0'),match('fresh000000')]
        with patch('pipeline.local.discovery.discover',return_value=self.matches),patch('pipeline.local.analyze_match',side_effect=fixture_analyze):
            self.directory=local.stage_batch(self.store,self.cfg,1)
        _,self.batch=local.load_batch(self.directory)

    def test_staging_is_local_and_source_removed_but_clips_preserved(self):
        self.assertEqual(self.store.uploads,[]); self.assertEqual(self.store.publications,[])
        self.assertEqual(len(self.batch['results']),1)
        self.assertFalse((self.directory/'fresh000000/source.mp4').exists())
        self.assertTrue(local.media_path(self.directory,'clips/fresh000000-0.mp4').exists())

    def test_reprocess_does_not_overwrite_explicitly_confirmed_clip_bytes(self):
        rows=local.candidate_rows(self.batch)
        protected=dict(rows[0],verification='user-confirmed-bank')
        self.store.read=lambda name,**kw: ({'highlights':[protected]} if name=='feed.json' else {'videos':{}})
        local.save_review(self.directory,self.batch,[r['id'] for r in rows])
        local.publish_batch(self.store,self.directory,self.batch)
        self.assertFalse(any(n in self.store.uploads for n in rows[0]['objects']))
        self.assertEqual([r['id'] for r in self.store.publications[0][0]],[rows[1]['id']])

    def test_publish_requires_review_and_uploads_only_approved_media(self):
        with self.assertRaises(FileNotFoundError): local.publish_batch(self.store,self.directory,self.batch)
        self.assertEqual(self.store.uploads,[])
        local.save_review(self.directory,self.batch,['fresh000000-1'])
        local.publish_batch(self.store,self.directory,self.batch)
        self.assertEqual(self.store.uploads,['clips/fresh000000-1.mp4','posters/fresh000000-1.jpg'])
        rows,ledger=self.store.publications[0]
        self.assertEqual(rows[0]['selection'],'human-reviewed')
        self.assertEqual(ledger['videos']['fresh000000']['publishedHighlights'],1)
        local.publish_batch(self.store,self.directory,self.batch)
        self.assertEqual(len(self.store.publications),1)

    def test_reject_all_marks_recording_complete_without_uploads(self):
        local.save_review(self.directory,self.batch,[])
        local.publish_batch(self.store,self.directory,self.batch)
        self.assertEqual(self.store.uploads,[])
        rows,ledger=self.store.publications[0]
        self.assertEqual(rows,[]); self.assertEqual(ledger['videos']['fresh000000']['status'],'complete')

    def test_skip_review_does_not_claim_human_review(self):
        self.batch['selectionMode']='automatic'
        local.publish_batch(self.store,self.directory,self.batch,skip_review=True)
        self.assertTrue(all(h['selection']=='automatic' for h in self.store.publications[0][0]))

    def test_changed_batch_invalidates_saved_review(self):
        local.save_review(self.directory,self.batch,['fresh000000-0'])
        self.batch['results']['fresh000000']['highlights'].pop()
        with self.assertRaisesRegex(ValueError,'changed'): local.approved_rows(self.directory,self.batch)

    def test_failed_upload_does_not_publish_or_mark_batch_published(self):
        self.batch['selectionMode']='automatic'
        with patch.object(self.store,'upload',side_effect=OSError('offline')):
            with self.assertRaises(OSError): local.publish_batch(self.store,self.directory,self.batch,skip_review=True)
        self.assertEqual(self.store.publications,[]); self.assertNotIn('publishedAt',self.batch)
        self.assertTrue(local.media_path(self.directory,'clips/fresh000000-0.mp4').exists())

    def test_successful_publication_cleans_bulk_but_keeps_receipts_and_json_reports(self):
        work=self.directory/'fresh000000'
        for name in ('motion.csv','tracks.json.gz','table-preview.jpg'): (work/name).write_bytes(b'bulk')
        (work/'analysis.json').write_text('{"results":[]}',encoding='utf-8')
        local.save_review(self.directory,self.batch,[])
        local.publish_batch(self.store,self.directory,self.batch)
        self.assertFalse(local.media_path(self.directory,'clips/fresh000000-0.mp4').exists())
        self.assertFalse((work/'fresh000000-0.mp4').exists())
        for name in ('motion.csv','tracks.json.gz','table-preview.jpg'): self.assertFalse((work/name).exists())
        self.assertTrue((work/'analysis.json').exists())
        self.assertTrue((self.directory/'review.json').exists())
        directory,receipt=local.load_batch(self.directory)
        self.assertTrue(receipt['cleanedAt']);self.assertGreater(receipt['cleanupBytes'],0)
        self.assertEqual(receipt['matches'][0]['videoId'],'fresh000000')
        self.assertEqual(local.cleanup_published_batch(directory),0)

    def test_pending_review_and_failed_batches_are_not_cleaned(self):
        clip=local.media_path(self.directory,'clips/fresh000000-0.mp4')
        self.assertEqual(local.cleanup_published_batch(self.directory),0)
        self.assertTrue(clip.exists())
        self.batch['publishedAt']='2026-12-22T00:00:00Z'
        self.batch['results']['fresh000000']['status']='failed'
        local.write_json(self.directory/'batch.json',self.batch)
        self.assertEqual(local.cleanup_published_batch(self.directory),0)
        self.assertTrue(clip.exists())

    def test_finished_calibration_images_cleaned_but_json_and_unknown_files_kept(self):
        debug=self.directory/'fresh000000'/'calibration-debug';debug.mkdir()
        for name in ('frame-00.jpg','mask-00.png','consensus.png','fitted.jpg','samples.json','notes.jpg'):
            (debug/name).write_bytes(b'fixture')
        self.assertEqual(local.cleanup_published_batch(self.directory),0)
        self.assertTrue((debug/'frame-00.jpg').is_file())
        local.save_review(self.directory,self.batch,[])
        local.publish_batch(self.store,self.directory,self.batch)
        for name in ('frame-00.jpg','mask-00.png','consensus.png','fitted.jpg'):
            self.assertFalse((debug/name).exists())
        self.assertTrue((debug/'samples.json').is_file())
        self.assertTrue((debug/'notes.jpg').is_file())

    def test_cloud_publication_failure_keeps_all_local_media(self):
        local.save_review(self.directory,self.batch,['fresh000000-0'])
        with patch.object(self.store,'publish',side_effect=OSError('state save failed')):
            with self.assertRaises(OSError):local.publish_batch(self.store,self.directory,self.batch)
        self.assertNotIn('publishedAt',local.load_batch(self.directory)[1])
        self.assertTrue(local.media_path(self.directory,'clips/fresh000000-0.mp4').exists())

    def test_cleanup_refuses_paths_outside_batch_root(self):
        with self.assertRaises(ValueError):local.cleanup_published_batch(self.root)

    def test_cleanup_does_not_follow_directory_links_or_remove_unknown_files(self):
        outside=self.root/'outside';outside.mkdir()
        protected=outside/'important.mp4';protected.write_bytes(b'keep')
        link=self.directory/'media'/'clips'/'linked'
        try:link.symlink_to(outside,target_is_directory=True)
        except OSError:self.skipTest('Directory symlinks unavailable on this platform')
        note=self.directory/'my-notes.txt';note.write_text('keep',encoding='utf-8')
        local.save_review(self.directory,self.batch,[])
        local.publish_batch(self.store,self.directory,self.batch)
        self.assertEqual(protected.read_bytes(),b'keep');self.assertTrue(note.exists())

    def test_cleanup_prunes_junction_directories(self):
        junction=self.directory/'media'/'clips'/'junction';junction.mkdir()
        protected=junction/'protected.mp4';protected.write_bytes(b'keep')
        local.save_review(self.directory,self.batch,[])
        with patch.object(Path,'is_junction',lambda path:path==junction,create=True):
            local.publish_batch(self.store,self.directory,self.batch)
        self.assertEqual(protected.read_bytes(),b'keep')

    def test_global_cleanup_leaves_an_unpublished_batch_untouched(self):
        self.assertEqual(local.cleanup_completed_batches(),0)
        self.assertTrue(local.media_path(self.directory,'clips/fresh000000-0.mp4').exists())

    def test_missing_media_validated_before_any_upload(self):
        self.batch['selectionMode']='automatic'
        local.media_path(self.directory,'posters/fresh000000-1.jpg').unlink()
        with self.assertRaisesRegex(ValueError,'Missing'): local.publish_batch(self.store,self.directory,self.batch,skip_review=True)
        self.assertEqual(self.store.uploads,[])

    def test_review_candidates_cannot_be_published_by_bypassing_review(self):
        with self.assertRaisesRegex(ValueError,'review-only'):
            local.publish_batch(self.store,self.directory,self.batch,skip_review=True)
        self.assertEqual(self.store.uploads,[]);self.assertEqual(self.store.publications,[])

    def test_explicit_reprocess_revisits_completed_video_without_resetting_cloud_state(self):
        with patch('pipeline.local.analyze_match',side_effect=fixture_analyze) as analyze:
            directory=local.stage_batch(self.store,self.cfg,1,matches=[match('alreadydone0')],reprocess=True)
        _,batch=local.load_batch(directory)
        self.assertEqual(len(batch['results']['alreadydone0']['highlights']),2)
        self.assertTrue(batch['reprocess']);self.assertTrue(analyze.call_args.kwargs['for_review'])
        self.assertEqual(self.store.publications,[])
        local.save_review(directory,batch,[])
        local.publish_batch(self.store,directory,batch)
        self.assertEqual(self.store.publications[0][1]['videos']['alreadydone0']['pipelineVersion'],'2')

    def test_analysis_failure_is_not_recorded_as_complete(self):
        before=set(local.BATCHES.iterdir())
        with patch('pipeline.local.analyze_match',side_effect=ValueError('No shots detected')):
            with self.assertRaisesRegex(RuntimeError,'BATCH STOPPED'):
                local.stage_batch(self.store,self.cfg,1,matches=[match('failed00000')])
        directory=next(iter(set(local.BATCHES.iterdir())-before))
        _,batch=local.load_batch(directory)
        self.assertEqual(batch['results']['failed00000']['status'],'failed')
        self.assertEqual(self.store.publications,[])

    def stopped_batch(self):
        before=set(local.BATCHES.iterdir())
        def analyze(store,m,directory,cfg,**kwargs):
            if m['videoId']=='fail0000000':raise ValueError('Sign in to confirm you are not a bot')
            return fixture_analyze(store,m,directory,cfg,**kwargs)
        with patch('pipeline.local.analyze_match',side_effect=analyze) as analyze_mock:
            with self.assertRaisesRegex(RuntimeError,'BATCH STOPPED') as error:
                local.stage_batch(self.store,self.cfg,3,matches=[match(v) for v in ['good0000000','fail0000000','later000000']])
        directory=next(iter(set(local.BATCHES.iterdir())-before))
        return directory,local.load_batch(directory)[1],analyze_mock,error

    def test_first_failure_stops_all_later_videos_and_preserves_completed_work(self):
        directory,batch,analyze,error=self.stopped_batch()
        self.assertEqual(analyze.call_count,2)
        self.assertEqual(batch['stoppedVideoId'],'fail0000000')
        self.assertEqual(batch['progress'],dict(total=3,completed=1,failed=1,notAttempted=1,candidates=2))
        self.assertNotIn('later000000',batch['results'])
        self.assertTrue(local.media_path(directory,'clips/good0000000-0.mp4').exists())
        self.assertIn('Nothing uploaded',str(error.exception))
        self.assertEqual(self.store.uploads,[]);self.assertEqual(self.store.publications,[])

    def test_resume_retries_failed_and_unattempted_but_not_completed_videos(self):
        directory,batch,_,_=self.stopped_batch()
        completed_at=batch['results']['good0000000']['completedAt']
        with patch('pipeline.local.analyze_match',side_effect=fixture_analyze) as analyze:
            local.process_batch(self.store,directory,batch)
        self.assertEqual([c.args[1]['videoId'] for c in analyze.call_args_list],['fail0000000','later000000'])
        self.assertEqual(batch['results']['good0000000']['completedAt'],completed_at)
        self.assertEqual(batch['progress']['completed'],3)
        self.assertNotIn('stoppedAt',batch)
        self.assertEqual(self.store.uploads,[])

    def test_incomplete_batches_cannot_publish_or_report_success(self):
        directory,batch,_,_=self.stopped_batch()
        with self.assertRaisesRegex(ValueError,'incomplete batch'):
            local.publish_batch(self.store,directory,batch)
        self.assertEqual(self.store.uploads,[]);self.assertEqual(self.store.publications,[])
        self.assertNotIn('publishedAt',batch)

    def test_cli_reports_failure_to_stderr_and_returns_nonzero(self):
        output=io.StringIO()
        with patch('pipeline.local.main',side_effect=RuntimeError('BATCH STOPPED: 0/20 completed')),redirect_stderr(output):
            self.assertEqual(local.cli(),1)
        self.assertIn('ERROR:',output.getvalue());self.assertIn('0/20',output.getvalue())

    def test_legacy_partial_publication_does_not_report_all_videos_completed(self):
        directory,batch,_,_=self.stopped_batch()
        batch['publishedAt']='2026-12-22T00:00:00Z'
        with self.assertRaisesRegex(ValueError,'partially processed'):
            local.publish_batch(self.store,directory,batch)
        self.assertEqual(self.store.publications,[])

    def test_staged_paths_cannot_escape_batch(self):
        for name in ['../secret','clips/../../secret','clips/..\\secret','daily-challenge/test']:
            with self.assertRaises(ValueError): local.media_path(self.directory,name)
        with self.assertRaises(ValueError): local.load_batch(self.root)

    def test_unknown_or_duplicate_review_ids_rejected(self):
        for ids in [['other'],['fresh000000-0']*2]:
            with self.assertRaises(ValueError): local.save_review(self.directory,self.batch,ids)

    def test_local_review_has_range_playback_and_protected_save(self):
        server,saved=create_server(self.directory,self.batch)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        url=f'http://127.0.0.1:{server.server_port}'
        try:
            with urllib.request.urlopen(url+'/data') as response: data=json.load(response)
            self.assertEqual(data['approved'],[])
            self.assertEqual(data['progress'],dict(total=1,completed=1,failed=0,notAttempted=0,candidates=2))
            request=urllib.request.Request(url+'/clip/0',headers={'Range':'bytes=2-5'})
            with urllib.request.urlopen(request) as response:
                self.assertEqual(response.status,206); self.assertEqual(response.read(),b'2345')
            for token,origin in [('wrong',url),(data['token'],'http://evil.invalid')]:
                request=urllib.request.Request(url+'/save',data=json.dumps(dict(token=token,approved=[])).encode(),headers={'Content-Type':'application/json','Origin':origin})
                with self.assertRaises(urllib.error.HTTPError) as error: urllib.request.urlopen(request)
                self.assertEqual(error.exception.code,403)
            self.assertFalse(saved.is_set())
            request=urllib.request.Request(url+'/save',data=json.dumps(dict(token=data['token'],approved=['fresh000000-0'])).encode(),headers={'Content-Type':'application/json','Origin':url})
            with urllib.request.urlopen(request) as response:
                result=json.load(response);self.assertTrue(result['saved']);self.assertFalse(result['published'])
            self.assertTrue(saved.wait(1)); self.assertEqual(len(local.approved_rows(self.directory,self.batch)),1)
            self.assertEqual(self.store.uploads,[])
        finally: server.shutdown();server.server_close();thread.join()

    def test_review_confirms_publication_only_after_publisher_finishes(self):
        def publish(): local.publish_batch(self.store,self.directory,self.batch)
        server,saved=create_server(self.directory,self.batch,publisher=publish)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        url=f'http://127.0.0.1:{server.server_port}'
        try:
            with urllib.request.urlopen(url+'/data') as response:data=json.load(response)
            self.assertTrue(data['willPublish'])
            request=urllib.request.Request(url+'/save',data=json.dumps(dict(token=data['token'],approved=['fresh000000-0'])).encode(),headers={'Content-Type':'application/json','Origin':url})
            with urllib.request.urlopen(request) as response:result=json.load(response)
            self.assertEqual(result,dict(saved=True,published=True,approvedCount=1))
            self.assertTrue(saved.wait(1));self.assertTrue(self.batch['publishedAt'])
            self.assertEqual(len(self.store.publications),1)
            with self.assertRaises(urllib.error.HTTPError) as duplicate:
                urllib.request.urlopen(request)
            self.assertEqual(duplicate.exception.code,409)
            self.assertEqual(len(self.store.publications),1)
        finally:server.shutdown();server.server_close();thread.join()

    def test_resume_review_publishes_once_inside_browser_feedback_callback(self):
        local.save_review(self.directory,self.batch,['fresh000000-0'])
        def review(directory,batch,publisher=None):
            self.assertIsNotNone(publisher)
            publisher()
        with patch('sys.argv',['test','resume','--batch',str(self.directory)]), \
                patch('pipeline.local.local_store',return_value=self.store), \
                patch('pipeline.review.review_batch',side_effect=review):
            local.main()
        self.assertEqual(len(self.store.publications),1)

    def test_browser_publication_error_propagates_to_failed_cli_exit(self):
        def fail(*args, **kwargs):raise RuntimeError('Google login unavailable')
        with patch('sys.argv',['test','resume','--batch',str(self.directory)]), \
                patch('pipeline.local.local_store',return_value=self.store), \
                patch('pipeline.review.review_batch',side_effect=fail),redirect_stderr(io.StringIO()) as output:
            self.assertEqual(local.cli(),1)
        self.assertIn('Google login unavailable',output.getvalue())
        self.assertEqual(self.store.publications,[])

    def test_review_publication_failure_is_visible_and_selection_is_preserved(self):
        def fail():raise RuntimeError('Google login unavailable. NEVER_ECHO_SECRET')
        server,saved=create_server(self.directory,self.batch,publisher=fail)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        url=f'http://127.0.0.1:{server.server_port}'
        try:
            with urllib.request.urlopen(url+'/data') as response:data=json.load(response)
            request=urllib.request.Request(url+'/save',data=json.dumps(dict(token=data['token'],approved=['fresh000000-0'])).encode(),headers={'Content-Type':'application/json','Origin':url})
            with self.assertRaises(urllib.error.HTTPError) as failure:urllib.request.urlopen(request)
            self.assertEqual(failure.exception.code,502)
            result=json.loads(failure.exception.read())
            self.assertTrue(result['saved']);self.assertFalse(result['published'])
            self.assertIn('FAILED',result['error']);self.assertIn('firebase login --reauth',result['error'])
            self.assertNotIn('NEVER_ECHO_SECRET',result['error'])
            self.assertTrue(saved.wait(1));self.assertIsInstance(server.publication_error,RuntimeError)
            self.assertEqual(len(local.approved_rows(self.directory,self.batch)),1)
            self.assertEqual(self.store.uploads,[]);self.assertNotIn('publishedAt',self.batch)
        finally:server.shutdown();server.server_close();thread.join()


if __name__=='__main__': unittest.main()
