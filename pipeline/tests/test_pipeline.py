import json
from datetime import datetime, timezone
import unittest
from unittest.mock import patch, MagicMock
from pathlib import Path
import tempfile
from pipeline.discovery import flight_objects, parse_tournaments, parse_matches
from pipeline.storage import retain, CloudStore
from pipeline.run import discover_stage, publish_stage, process_stage
from pipeline.selection import reliable_track


def flight(obj, split=False):
    line = '8:' + json.dumps(obj, ensure_ascii=False) + '\n'
    parts = [line[:20], line[20:]] if split else [line]
    return ''.join('<script>self.__next_f.push(' + json.dumps([1, p]) + ')</script>' for p in parts)


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.cfg = dict(clubSlug='oslobiljardklubb', clubName='Oslo Biljardklubb', lookbackDays=30, recentTournaments=3)
        self.t = dict(id='123', name='Championship', organizer='Oslo Biljardklubb', startsAt='2026-12-19T11:00:00Z', status='COMPLETED', club={'slug': 'oslobiljardklubb'})
        self.match = dict(id='987', playerA='Erik G?rdel?f', playerB='Emil Andr? Gangfl?t', playerAId='42', playerBId='43', status='FINISHED',
            stream=dict(parts=[dict(videoId='KTM_VFqcCT8', status='COMPLETED')]))

    def test_chunked_unicode_flight_is_parsed_without_executing_javascript(self):
        self.assertEqual(list(flight_objects(flight(self.match, True)))[0], self.match)

    def test_latest_completed_obk_tournament_excludes_other_clubs_and_future(self):
        other = dict(self.t, id='456', organizer='Toten', club={'slug': 'toten'})
        future = dict(self.t, id='789', startsAt='2027-01-01T11:00:00Z')
        result = parse_tournaments(flight({'tournaments': [other, future, self.t]}), self.cfg, datetime(2026,12,22,tzinfo=timezone.utc))
        self.assertEqual([t['id'] for t in result], ['123'])

    def test_active_tournament_is_prioritized_within_recent_tournament_limit(self):
        active=dict(self.t,id='124',name='Oslo Christmas Classic',status='ACTIVE',startsAt='2026-12-27T09:00:00Z')
        previous=dict(self.t,id='122',startsAt='2026-12-16T17:00:00Z')
        oldest=dict(self.t,id='121',startsAt='2026-12-14T17:00:00Z')
        result=parse_tournaments(flight({'tournaments':[oldest,previous,self.t,active]}),self.cfg,
            datetime(2026,12,27,14,tzinfo=timezone.utc))
        self.assertEqual([t['id'] for t in result],['124','123','122'])

    def test_excluded_tournament_does_not_consume_recent_tournament_limit(self):
        cfg=dict(self.cfg,excludedTournamentNames=['CC Norwegian Doubles'])
        doubles=dict(self.t,id='125',name='CC Norwegian Doubles',status='ACTIVE',startsAt='2026-12-27T17:00:00Z')
        classic=dict(self.t,id='124',name='Oslo Christmas Classic 2026',status='ACTIVE',startsAt='2026-12-27T09:00:00Z')
        older=dict(self.t,id='122',startsAt='2026-12-16T17:00:00Z')
        result=parse_tournaments(flight({'tournaments':[doubles,classic,self.t,older]}),cfg,
            datetime(2026,12,28,tzinfo=timezone.utc))
        self.assertEqual([t['id'] for t in result],['124','123','122'])

    def test_name_exclusions_normalize_case_and_whitespace_but_not_substrings(self):
        cfg=dict(self.cfg,excludedTournamentNames=['  CC Norwegian   Doubles  '])
        exact=dict(self.t,id='124',name='cc\tNORWEGIAN doubles ')
        distinct=dict(self.t,id='125',name='CC Norwegian Doubles - Other event')
        result=parse_tournaments(flight({'tournaments':[exact,distinct,self.t]}),cfg,
            datetime(2026,12,28,tzinfo=timezone.utc))
        self.assertEqual({t['id'] for t in result},{'123','125'})

    def test_name_exclusions_apply_to_active_and_completed_tournaments(self):
        cfg=dict(self.cfg,excludedTournamentNames=['CC Norwegian Doubles'])
        for status in ('ACTIVE','COMPLETED'):
            with self.subTest(status=status):
                doubles=dict(self.t,name='CC Norwegian Doubles',status=status)
                self.assertEqual(parse_tournaments(flight({'tournaments':[doubles]}),cfg,
                    datetime(2026,12,28,tzinfo=timezone.utc)),[])

    def test_omitted_or_empty_name_exclusions_preserve_existing_configurations(self):
        doubles=dict(self.t,name='CC Norwegian Doubles')
        for cfg in (self.cfg,dict(self.cfg,excludedTournamentNames=[])):
            with self.subTest(config=cfg):
                result=parse_tournaments(flight({'tournaments':[doubles]}),cfg,
                    datetime(2026,12,28,tzinfo=timezone.utc))
                self.assertEqual([t['id'] for t in result],['123'])

    def test_only_active_and_completed_tournament_statuses_are_eligible(self):
        for status in ('SCHEDULED','UPCOMING','CANCELLED','DRAFT','UNKNOWN','REGISTERING',None):
            with self.subTest(status=status):
                tournament=dict(self.t,status=status)
                self.assertEqual(parse_tournaments(flight({'tournaments':[tournament]}),self.cfg,
                    datetime(2026,12,27,tzinfo=timezone.utc)),[])

    def test_active_tournaments_still_respect_club_visibility_date_and_id_gates(self):
        active=dict(self.t,status='ACTIVE')
        excluded=[dict(active,organizer='Another club',club={'slug':'another'}),
            dict(active,visibility='PRIVATE'),dict(active,startsAt='2027-01-01T00:00:00Z'),
            dict(active,startsAt='2026-10-01T00:00:00Z'),dict(active,id='invalid')]
        for tournament in excluded:
            with self.subTest(tournament=tournament):
                self.assertEqual(parse_tournaments(flight({'tournaments':[tournament]}),self.cfg,
                    datetime(2026,12,27,tzinfo=timezone.utc)),[])

    def test_active_tournament_exposes_only_finished_matches_and_ended_parts(self):
        active=dict(self.t,id='124',status='ACTIVE',startsAt='2026-12-27T09:00:00Z')
        tournaments=parse_tournaments(flight({'tournaments':[active]}),self.cfg,
            datetime(2026,12,27,14,tzinfo=timezone.utc))
        finished=dict(self.match,stream={'parts':[
            {'videoId':'KTM_VFqcCT8','status':'COMPLETED'},
            {'videoId':'IOS_N2vXEhU','status':'ENDED'},
            {'videoId':'vUoPkyDvS9c','status':'LIVE'}]})
        playing=dict(self.match,id='2',status='PLAYING')
        waiting=dict(self.match,id='3',status='WAITING')
        matches=parse_matches(flight({'matches':[playing,finished,waiting]}),tournaments[0])
        self.assertEqual([m['videoId'] for m in matches],['KTM_VFqcCT8','IOS_N2vXEhU'])
        self.assertTrue(all(m['tournamentId']=='124' for m in matches))

    def test_active_tournament_still_rejects_live_flags_and_unavailable_parts(self):
        active=dict(self.t,status='ACTIVE')
        streams=[{'isBroadcastActive':True,'parts':self.match['stream']['parts']},
            {'isConfirmedLive':True,'parts':self.match['stream']['parts']}]
        streams += [{'parts':[{'videoId':'KTM_VFqcCT8','status':status}]}
            for status in ('LIVE','ACTIVE','STARTING','PLAYING')]
        streams += [{'parts':[{'videoId':'KTM_VFqcCT8','status':'COMPLETED','availability':availability}]}
            for availability in ('private','deleted','unavailable')]
        for stream in streams:
            with self.subTest(stream=stream):
                self.assertEqual(parse_matches(flight({'matches':[dict(self.match,stream=stream)]}),active),[])

    def test_restarted_broadcast_parts_are_all_discovered(self):
        self.match['stream']['parts'].append(dict(videoId='IOS_N2vXEhU',status='COMPLETED'))
        result = parse_matches(flight({'matches': [self.match]}), self.t)
        self.assertEqual(len(result),2); self.assertEqual(result[0]['players'][0]['name'],'Erik G?rdel?f')

    def test_missing_video_or_live_or_withdrawn_is_skipped(self):
        missing = dict(self.match, id='2', stream={})
        live = dict(self.match, id='3', stream={'isBroadcastActive':True,'parts':self.match['stream']['parts']})
        withdrawn = dict(self.match, id='4', outcome='WITHDRAWN')
        self.assertEqual(parse_matches(flight({'matches':[missing,live,withdrawn]}), self.t), [])

    def test_shared_video_does_not_assign_wrong_players(self):
        with self.assertRaisesRegex(ValueError,'multiple matches'):
            parse_matches(flight({'matches':[self.match,dict(self.match,id='2')]}),self.t)

    def test_broken_page_is_an_error_not_empty_success(self):
        with self.assertRaises(ValueError): parse_tournaments('<h1>Unavailable</h1>',self.cfg)
        with self.assertRaises(ValueError): parse_matches('<h1>Unavailable</h1>',self.t)


class RetentionTests(unittest.TestCase):
    def test_publication_ignores_music_even_from_older_batch_configuration(self):
        store=CloudStore.__new__(CloudStore)
        store.read=lambda *a,**kw: {'highlights':[],'musicUrl':'https://media.test/old.m4a'}
        store.write=MagicMock();store.client=MagicMock();store.media=MagicMock()
        store.client.list_blobs.return_value=[]
        cfg=dict(maxHighlights=200,maxMediaBytes=2147483648,maxAgeDays=0,musicUrl='https://media.test/old.m4a')
        self.assertEqual(store.publish([],{'videos':{}},cfg),0)
        feed=store.write.call_args_list[0].args[1]
        self.assertNotIn('musicUrl',feed)
        self.assertEqual(feed['highlights'],[])

    def test_music_uploads_are_no_longer_supported(self):
        store=CloudStore.__new__(CloudStore)
        with self.assertRaisesRegex(ValueError,'prefix'):
            store.upload('music/old.m4a',Path('unused.m4a'),'audio/mp4')

    def row(self, id, date, size=40): return dict(id=id,playedAt=date,mediaBytes=size,startSeconds=0)
    def test_newest_retained_by_count_and_bytes_and_oldest_removed(self):
        rows=[self.row('old','2026-12-01'),self.row('middle','2026-12-10'),self.row('new','2026-12-19')]
        kept,removed=retain(rows,2,100,0)
        self.assertEqual([r['id'] for r in kept],['new','middle']);self.assertEqual(removed[0]['id'],'old')
        kept,_=retain(rows,10,60,0);self.assertEqual([r['id'] for r in kept],['new'])
    def test_rerun_same_clip_id_is_idempotent(self):
        row=self.row('a','2026-12-19'); kept,removed=retain([row,row],200,1000,0)
        self.assertEqual(len(kept),1);self.assertEqual(removed,[])
    def test_optional_age_limit(self):
        now=datetime(2026,12,22,tzinfo=timezone.utc)
        kept,_=retain([self.row('a','2026-01-01T00:00:00+00:00')],20,1000,60,now)
        self.assertEqual(kept,[])
    def test_refuses_deletion_outside_owned_prefix(self):
        store=CloudStore.__new__(CloudStore)
        with self.assertRaises(ValueError):store.delete('daily-challenge/answers.json')
    def test_identity_teleport_is_rejected(self):
        samples=[[i/30,.1+i*.01,.5] for i in range(20)]
        samples[10][1]=.9
        self.assertFalse(reliable_track({'samples':samples},0,1))


class StageTests(unittest.TestCase):
    def test_cloud_report_failure_still_removes_temporary_recording(self):
        with tempfile.TemporaryDirectory() as root:
            directory=Path(root)/'.work'/'KTM_VFqcCT8';directory.mkdir(parents=True)
            (directory/'source.mp4').write_bytes(b'temporary recording')
            class Store:
                def read(self,*a,**k):return {'matches':[{'videoId':'KTM_VFqcCT8'}]}
                def write(self,*a,**k):raise OSError('Cloud storage unavailable')
            with patch('pipeline.run.ROOT',Path(root)),patch('pipeline.run.analyze_match',return_value=[]):
                with self.assertRaises(OSError):process_stage(Store(),{'pipelineVersion':'1'},'KTM_VFqcCT8')
            self.assertFalse((directory/'source.mp4').exists())
            self.assertTrue((directory/'status.json').exists())

    @patch('pipeline.run.discovery.discover')
    def test_completed_video_not_requeued_and_failure_waits_for_retry(self,discover):
        discover.return_value=[{'videoId':'complete000'},{'videoId':'wait0000000'},{'videoId':'new00000000'}]
        class Store:
            def read(self,*a,**k):return {'videos':{'complete000':{'status':'complete'},'wait0000000':{'status':'failed','retryAfter':'9999'}}}
            def write(self,n,v,**k):self.value=v
        store=Store()
        discover_stage(store,dict(maxVideoSeconds=10000,maxVideosPerRun=20))
        self.assertEqual([m['videoId'] for m in store.value['matches']],['new00000000'])

    def test_cancelled_worker_is_recorded_for_retry(self):
        class Store:
            def read(self,name,**kwargs):
                if name.endswith('manifest.json'):return {'matches':[{'videoId':'a'}]}
                if name.endswith('state.json'):return {'videos':{}}
                return None
            def publish(self,rows,ledger,cfg):self.ledger=ledger;return 0
        store=Store()
        with self.assertRaises(RuntimeError):publish_stage(store,{})
        self.assertEqual(store.ledger['videos']['a']['status'],'failed')


if __name__=='__main__':unittest.main()
