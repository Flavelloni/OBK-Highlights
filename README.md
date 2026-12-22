# OBK Highlights

Video-first pool reels from Oslo Biljardklubb: long pots, banks and kicks,
with player photos, optional music, and player/tournament/shot-type filters.

Website: **https://flavelloni.github.io/OBK-Highlights/**

## Update the highlights from your computer

From this repository in PowerShell:

```powershell
.\update-highlights.ps1 -MaxVideos 1
```

Start with one recording to try the complete process. Omit `-MaxVideos 1`
to process up to 20 new recordings. Leave your computer awake while it works.
Analysis can take considerably longer than downloading.

The command checks recent completed OBK tournaments on SportBlox, skips
completed video IDs, downloads on your network, calibrates the camera, detects
shots, and stages candidate clips **locally**. It then opens a browser review:

1. Play each candidate clip.
2. Tick the highlights you want to keep. Nothing is selected by default.
3. Click **Save selection**. The terminal continues with upload/publication.

Only approved clips, posters and associated player photos are uploaded. The
feed is updated before old media is removed. Reload the website to see the
results; no Git commit or website rebuild is needed for new highlights.
Rejecting every candidate is allowed and marks that recording completed.
Detection is heuristic, not guaranteed: review is recommended.

To publish automatically without review:

```powershell
.\update-highlights.ps1 -SkipReview
```

Review mode deliberately proposes a broader set of plausible shots, including
long object-ball pots where the cue track is incomplete. Warnings beside each
clip explain uncertain visibility/contact/tracking. These are not verified
highlights until you watch and approve them. `-SkipReview` instead uses the
stricter automatic-publication rules and can return fewer or no highlights.
You cannot use `-SkipReview` at publication time to bypass review of a batch
that was generated in review mode.

### Login and prerequisites

Python 3.11+, Node, FFmpeg and FFprobe must be on PATH. The script creates a
private `.venv` and installs Python requirements when that environment is absent.
Those tools and dependencies are already available on the development PC.

Google access uses Application Default Credentials, or falls back to your
existing Firebase CLI login. The latter was verified on the development PC.
Short-lived tokens stay in memory; neither login credentials nor video files
are committed. No YouTube login/session is configured or required by default.
Local downloads can still encounter YouTube throttling or sign-in checks.

Read-only connectivity check:

```powershell
.\update-highlights.ps1 -Action check
```

If Google login expires, use `gcloud auth application-default login`, or install
`firebase-tools` and run `firebase login --reauth`. The account needs storage
access to this application's two buckets. Do not create a service-account key.

### Stop and resume

Ctrl+C stops the command and keeps staged results under `.work/batches/`.
If you close the review tab, reopen the printed local URL or use Ctrl+C and:

```powershell
.\update-highlights.ps1 -Action review -Batch '.work/batches/BATCH_NAME'
.\update-highlights.ps1 -Action publish -Batch '.work/batches/BATCH_NAME'
```

Or use `-Action resume -Batch '.work/batches/BATCH_NAME'` to review and then
upload in one command, matching the normal update flow.

`review` saves your selection without publishing; `publish` requires that saved
selection unless you explicitly pass `-SkipReview`. Already published batches
are not republished. Finish/publish a pending batch before starting another.
Interrupted/unprocessed recordings remain eligible on a subsequent update.
Failed uploads leave the batch intact for retry. Completed recordings stay
completed after retention removes their clips, preventing repeat downloads.

Full source recordings are deleted after each analysis; staged clips and small
diagnostic reports remain in the ignored batch folder. After successful upload
you may delete that batch folder to reclaim disk space. Do not remove an
unpublished batch if you want to keep its pending work.

### Reprocess previously completed recordings

Ordinary updates skip completed recordings. To explicitly rerun videos from an
old batch with the latest detector (without deleting processing history):

```powershell
.\update-highlights.ps1 -Action reprocess -Batch '.work/batches/OLD_BATCH'
```

Pass an array to `-Batch` to combine multiple old batches. This creates a new
review batch and does not overwrite the old local reports. The live feed and
cloud processing history are not changed until publication. Downloads and full
analysis run again; the new batch uses the current configuration.

## Highlight rules and storage limits

The camera must remain stable; scratches and break scatters are excluded.
Uncertain contact/tracking is excluded from automatic publication and flagged
for manual review instead. Banks require an object-ball cushion before a pot;
kicks require a cue-ball cushion before object contact followed by a pot.

Cloth colour is learned from multiple later frames, rejecting corrupt all-green
startup frames. A recording with **zero detected shots is an analysis failure**,
not a completed recording without highlights. Recordings with detected shots
but no qualifying candidates can still legitimately complete with zero clips.

**An object ball starting near any pocket is excluded**, even with a long cue
approach or bank/kick tag. `minObjectPocketDistance: 0.30` means 30% of the
table's width, measured on rectified coordinates (table dimensions 1 x 2).
Change it in `pipeline/config.json` if review suggests a different threshold.
Two existing archive examples were removed to follow this rule; three remain.
Classifier scores are rankings, not calibrated accuracy percentages.

Defaults: three recent completed tournaments within 30 days, 720p downloads,
five highlights per match, and **200 highlights / 2 GiB** retained media.
Newest match dates take priority. `maxAgeDays: 0` disables age expiration.
The storage cap is not a bandwidth or billing cap. It covers this app's clips,
posters and conservatively counted profile photos, not all shared-project usage.

## Website and hosting

The frontend uses Kotlin, Compose HTML, Kobweb and Silk; conventions are in
[AGENTS.md](AGENTS.md). The conventional app-module structure is:

```text
site/.kobweb/conf.yaml
site/src/jsMain/kotlin/org/obk/highlights/
  AppEntry.kt
  pages/
  components/layouts/
  components/sections/
  components/widgets/
  data/
  model/
site/src/jsMain/resources/public/
pipeline/                   # reusable processing and local review
infra/                      # isolated cloud-resource documentation
```

Java 25 and Kobweb CLI match the shotprediction site. Run `kobweb run` inside
`site`, then open **http://localhost:8082/OBK-Highlights/**. Only the active reel
plays; adjacent reels preload metadata, not the whole collection. Music is opt-in.
Player filters select match participants, not an inferred shooter. Filters can
combine a player, a tournament and a shot type; Home clears all filters.
Only tournaments with currently published highlights appear in the selector.

GitHub Pages deployment remains automatic when frontend changes reach `main`.
**The scheduled GitHub processing workflow has been removed.** Downloads and
analysis run only when you launch the local command. No self-hosted runner,
scheduled PC task or YouTube-cookie secret is needed.

Firebase project **ballbuddy-97095** is shared with 8ballbuddy, but this app uses
dedicated public-media and private-state buckets. The existing daily-challenge
backend is unchanged. See [infra/README.md](infra/README.md).

## Music

`pipeline/music.py` generates an original instrumental backing loop. To replace
it, upload audio you are authorized to use and update `musicUrl` in both
`pipeline/config.json` and `site/src/jsMain/resources/public/config.json`.
Commercial recordings by the previously named artists are not bundled.

## Verify

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s pipeline/tests -v
.\gradlew.bat :site:jsBrowserProductionWebpack
```

[pipeline/README.md](pipeline/README.md) describes reusable modules and limits.
