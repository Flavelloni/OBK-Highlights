from contextlib import redirect_stderr, redirect_stdout
import io
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch
import warnings

from pipeline import local, run, youtube_session


class SessionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / 'youtube-cookies.txt'
        env = patch.dict(os.environ, {'YOUTUBE_COOKIES_FILE': str(self.path)})
        env.start(); self.addCleanup(env.stop)

    def export(self, domain='.youtube.com', expires=None):
        if expires is None: expires = int(time.time()) + 3600
        self.path.write_text('# Netscape HTTP Cookie File\n'
            f'{domain}\tTRUE\t/\tTRUE\t{expires}\tTEST_ONLY\tsynthetic-session\n', encoding='utf-8')

    def test_no_session_is_opt_in(self):
        with patch.dict(os.environ, {'YOUTUBE_COOKIES_FILE': ''}):
            self.assertIsNone(youtube_session.cookie_file())

    def test_valid_export_and_session_cookie(self):
        for expires in (0, int(time.time()) + 3600):
            self.export(expires=expires)
            self.assertEqual(youtube_session.cookie_file(), self.path.resolve())

    def test_missing_file_fails_without_network(self):
        with self.assertRaisesRegex(ValueError, 'not found'): youtube_session.cookie_file()

    def test_file_inside_repository_rejected(self):
        self.export()
        with patch.object(youtube_session, 'ROOT', self.root):
            with self.assertRaisesRegex(ValueError, 'outside this repository'): youtube_session.cookie_file()

    def test_wrong_format_and_malformed_rows_do_not_leak_values(self):
        for data in ('{"cookies":"SECRET_NOT_LOGGED"}',
                     '# Netscape HTTP Cookie File\ninvalid\tSECRET_NOT_LOGGED\n'):
            self.path.write_text(data, encoding='utf-8')
            output = io.StringIO()
            with warnings.catch_warnings(record=True) as seen, redirect_stderr(output):
                with self.assertRaisesRegex(ValueError, 'Netscape') as error: youtube_session.cookie_file()
            self.assertNotIn('SECRET_NOT_LOGGED', str(error.exception) + output.getvalue())
            self.assertEqual(seen, [])

    def test_wrong_domain_and_expired_exports_rejected(self):
        for domain in ('.example.com', '.notyoutube.com', '.youtube.com.example.com'):
            self.export(domain=domain)
            with self.assertRaisesRegex(ValueError, 'no youtube.com'): youtube_session.cookie_file()
        self.export(expires=1)
        with self.assertRaisesRegex(ValueError, 'expired'): youtube_session.cookie_file()

    def test_local_check_uses_no_cloud_or_network_and_does_not_display_values(self):
        self.export()
        output = io.StringIO()
        with patch('sys.argv', ['test', 'check-cookies', '--cookies-file', str(self.path)]), \
                patch.object(local, 'local_store') as cloud, patch.object(local, 'exclusive_update') as lock, \
                redirect_stdout(output):
            local.main()
        cloud.assert_not_called(); lock.assert_not_called()
        self.assertIn('does not prove', output.getvalue())
        self.assertNotIn('synthetic-session', output.getvalue())

    def test_invalid_config_stops_before_discovery_or_cloud(self):
        with patch('sys.argv', ['test', 'update']), patch.object(local, 'local_store') as cloud:
            with self.assertRaisesRegex(ValueError, 'not found'): local.main()
        cloud.assert_not_called()

    def test_downloader_passes_only_supplied_file_and_explains_auth_failure(self):
        import yt_dlp
        self.export()
        for supplied in (True, False):
            with patch.dict(os.environ, {'YOUTUBE_COOKIES_FILE': str(self.path) if supplied else ''}), \
                    patch.object(yt_dlp, 'YoutubeDL') as client:
                client.return_value.__enter__.return_value.extract_info.side_effect = \
                    yt_dlp.utils.DownloadError('Sign in to confirm you are not a bot')
                with self.assertRaisesRegex(RuntimeError, 'rejected the supplied session' if supplied else 'requires a session'):
                    run.download({'sourceUrl': 'https://www.youtube.com/watch?v=TEST'}, self.root, {'maxDownloadHeight': 720})
                opts = client.call_args.args[0]
                self.assertNotIn('cookiesfrombrowser', opts)
                self.assertEqual(opts.get('cookiefile'), str(self.path.resolve()) if supplied else None)

    def test_non_auth_download_error_is_not_misreported(self):
        import yt_dlp
        self.export()
        with patch.object(yt_dlp, 'YoutubeDL') as client:
            client.return_value.__enter__.return_value.extract_info.side_effect = yt_dlp.utils.DownloadError('Network offline')
            with self.assertRaisesRegex(yt_dlp.utils.DownloadError, 'Network offline'):
                run.download({'sourceUrl': 'https://www.youtube.com/watch?v=TEST'}, self.root, {'maxDownloadHeight': 720})
