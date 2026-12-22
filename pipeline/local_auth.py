"""Use ADC, or refresh the owner's existing Firebase CLI login in memory."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import json
import subprocess

from google.auth.credentials import Credentials
from google.auth.exceptions import DefaultCredentialsError, RefreshError
import google.auth


class FirebaseSession(Credentials):
    def refresh(self, request):
        try:
            result = subprocess.run(['node', str(Path(__file__).with_name('firebase-session.cjs'))],
                capture_output=True, text=True, check=True, timeout=90)
            data = json.loads(result.stdout)
            self.token = data['access_token']
            self.expiry = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(seconds=int(data.get('expires_in', 3600)) - 60)
        except (OSError, ValueError, subprocess.SubprocessError, KeyError):
            # Never echo subprocess output: it may contain session credentials.
            raise RefreshError('Google login unavailable. Run gcloud auth application-default login, '
                               'or install firebase-tools and run firebase login --reauth.') from None


def credentials():
    try:
        creds, _ = google.auth.default(scopes=['https://www.googleapis.com/auth/cloud-platform'])
        return creds
    except DefaultCredentialsError:
        from google.auth.transport.requests import Request
        creds = FirebaseSession()
        creds.refresh(Request())
        return creds
