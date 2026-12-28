import io
from contextlib import redirect_stderr
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from pipeline import local


def recording(video, *people, duration=100):
    return dict(videoId=video, tournament='Test tournament', tournamentId='123',
                duration=duration, players=[dict(id=identity, name=name) for identity, name in people])


class PlayerFilterTests(unittest.TestCase):
    def setUp(self):
        self.alice=('42','Alice Smith')
        self.bob=('43','Bob Brown')
        self.carol=('44','Carol Clark')
        self.rows=[recording('other',self.bob,self.carol),
                   recording('alice-second',self.bob,self.alice),
                   recording('alice-first',self.alice,self.carol)]

    def test_full_name_matches_either_participant_and_keeps_order(self):
        result=local.filter_player_matches(self.rows,[' alice   SMITH '])
        self.assertEqual([m['videoId'] for m in result],['alice-second','alice-first'])

    def test_multiple_names_and_ids_use_or_without_duplicate_matches(self):
        result=local.filter_player_matches(self.rows,['42','Carol Clark'])
        self.assertEqual([m['videoId'] for m in result],[m['videoId'] for m in self.rows])

    def test_unicode_names_and_source_encoding_are_normalized(self):
        name='Erik Gårdelöf'
        row=recording('unicode',('123',name.encode('utf-8').decode('latin-1')))
        self.assertEqual(local.filter_player_matches([row],['  ERIK GÅRDELÖF ']),[row])

    def test_no_filter_preserves_all_matches(self):
        for queries in (None,[]):
            self.assertEqual(local.filter_player_matches(self.rows,queries),self.rows)

    def test_unknown_partial_or_blank_filter_never_falls_back_to_all_players(self):
        for queries in (['Unknown Player'],['Alice'],['Alice Smith','Unknown Player'],['   ']):
            with self.subTest(queries=queries),self.assertRaises(ValueError):
                local.filter_player_matches(self.rows,queries)


class PlayerUpdateTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)/'batches'
        patcher=patch('pipeline.local.BATCHES',self.root);patcher.start();self.addCleanup(patcher.stop)
        self.cloud=Mock()
        self.cloud.read.return_value={'videos':{'done':{'status':'complete'}}}
        self.cfg=dict(maxVideoSeconds=1000,pipelineVersion='test')
        self.alice=('42','Alice Smith')
        self.bob=('43','Bob Brown')

    def test_filter_precedes_limit_and_still_skips_completed_and_overlong_videos(self):
        rows=[recording('unrelated',self.bob),recording('done',self.alice),
              recording('too-long',self.alice,duration=2000),
              recording('wanted',self.bob,self.alice),recording('later',self.alice)]
        with patch('pipeline.local.discovery.discover',return_value=rows), \
                patch('pipeline.local.analyze_match',return_value=[]) as analyze:
            directory=local.stage_batch(self.cloud,self.cfg,1,player_filters=['Alice Smith'])
        _,batch=local.load_batch(directory)
        self.assertEqual([m['videoId'] for m in batch['matches']],['wanted'])
        self.assertEqual(batch['playerFilters'],['Alice Smith'])
        self.assertEqual(batch['selectionMode'],'review')
        self.assertEqual([c.args[1]['videoId'] for c in analyze.call_args_list],['wanted'])
        self.cloud.upload.assert_not_called();self.cloud.publish.assert_not_called();self.cloud.write.assert_not_called()

    def test_already_processed_matching_player_does_not_get_reprocessed(self):
        with patch('pipeline.local.analyze_match') as analyze:
            result=local.stage_batch(self.cloud,self.cfg,3,
                matches=[recording('done',self.alice)],player_filters=['42'])
        self.assertIsNone(result);analyze.assert_not_called();self.assertFalse(self.root.exists())

    def test_unknown_player_stops_before_analysis_or_staging(self):
        with patch('pipeline.local.analyze_match') as analyze,self.assertRaisesRegex(ValueError,'No match participant'):
            local.stage_batch(self.cloud,self.cfg,3,
                matches=[recording('other',self.bob)],player_filters=['Alice Smith'])
        analyze.assert_not_called();self.cloud.read.assert_not_called();self.assertFalse(self.root.exists())

    def test_resume_retains_saved_filter_and_completed_work_without_rediscovery(self):
        rows=[recording('first',self.alice),recording('second',self.alice)]
        with patch('pipeline.local.analyze_match',side_effect=[[],ValueError('interrupted')]), \
                self.assertRaisesRegex(RuntimeError,'BATCH STOPPED'):
            local.stage_batch(self.cloud,self.cfg,3,matches=rows,player_filters=['Alice Smith'])
        directory=next(self.root.iterdir());_,batch=local.load_batch(directory)
        first_completed=batch['results']['first']['completedAt']
        with patch('pipeline.local.analyze_match',return_value=[]) as analyze, \
                patch('pipeline.local.discovery.discover') as discover:
            local.process_batch(self.cloud,directory,batch)
        self.assertEqual([c.args[1]['videoId'] for c in analyze.call_args_list],['second'])
        self.assertEqual(batch['results']['first']['completedAt'],first_completed)
        self.assertEqual(batch['playerFilters'],['Alice Smith']);discover.assert_not_called()
        self.cloud.upload.assert_not_called();self.cloud.publish.assert_not_called()

    def test_cli_passes_repeatable_players_to_new_batch_only(self):
        for flags,expected in (([],[]),(['--player',' Alice  Smith ','--player','43'],['Alice Smith','43'])):
            with self.subTest(flags=flags),patch('sys.argv',['test','update','--max-videos','3',*flags]), \
                    patch('pipeline.youtube_session.cookie_file',return_value=None), \
                    patch('pipeline.local.cleanup_completed_batches'), \
                    patch('pipeline.local.local_store',return_value=self.cloud), \
                    patch('pipeline.local.config',return_value=self.cfg), \
                    patch('pipeline.local.stage_batch',return_value=None) as stage:
                local.main()
                self.assertEqual(stage.call_args.kwargs['player_filters'],expected)
                self.assertEqual(stage.call_args.args[2],3)

    def test_cli_cannot_silently_refilter_resume_or_other_actions(self):
        for action in ('resume','review','publish','reprocess','check','check-cookies','cleanup'):
            with self.subTest(action=action),patch('sys.argv',['test',action,'--player','Alice Smith']), \
                    patch('pipeline.youtube_session.cookie_file') as cookies, \
                    patch('pipeline.local.local_store') as cloud,redirect_stderr(io.StringIO()) as error:
                with self.assertRaises(SystemExit) as stopped:local.main()
                self.assertEqual(stopped.exception.code,2)
                self.assertIn('only supported with update',error.getvalue())
                cookies.assert_not_called();cloud.assert_not_called()
        self.assertFalse(self.root.exists())

    def test_cli_rejects_blank_player_before_cloud_access(self):
        with patch('sys.argv',['test','update','--player','  ']), \
                patch('pipeline.local.local_store') as cloud,redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as stopped:local.main()
        self.assertEqual(stopped.exception.code,2);cloud.assert_not_called()


class PowerShellPlayerTests(unittest.TestCase):
    def test_wrapper_forwards_multiple_players_with_spaces_as_whole_arguments(self):
        shell=shutil.which('powershell') or shutil.which('pwsh')
        root=Path(__file__).resolve().parents[2]
        if not shell or not (root/'.venv/Scripts/python.exe').is_file():
            self.skipTest('Windows PowerShell and the existing local Python environment are required')
        script=str(root/'update-highlights.ps1').replace("'","''")
        command=f"& '{script}' -Action check -Player 'Alice Smith','1006292'"
        result=subprocess.run([shell,'-NoProfile','-NonInteractive','-Command',command],
            cwd=root,capture_output=True,text=True,errors='replace',timeout=30)
        output=result.stdout+result.stderr
        self.assertNotEqual(result.returncode,0)
        self.assertIn('--player is only supported with update',output)
        self.assertNotIn('unrecognized arguments',output)


if __name__=='__main__':unittest.main()
