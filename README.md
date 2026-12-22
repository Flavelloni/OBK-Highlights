# OBK Highlights

Video reels from Oslo Biljardklubb: long pots, bank shots and kick shots,
with player photos, match links, optional music and player/type filters.

Website: **https://flavelloni.github.io/OBK-Highlights/**

## Structure

The website uses Kotlin, Compose HTML, Kobweb and Silk. Layout and controls use
Compose wrappers; native video supplies browser playback. Permanent conventions
are in [AGENTS.md](AGENTS.md).

```text
site/
  .kobweb/conf.yaml
  src/jsMain/kotlin/org/obk/highlights/
    AppEntry.kt
    pages/Index.kt
    components/layouts/
    components/sections/
    components/widgets/
    data/
    model/
  src/jsMain/resources/public/
pipeline/                   # reusable Python tools, independent of the UI
infra/                      # cloud resource configuration
.github/workflows/
```

This follows Kobweb's application-module structure. Public asset paths honor
the `OBK-Highlights` GitHub Pages base path. Video files are served directly from
Cloud Storage; only the application shell is exported/deployed to Pages.

## Run the website

Java 25 and the Kobweb CLI are used, matching the existing shotprediction site.

```powershell
cd site
kobweb run
```

Open **http://localhost:8082/OBK-Highlights/**. The default configuration loads
the real published feed. Scroll between videos, tap a video to pause/play,
use the arrows on desktop, or use keyboard Up/Down. The player filter selects
matches featuring that player; the detector does not guess the shooter.
Only the visible reel plays. Adjacent reels request metadata; the feed does
not download the entire video collection. Videos are silent. Music starts only
after tapping the music control, as required by browser autoplay policies.

## Fully scheduled update

**Current operational status:** the site and shared storage are deployed.
Tournament discovery and storage access were verified in GitHub Actions, but
YouTube rejected the first GitHub-hosted downloader with **"Sign in to confirm
you're not a bot."** Fresh-video processing therefore needs an authorized
download connection before this can be called a working unattended service.
The existing archive feed remains available when a worker fails.
The trial saved its failure/retry record and republished the five retained
archive clips; the workflow correctly reported a failed video worker.

Two supported configurations are ready:

- Add a repository Actions secret `YOUTUBE_COOKIES` containing an authorized
  Netscape-format YouTube session. It is written only to a temporary file and
  removed after the worker. Sessions can expire, and authentication does not
  guarantee that YouTube will accept a data-center runner.
- Set repository variable `VIDEO_RUNNER_LABELS` to a JSON label array for your
  self-hosted runner, e.g. `["self-hosted","Linux","obk-highlights"]`. Downloads
  then use that machine/network; discovery, publication and scheduling still
  run through GitHub. Windows is supported when Git Bash and FFmpeg are on PATH.
  The machine must be running when scheduled jobs execute. This option avoids
  depending on GitHub's data-center IP addresses. No runner was installed on
  your computer as part of setup.

[Update highlights](https://github.com/Flavelloni/OBK-Highlights/actions/workflows/highlights.yml) runs every day at
**00:00 Europe/Oslo**, including daylight saving changes. GitHub may delay the
start when runners are busy. The same workflow can be run manually with a
limit of 1-20 new recordings.

1. Read recent completed OBK tournaments from SportBlox's public structured page.
2. Collect recorded matches, names, photos and all completed broadcast parts.
3. Skip already completed video IDs and defer failed downloads until retry time.
4. Process up to 20 new recordings with at most three parallel workers.
5. Calibrate each camera, segment shots, track balls and select conservative highlights.
6. Upload silent H.264 clips, posters and player photos to the shared backend.
7. Publish one updated feed, then delete old/orphaned media.

Recent tournaments are revisited because recordings may be added late. Workers
record individual results; a final publisher merges them without concurrent
feed writes. Failure preserves the existing feed and appears in Actions.
Downloads and video analysis need no human interaction. Automated classification
is still heuristic: false positives and missed shots remain possible, especially
with occlusion or unusual cameras. Ambiguous or unstable cases are skipped.

At most **200 highlights / 2 GiB** of clips, posters and conservatively counted
photos are retained. The newest match dates take priority. Settings are in
`pipeline/config.json`. Full recordings stay temporary on workers, not in Git or
Cloud Storage. Private diagnostic reports remain available as Actions artifacts
for seven days. A monthly heartbeat commit keeps a quiet public repository's
scheduled workflow from becoming inactive.

The initial feed reuses five already reviewed POC clips from the 2023 OBK
Albert-Roman/Emil recording. New tournament clips replace archive content as
the configured limits fill. A person icon is used when a photo is unavailable.

## Backend and deployments

The Firebase/Google Cloud project is **ballbuddy-97095**, shared with 8ballbuddy.
This app has dedicated media and private-state buckets and an independent
service account. It does not alter the daily-challenge collections/functions.
See [infra/README.md](infra/README.md) for the resources and permissions.

GitHub uses Workload Identity Federation (OIDC), restricted to this repository
and its `main` branch. There is no service-account key or private credential in
the website or repository. All five required repository variables are configured.

Pushing frontend changes to `main` exports and deploys GitHub Pages. Daily
processing publishes the JSON/media directly to storage, so new highlights
appear on the next page load without rebuilding the website. Reloading the
site refreshes the feed. Processing code and website deployment are separate
workflows to keep video work from delaying frontend publication.

## Music

An original instrumental backing loop is supplied by `pipeline/music.py`.
Music can be replaced by uploading an audio file you are authorized to use
and changing `musicUrl` in both `pipeline/config.json` and the website's
`site/src/jsMain/resources/public/config.json`. Commercial recordings by the
named artists are not included; there was no licensed audio file available.

## Verify

```powershell
python -m pip install -r pipeline/requirements.txt
python -m unittest discover -s pipeline/tests -v
.\gradlew.bat :site:jsBrowserProductionWebpack
```

[pipeline/README.md](pipeline/README.md) explains local processing and detector
limitations. The original shot segmenter and tracker were reused from the
shotprediction tools/POC, with additional automatic-publication gates.
