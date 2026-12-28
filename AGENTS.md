# Project rules

These instructions apply to this entire repository on every task.

## Website

- Use Kotlin, Compose HTML, Kobweb and Silk for the website.
- Prefer Kobweb/Silk wrappers whenever suitable: Box, Row, Column, SimpleGrid,
  Button, Image, Link and SpanText. Do not use raw Div elements for layout.
- Prefer typed Modifier APIs. Use scoped CSS for responsive layouts, scroll
  snapping and browser features that lack a suitable typed wrapper.
- Use Kobweb Font Awesome Fa* icons for controls, not emoji or custom drawings.
- Raw Video, Audio, semantic headings and native select/dialog elements are
  acceptable where a suitable wrapper is unavailable; explain unusual exceptions.
- Keep the conventional site/src/jsMain/kotlin/org/obk/highlights hierarchy:
  pages, components/layouts, components/sections, components/widgets, data, model.
- The primary experience is video-first, native vertical scroll-snap reels.
  Preserve the full table and pockets; never force a portrait crop of the cloth.
- Shot categories are internal/review metadata, not public reel labels or filters.
- Playback is silent: no background music, audio controls or music URLs in feeds.
- Check phone and desktop layouts, keyboard controls and the GitHub Pages base path.

## Processing and backend

- Keep reusable Python processing separate from the Kobweb presentation.
- Backend project: ballbuddy-97095. Only manage dedicated obk-highlights buckets
  and identities. Do not deploy or modify the existing daily-challenge backend.
- Do not put raw recordings, generated clips, credentials or service-account
  keys in Git. Local updates use the owner's Google login (ADC or existing
  Firebase CLI session); never copy credentials into the repository. Processing
  is manual/local, not a scheduled GitHub download job.
- Keep review optional but enabled by default. Stage media locally and do not
  upload or update the processing ledger until the user publishes the batch.
- Manual-review proposals and automatic publication must use separate gates.
  Show uncertainty warnings to reviewers; never auto-publish review-only clips.
  Between-frame cushion contacts and extrapolated pocket entries are review
  hypotheses, not verified events. Preserve their flags and automatic rejection.
- Raised-cue jump proposals are experimental and review-only. They do not prove
  airborne motion; show verification warnings only in review, never auto-publish.
- Reject corrupt startup frames when learning cloth colour. Zero detected
  shots is an analysis failure, not proof that a match has no highlights.
- Exclude object balls initially near any pocket, regardless of cue distance,
  except bank shots. Banks retain all pot/contact/identity/review safety gates.
- Publish only after media uploads succeed. Enforce retention by both count and
  bytes, updating the feed before removing old media. Never delete source videos
  or objects outside this application's buckets and prefixes.
- Persist processing state across jobs; retries must not publish duplicates.
- Explicitly user-confirmed examples may use the curated publishing path. Keep
  their provenance separate from detector success; never mark a full match
  processed solely because selected example shots were published.
- Automated selections are heuristic. Do not label them as human/video-reviewed.
  Preserve diagnostic reports and reject uncertain camera/ball tracking.
- Player names on a reel identify the match participants, unless the actual
  shooter is independently known. Never infer who shot from name order alone.

## Verification

- Python: python -m unittest discover -s pipeline/tests -v
- Frontend: ./gradlew :site:jsBrowserProductionWebpack
- Export: use the flags in .github/workflows/pages.yml and verify real media.
- Test discovery, retry state, retention, and classifier regressions with
  meaningful fixtures. Avoid tests that only assert source text.
