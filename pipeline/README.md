# Processing tools

Recommended entry point: `update-highlights.ps1` in the repository root.
It runs `python -m pipeline.local update`, using a local Google login, with
browser review enabled by default. No scheduled processing workflow is enabled.
See the root README for commands, login and resume instructions.

## Modules

- `discovery.py`: decodes public Next.js flight JSON without executing page JS.
  Finds recent active/completed OBK tournaments, then selects only finished
  matches with ended recordings. Live flags and unfinished broadcasts remain
  excluded during ongoing tournaments. Preserves match/player
  names, images and completed broadcast parts. Rejects recordings shared by
  multiple matches without unambiguous timing information.
  Configured `excludedTournamentNames` are filtered before the recent-tournament
  limit, using exact names with case/whitespace normalization.
- `camera.py`: estimates a fixed table across many frames and rejects unstable
  views. Cropping preserves the table and pockets rather than forcing portrait.
  If ordinary and saturation-only masks fail, a brighter-mask retry excludes
  dark blue furniture joined to the cloth. All attempts retain the same
  multi-frame/geometry gates; dim valid cloth keeps its original mask. Success
  and failure diagnostics record mask thresholds and each attempted fit.
- `vendor/extract_pool_shots.py`: standalone copy of the shotprediction segmenter.
- `tracker.py`: POC trajectory tracking, cushion events and pot candidates.
  Review mode permits bounded near-rail reversals and short pocket-entry
  extrapolations, retaining explicit inferred-event flags. Strict mode does not.
  Cue/black association uses initial brightness as well as hue. Object-only
  tracks can propose long paths but cannot establish a bank versus a kick.
  Review pocket extrapolation is bounded by time, distance and fit error;
  a short approach is review-only, and a bank needs substantial rail departure.
- `selection.py`: conservative contact, identity continuity and scratch gates;
  rejects object balls starting within `minObjectPocketDistance` of ANY pocket,
  except bank shots (including combinations with other tags).
  Distance is straight-line proximity, in rectified table-width units, not ball
  travel distance. Default .30. `automatic_highlights` retains strict gates;
  `review_highlights` allows plausible object-only pots and imperfect visibility
  with explicit warnings. Both exempt banks from pocket proximity only; valid
  positions and all other pot, contact, identity, scratch and break gates remain.
  Inferred pocket/cushion events are always rejected by automatic selection,
  even if a review-mode analysis is passed to it accidentally.
- `jump.py`: experimental pre-strike raised-cue evidence, only for manual-review
  pots with a reliable cue identity/contact. See the limitations below.
- `run.py`: shared downloader, analysis, crop/export and legacy per-worker stages.
- `local.py`: sequential local batch orchestration, disk staging and publishing.
  `update --player NAME_OR_ID` selects either match participant by exact full
  name or Cuescore ID (case/whitespace normalized); repeat for OR matching.
  Filtering precedes the video limit and keeps completed-video skipping and
  discovery exclusions. Unknown filters fail before downloads. Saved batches
  retain their filters; resume never refilters an existing selection.
  Local commands retry failed hosted downloads immediately. Only complete video
  IDs are skipped, including reviewed recordings with every candidate rejected.
  `reprocess --batch OLD --batch OTHER` explicitly revisits those recordings
  into a new batch without first deleting cloud state. `resume --batch NAME`
  opens review and publishes afterward. Zero detected shots raises a failure;
  detected shots with zero qualifying highlights can still complete normally.
  Every processing exception stops the batch immediately with a nonzero exit.
  Counts distinguish complete, failed and never-attempted videos. `resume`
  retries only incomplete entries, preserving successful analysis and media.
  Publication rejects incomplete batches before any upload or cloud state write.
- `local_auth.py` / `firebase-session.cjs`: prefer Google ADC; otherwise refresh
  an existing Firebase CLI login. Tokens are piped privately to Python, never
  printed in user-facing commands, committed or written into staged batches.
  Do not invoke the credential pipe helper directly in a terminal.
- `review.py`: loopback-only browser review, on an ephemeral port. Video seeking
  uses byte ranges. Review saves a token-protected approval list bound to the
  candidate IDs. Standalone review saves locally; update/resume/reprocess invoke
  publication after saving and report its actual success or failure in the page.
  No clip is selected by default.
- `storage.py`: uploads approved media, atomically updates the feed, writes
  processing state and only then removes old/abandoned media in owned prefixes.
  Count/byte retention is isolated from Shotprediction's resources.
- `curated.py` / `curated-banks.json`: stage and explicitly publish user-confirmed
  bank examples from existing local sections. Correct source offsets, match
  metadata, crops and approval provenance are retained. Full-match processing
  status is not changed. Same-recording camera calibration can be reused across
  sections, but never transferred silently between different source recordings.

`python -m pipeline.local review --batch .work/batches/NAME` saves only.
`python -m pipeline.local publish --batch .work/batches/NAME` publishes the
saved selection. `--skip-review` on update/reprocess uses strict automatic
selection and does not claim human review. It cannot bypass approval for a
batch generated in review mode. Interrupted batches stay local.
After publication, bulk local media, CSV and compressed trajectories are
automatically deleted from fully successful batches. JSON receipts/reports are
kept. Pending/failed batches are never cleaned. `python -m pipeline.local cleanup`
also cleans older finished batches, with no cloud access; updates do this too.

Defaults live in `config.json`: three tournaments / 30 days; 20 videos per run;
720p; unlimited qualifying shots per match for manual review; five per match
for unattended automatic selection only (`maxHighlightsPerMatch`);
200 highlights / 2 GiB retained; no age expiry.
Full recordings are temporary and never uploaded. Diagnostics stay local.
The source downloader can optionally use `YOUTUBE_COOKIES_FILE` if you later
configure an authorized session; none is read from your browser automatically.
PowerShell also accepts `-CookiesFile PATH`; Python accepts `--cookies-file PATH`.
Exports must be Netscape format, outside this repository, contain YouTube
cookies and not be wholly expired. `check-cookies` validates locally without
network/cloud access and does not display cookie values. It cannot verify that
YouTube accepts a session. Neither the path nor cookie contents are stored in
batch metadata. See the root README for browser-side steps and resume commands.

## Limits

### Experimental jump candidates (manual review only)

Normal update/resume processing also looks for a raised-cue **proxy** before a
cue-linked successful pot. A thin shaft near the stationary cue ball must be
visible in at least three distinct pre-strike frames. Its direction is compared
with the cue ball's initial travel direction projected onto the calibrated
table, and an approximate camera-up direction. A steep line by itself is not
enough. The extra scan decodes about one second only for eligible pots; it does
not run in `--skip-review` mode or download another recording.

This can propose short pots too: being a long pot/bank/kick is not required.
Existing pot, contact, scatter, scratch and near-pocket checks still apply;
only banks retain the near-pocket exemption. Review shows **Possible jump
shot — please verify**. Raised-cue evidence is explicitly unverified and cannot
pass automatic selection, even with another qualifying category. Approval
still uses the ordinary review-and-publish workflow.

Monocular footage cannot prove the cue was elevated or the ball airborne.
Occlusion, dark cues, ambiguous angles, masse/swerve and tracker errors cause
misses or false positives. Geometry/encoded-video tests are synthetic; real
jump examples are still needed to assess and tune accuracy. Diagnostics retain
the timestamps, shaft endpoints and method, not invented confidence scores.
Categories remain available in review/diagnostics, but are hidden on the public
website. Completed recordings and already-staged clips are not reprocessed
automatically after an upgrade; new analysis uses the new detector.

Scores are heuristic rankings, not confidence percentages. Automation can miss
highlights or misidentify balls/pots; review is recommended. Banks need an
object-ball cushion before potting. Kicks need a cue-ball cushion before object
contact and then a pot; a cue-ball cushion after contact is not a kick. The
pipeline does not establish every foul rule or identify who actually shot.

Local staging uploads nothing until publication. Upload failures cannot advance
the feed or processing ledger. Publishing rejected recordings still saves their
completed status so the next run does not keep proposing them. Published media
can briefly exceed the retained cap before cleanup, and outbound traffic is not
limited by that cap. Avoid concurrent publishers on other computers.

Tests: `python -m unittest discover -s pipeline/tests -v`.
Tests cover event order, false identity/pot cases, near-pocket exclusions,
camera stability, discovery, retention, staging, selective publication, resumable
failure and review HTTP/range/security. Synthetic tests do not measure real-video
detector accuracy.
Compressed numeric trajectory fixtures cover confirmed real banks, a post-contact
cue-ball rebound, pre-break cue-ball positioning and three user-corrected false
banks. Their provenance is in `tests/fixtures/README.md`; they are not a recall
benchmark. Two later short-cushion banks remain automatic misses; confirmed
curated publication is separate from detector performance.
