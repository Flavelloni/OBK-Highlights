# OBK Highlights

Video-first pool reels from Oslo Biljardklubb: long pots, banks and kicks,
with player photos and player/tournament/shot-type filters.

Website: **https://flavelloni.github.io/OBK-Highlights/**

## Update the highlights from your computer

From this repository in PowerShell:

```powershell
.\update-highlights.ps1 -MaxVideos 1
```

Start with one recording to try the complete process. Omit `-MaxVideos 1`
to process up to 20 new recordings. Leave your computer awake while it works.
Analysis can take considerably longer than downloading.

The command checks recent ongoing and completed OBK tournaments on SportBlox,
but only selects finished matches with ended recordings; live broadcasts and
unfinished matches are excluded even while a tournament is ongoing. It skips
completed video IDs, downloads on your network, calibrates the camera, detects
shots, and stages candidate clips **locally**. It then opens a browser review:

1. Play each candidate clip.
2. Tick the highlights you want to keep. Nothing is selected by default.
3. Click **Save selection**. Keep the tab open while the selected clips upload.
   The page confirms **Published successfully** only after publication finishes.
   If it fails, a red **Not published** warning preserves your selection and
   explains how to retry; saving alone does not mean the clips are live.

Only approved clips, posters and associated player photos are uploaded. The
feed is updated before old media is removed. Reload the website to see the
results; no Git commit or website rebuild is needed for new highlights.
Rejecting every candidate is allowed and marks that recording completed.
Detection is heuristic, not guaranteed: review is recommended.

### Update matches for specific players

Use the full participant name shown on SportBlox (case/whitespace insensitive),
or the numeric player ID from their Cuescore profile URL:

```powershell
.\update-highlights.ps1 -Player 'Umar Hayat Ali' -MaxVideos 3
.\update-highlights.ps1 -Player 'Umar Hayat Ali','Jan Thomassen' -MaxVideos 3
.\update-highlights.ps1 -Player '1006549' -MaxVideos 3
```

Add `-CookiesFile 'C:\Users\H301022\youtube-cookies.txt'` as usual if needed.
Multiple players mean **any** of those participants, not only matches between
them. Names are exact, not substring searches; an unknown name/ID stops with a
clear error before downloading. Filtering happens before the video limit, so
`-MaxVideos 3` selects up to three matching, unprocessed recordings. The normal
recent-tournament/lookback limits, exclusions, completed-video skipping and
manual-review gate still apply. Omitting `-Player` keeps the all-player update.

This filters **matches**, not which participant actually shoots a highlight;
both players' shots can be proposed for review. It applies only to a new
`update` batch. Finish an unfinished batch first, and resume it without
`-Player`: its saved selection is retained and is never silently changed.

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

### YouTube sign-in checks

If YouTube asks the downloader to sign in, you can supply your own authorized
cookie export. This is optional; anonymous downloads still work when YouTube
allows them. A cookie file is a session credential, not a guarantee of access.
The pipeline never reads or decrypts Chrome/Edge browser cookie stores.

What you do in your browser:

1. Open YouTube in Edge and confirm that the recording plays with your account.
2. Export **YouTube cookies only** in Netscape `cookies.txt` format using a
   cookie-export extension you trust and explicitly authorize. The
   [official yt-dlp FAQ](https://github.com/yt-dlp/yt-dlp/wiki/FAQ#how-do-i-pass-cookies-to-yt-dlp)
   links an exporter called **Get cookies.txt LOCALLY**. Review its permissions;
   do not install similarly named extensions without checking the publisher.
   No disabled browser security, cookie-store decryption or administrator access
   is needed or supported by this project.
3. Save it outside every repository, for example
   `C:\Users\H301022\youtube-cookies.txt`. Treat it like a password: do not
   share, commit, upload to cloud storage, paste into chat, or include in logs.

From the OBK-Highlights folder, validate the supplied file locally:

```powershell
.\update-highlights.ps1 -Action check-cookies -CookiesFile 'C:\Users\H301022\youtube-cookies.txt'
```

This checks format, YouTube cookie domains and whether all cookies are expired.
It does not contact YouTube or prove that the exported session is logged in or
will be accepted. Next resume the existing interrupted batch (use the folder
printed by the failed command, not a new batch):

```powershell
.\update-highlights.ps1 -Action resume -Batch '.work/batches/BATCH_NAME' -CookiesFile 'C:\Users\H301022\youtube-cookies.txt'
```

For future updates, pass the same `-CookiesFile` parameter. Alternatively set
`$env:YOUTUBE_COOKIES_FILE = 'C:\Users\H301022\youtube-cookies.txt'` in your
PowerShell session; an explicit parameter overrides it for that invocation.
Neither the path nor cookie contents are saved in batch manifests. yt-dlp may
update the cookie file, so it needs to remain writable. Common cookie-export
filenames are ignored by Git as a second safeguard, not permission to store
credentials in the repository.

If YouTube rejects the export, processing stops at that first recording without
publishing. Cookies expire or rotate; check browser access and replace the
export if necessary. Do not repeatedly retry a blocked batch or disable browser
protections. Remove the export when no longer needed; revoke that session in
your account if you suspect the file was exposed.

### Stop and resume

Ctrl+C stops the command and keeps staged results under `.work/batches/`.
If you close the review tab, reopen the printed local URL or use Ctrl+C and:

```powershell
.\update-highlights.ps1 -Action review -Batch '.work/batches/BATCH_NAME'
.\update-highlights.ps1 -Action publish -Batch '.work/batches/BATCH_NAME'
```

Or use `-Action resume -Batch '.work/batches/BATCH_NAME'` to review and then
upload in one command, matching the normal update flow.

Processing now stops on the **first failed recording**, returning an error exit
code and reporting completed, failed and not-attempted counts. It does not
continue through the rest of a blocked batch, upload clips or report success.
Resolve the reported issue, then use `-Action resume -Batch ...`: it retries
only failed/unprocessed recordings and keeps previously completed local work.

`review` saves your selection without publishing and explicitly says **Saved
locally**; `publish` requires that saved
selection unless you explicitly pass `-SkipReview`. Already published batches
are not republished. Finish/publish a pending batch before starting another.
Interrupted/unprocessed recordings remain eligible on a subsequent update.
Failed uploads leave the batch intact for retry. Completed recordings stay
completed after retention removes their clips, preventing repeat downloads.

If camera calibration fails, inspect that recording's `calibration-debug/`
folder: sampled frames, cloth masks, a consensus mask when available, and
`failure.json` preserve the reason even after the temporary recording is
removed. A shallow extra cloth-outline vertex can be simplified, but every
accepted calibration still needs consistent cushion boundaries across frames.

Full source recordings are deleted after each analysis. After successful
publication (including rejection of every candidate), the command automatically
removes the finished batch's local clips, photos, previews, motion CSV and full
compressed tracks. Small JSON receipts/reports remain so history, diagnostics
and explicit reprocessing still work. Pending reviews, failed uploads and
batches containing failed/unprocessed recordings are left untouched.

The next update also cleans older finished batches. To run cleanup alone,
without downloading, uploading or Google login:

```powershell
.\update-highlights.ps1 -Action cleanup
```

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

Incomplete batches cannot be published. If you manually open review before
processing is finished, the review page shows the failed/unprocessed counts;
saving that review does not mark those recordings completed.

## Highlight rules and storage limits

The camera must remain stable; scratches and break scatters are excluded.
Uncertain contact/tracking is excluded from automatic publication and flagged
for manual review instead. Banks require an object-ball cushion before a pot;
kicks require a cue-ball cushion before object contact followed by a pot.

Manual review can also propose fast banks missed between sampled frames: an
observed near-rail reversal and a short, consistent approach into a pocket can
provide a hypothesis. Such clips carry explicit cushion/pot uncertainty warnings
and are never eligible for automatic publication. Real numeric regression
fixtures include confirmed banks and user-corrected false banks; this is not a
measured detection rate across all matches. Brightness separates cue and black
ball identities, not just their otherwise-similar neutral hue histograms.
Object-only tracks no longer receive bank labels when cue/object identity is
unknown. Small jaw jitter without a substantial departure is not a bank highlight.

Table calibration retries a saturated-cloth mask when muted blue surroundings
contaminate the outline. A persistent inner cushion seam can refine the colour
boundary; transient player shadows cannot. Camera/boundary checks still apply.
The supplied short-cushion banks remain missed automatically in current tests;
the held-out example also fails calibration on its obstructed short sample.
Known examples can be published explicitly without pretending the detector found them.

### Explicitly confirmed examples

`pipeline/curated-banks.json` is an edit list for the four user-confirmed banks.
It contains source references/times, not videos or credentials. To stage from
the existing ignored local example clips:

```powershell
.\.venv\Scripts\python.exe -m pipeline.curated --manifest pipeline/curated-banks.json --sources .work/bank-kick-investigation --output .work/curated-banks
```

Inspect the cropped MP4 files under the output's `media/clips` directory. Only
append `--publish` when those specific examples have been approved. This path
uploads only the confirmed examples, records their verification explicitly and
does **not** mark their whole source matches processed. It does not approve
other review candidates. No frontend rebuild is needed: reload the live feed.

Rerun publication deduplicates the same source event even if its detected pot
timestamp shifts by up to two seconds, provided the clips substantially overlap.
Explicitly confirmed examples take precedence over later heuristic detections.

Cloth colour is learned from multiple later frames, rejecting corrupt all-green
startup frames. A recording with **zero detected shots is an analysis failure**,
not a completed recording without highlights. Recordings with detected shots
but no qualifying candidates can still legitimately complete with zero clips.

**An object ball starting near any pocket is excluded, except for bank shots**.
Long cue approaches and kicks alone do not bypass this rule. Banks retain all
other tracking, pot, scratch and review safeguards. `minObjectPocketDistance: 0.30` means 30% of the
table's width, measured on rectified coordinates (table dimensions 1 x 2).
Change it in `pipeline/config.json` if review suggests a different threshold.
Two existing archive examples were removed to follow this rule; three remain.
Classifier scores are rankings, not calibrated accuracy percentages.

Defaults: three recent ongoing/completed tournaments within 30 days, 720p downloads,
all qualifying non-overlapping shots for manual review, and **200 highlights /
2 GiB** retained media. Only unattended automatic selection is capped at five
highlights per match (`maxHighlightsPerMatch`).
Newest match dates take priority. `maxAgeDays: 0` disables age expiration.
`excludedTournamentNames` in `pipeline/config.json` excludes **CC Norwegian
Doubles**. Names are matched exactly after normalizing case and whitespace;
excluded tournaments do not consume one of the three recent-tournament slots.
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
plays; adjacent reels preload metadata, not the whole collection. Playback is silent.
Player filters select match participants, not an inferred shooter. Filters can
combine a player and a tournament; Home clears all filters. Shot categories
are internal metadata only, not labels or filters on the public website.
Only tournaments with currently published highlights appear in the selector.

Reels and the tournament selector show the newest tournament first, using its
match date rather than publication time. Scrolling past the last reel continues
from the first; scrolling upward from the first returns to the last. This also
works inside the currently selected player/tournament/shot-type filters.

Each retained shot has a shareable URL, for example
`https://flavelloni.github.io/OBK-Highlights/?shot=IOS_N2vXEhU-1380300`.
The address bar follows the visible shot without adding a browser-history entry
for every scroll. A shared link opens that shot directly, including an older
tournament. Missing/deleted shots fall back to the latest highlights with a
short notice. The Share button opens Copy link, WhatsApp, Email and native
sharing where available. Playback pauses while that sheet is open.

GitHub Pages deployment remains automatic when frontend changes reach `main`.
**The scheduled GitHub processing workflow has been removed.** Downloads and
analysis run only when you launch the local command. No self-hosted runner,
scheduled PC task or YouTube-cookie secret is needed.

Firebase project **ballbuddy-97095** is shared with 8ballbuddy, but this app uses
dedicated public-media and private-state buckets. The existing daily-challenge
backend is unchanged. See [infra/README.md](infra/README.md).

## Verify

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s pipeline/tests -v
.\gradlew.bat :site:jsBrowserProductionWebpack
.\gradlew.bat :site:jsBrowserTest
```

`site/scripts/browser-navigation-smoke.mjs` runs the phone/desktop browser checks
with built-in Node APIs. Serve a release build under `/OBK-Highlights/`, launch
an isolated headless Chrome with a loopback CDP port, then set `PREVIEW_URL` and
`CHROME_DEBUG_URL` if different from the script defaults. It uses an intentionally
shuffled three-shot fixture, real public media and mocked native share/clipboard
calls; it does not publish data or access a normal browser profile.

[pipeline/README.md](pipeline/README.md) describes reusable modules and limits.
