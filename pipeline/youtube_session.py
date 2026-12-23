"""Use an explicitly supplied cookie export; never read browser cookie stores."""
import http.cookiejar
import os
from pathlib import Path
import time
import warnings

ROOT = Path(__file__).resolve().parents[1]


def cookie_file():
    value = os.environ.get('YOUTUBE_COOKIES_FILE', '').strip()
    if not value: return None
    path = Path(value).expanduser().resolve()
    if path.is_relative_to(ROOT):
        raise ValueError('Keep the private YouTube cookie file outside this repository, then pass -CookiesFile again.')
    if not path.is_file():
        raise ValueError('YouTube cookie file not found. Pass -CookiesFile with the full path to your export.')
    try:
        jar = http.cookiejar.MozillaCookieJar(str(path))
        # The stdlib parser can include a malformed line (and its secret) in a warning.
        with warnings.catch_warnings():
            warnings.simplefilter('ignore', UserWarning)
            jar.load(ignore_discard=True, ignore_expires=True)
        youtube = [c for c in jar if c.domain.lstrip('.') == 'youtube.com'
                   or c.domain.lstrip('.').endswith('.youtube.com')]
    except (OSError, ValueError, http.cookiejar.LoadError):
        raise ValueError('Cannot read the YouTube cookie file. Export in Netscape cookies.txt format, not JSON.') from None
    if not youtube:
        raise ValueError('Cookie export contains no youtube.com cookies. Export cookies for YouTube, not all websites.')
    if not any(c.expires in (None, 0) or c.expires > time.time() for c in youtube):
        raise ValueError('All YouTube cookies in this export have expired. Supply a fresh authorized export.')
    return path


def authentication_hint(has_cookies):
    if has_cookies:
        return ('YouTube rejected the supplied session. It may have expired or YouTube may still restrict downloading. '
                'Stop retrying; check normal browser access and, if needed, supply a fresh authorized export. '
                'Do not disable browser security. See README.md: YouTube sign-in checks.')
    return ('YouTube requires a session for this recording. Supply an authorized Netscape cookie export with '
            '-CookiesFile (outside the repository). No browser session is read automatically. '
            'See README.md: YouTube sign-in checks.')
