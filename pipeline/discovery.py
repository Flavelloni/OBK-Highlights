"""Read public SportBlox HTML/Next flight data without executing website scripts."""
from __future__ import annotations
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
import json
import re
import time
import urllib.request

ORIGIN = 'https://stream.sportblox.net'
VIDEO_ID = re.compile(r'^[A-Za-z0-9_-]{11}$')


def clean_text(text):
    """Repair only reversible UTF-8-as-Latin-1 mojibake in source labels."""
    if '\u00c3' in text or '\u00c2' in text:
        try: return text.encode('latin-1').decode('utf-8')
        except (UnicodeEncodeError, UnicodeDecodeError): pass
    return text


class Scripts(HTMLParser):
    def __init__(self):
        super().__init__(); self.inside = False; self.scripts = []
    def handle_starttag(self, tag, attrs):
        if tag == 'script': self.inside = True
    def handle_endtag(self, tag):
        if tag == 'script': self.inside = False
    def handle_data(self, data):
        if self.inside: self.scripts.append(data)


def flight_objects(html):
    parser = Scripts(); parser.feed(html)
    chunks = []
    for script in parser.scripts:
        marker = 'self.__next_f.push('
        if marker not in script: continue
        try:
            value, _ = json.JSONDecoder().raw_decode(script.split(marker, 1)[1])
            if len(value) > 1 and isinstance(value[1], str): chunks.append(value[1])
        except (ValueError, TypeError): continue
    for line in ''.join(chunks).splitlines():
        try: yield json.loads(line.split(':', 1)[1])
        except (ValueError, IndexError): continue


def dictionaries(value):
    if isinstance(value, dict):
        yield value
        for child in value.values(): yield from dictionaries(child)
    elif isinstance(value, list):
        for child in value: yield from dictionaries(child)


def fetch(url):
    if not url.startswith(ORIGIN + '/'):
        raise ValueError('Only public SportBlox pages can be fetched')
    last = None
    for attempt in range(3):
        try:
            request = urllib.request.Request(url, headers={'User-Agent': 'OBK-Highlights/1.0 (+https://github.com/Flavelloni/OBK-Highlights)'})
            with urllib.request.urlopen(request, timeout=45) as response:
                if response.url.split('/')[2] != 'stream.sportblox.net': raise ValueError('Unexpected redirect')
                return response.read(8_000_000).decode('utf-8')
        except (OSError, TimeoutError) as error:
            last = error; time.sleep(2 ** attempt)
    raise RuntimeError('SportBlox could not be reached') from last


def parse_tournaments(html, config, now=None):
    now = now or datetime.now(timezone.utc)
    excluded_names = {' '.join(clean_text(name).split()).casefold()
                      for name in config.get('excludedTournamentNames', [])}
    found = {}
    saw_list = False
    for root in flight_objects(html):
        for obj in dictionaries(root):
            if isinstance(obj.get('tournaments'), list): saw_list = True
            if not all(key in obj for key in ('id', 'name', 'startsAt', 'organizer', 'status')): continue
            club = obj.get('club') or {}
            if club.get('slug') != config['clubSlug'] and obj['organizer'].casefold() != config['clubName'].casefold(): continue
            if ' '.join(clean_text(obj['name']).split()).casefold() in excluded_names: continue
            # An ongoing tournament can already have completed match recordings.
            # Match/broadcast gates below still exclude live or unfinished play.
            if obj['status'] not in ('ACTIVE', 'COMPLETED') or obj.get('visibility', 'PUBLIC') != 'PUBLIC': continue
            started = datetime.fromisoformat(obj['startsAt'].replace('Z', '+00:00'))
            if started > now or started < now - timedelta(days=config['lookbackDays']): continue
            if not str(obj['id']).isdigit(): continue
            found[str(obj['id'])] = obj
    if not saw_list: raise ValueError('SportBlox tournament page format changed; refusing an empty discovery')
    return sorted(found.values(), key=lambda t: t['startsAt'], reverse=True)[:config['recentTournaments']]


def parse_matches(html, tournament):
    seen = {}; saw_matches = False
    for root in flight_objects(html):
        for obj in dictionaries(root):
            if isinstance(obj.get('matches'), list): saw_matches = True
            if not all(key in obj for key in ('id', 'playerA', 'playerB', 'stream')): continue
            if obj.get('status') != 'FINISHED' or obj.get('outcome', 'NORMAL') != 'NORMAL': continue
            stream = obj.get('stream') or {}
            if stream.get('isBroadcastActive') or stream.get('isConfirmedLive'): continue
            parts = list(stream.get('parts') or [])
            if not parts and stream.get('currentVideoId'): parts = [{'videoId': stream['currentVideoId'], 'status': 'COMPLETED'}]
            for part in parts:
                video = part.get('videoId', '')
                if not VIDEO_ID.fullmatch(video) or part.get('status') not in ('COMPLETED', 'ENDED'): continue
                if part.get('availability') in ('unavailable', 'private', 'deleted'): continue
                if video in seen and seen[video]['matchId'] != str(obj['id']):
                    raise ValueError('A recording is shared by multiple matches; match time boundaries are required')
                players = []
                for side in ('A', 'B'):
                    name = clean_text(obj['player' + side])
                    player_id = str(obj.get('player' + side + 'Id') or name)
                    image = obj.get('player' + side + 'Image')
                    if image and not image.startswith(('https://img.cuescore.com/', 'https://storage.googleapis.com/')): image = None
                    players.append(dict(id=player_id, name=name, imageUrl=image,
                                        profileUrl='https://cuescore.com/player/' + player_id if player_id.isdigit() else None))
                seen[video] = dict(videoId=video, matchId=str(obj['id']), tournamentId=str(tournament['id']),
                    tournament=clean_text(tournament['name']), playedAt=tournament['startsAt'], players=players,
                    table=str(obj.get('table') or ''), tableId=str(obj.get('tableId') or ''),
                    discipline=obj.get('discipline') or tournament.get('discipline'),
                    matchUrl=f"{ORIGIN}/turneringer/{tournament['id']}/match/{obj['id']}",
                    sourceUrl='https://www.youtube.com/watch?v=' + video,
                    duration=part.get('durationSeconds') or stream.get('currentVideoDurationSeconds'))
    if not saw_matches: raise ValueError('SportBlox match page format changed')
    return list(seen.values())


def discover(config):
    tournaments = parse_tournaments(fetch(config['tournamentUrl']), config)
    videos = {}
    for tournament in tournaments:
        for match in parse_matches(fetch(ORIGIN + '/turneringer/' + str(tournament['id'])), tournament):
            if match['videoId'] in videos and videos[match['videoId']]['matchId'] != match['matchId']:
                raise ValueError('Ambiguous recording belongs to more than one match')
            videos[match['videoId']] = match
        time.sleep(.5)
    return sorted(videos.values(), key=lambda m: (m['playedAt'], m['matchId']), reverse=True)
