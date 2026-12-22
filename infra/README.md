# Shared Firebase project, isolated highlights resources

Project: `ballbuddy-97095` (number `1034086450839`), already on Blaze billing.
Region: `europe-west1`.

- Public media bucket: `ballbuddy-97095-obk-highlights`.
- Private processing bucket: `ballbuddy-97095-obk-highlight-state`.
- Service account: `obk-highlights-pipeline@ballbuddy-97095.iam.gserviceaccount.com`.
- Workload identity pool/provider: `obk-highlights/github`.
- Repository: `Flavelloni/OBK-Highlights` (ID `1507242411`).

The repository variables `GCP_PROJECT_ID`, `MEDIA_BUCKET`, `STATE_BUCKET`,
`GCP_WORKLOAD_IDENTITY_PROVIDER`, and `GCP_SERVICE_ACCOUNT` are already set.

The account has `roles/storage.objectAdmin` on these two buckets only. Public
read access is granted on the media bucket, which contains clips, posters,
player images, music and `feed.json`. The processing ledger and per-run results
are stored in the private bucket and never served to browsers.

The Workload Identity Provider trusts GitHub's issuer and requires all of:

```text
assertion.repository_id == '1507242411'
assertion.repository_owner_id == '41636143'
assertion.ref == 'refs/heads/main'
```

Its `google.subject` maps to `assertion.sub`; `attribute.repository` maps to
`assertion.repository`. The service account grants `roles/iam.workloadIdentityUser`
only to the pool's `attribute.repository/Flavelloni/OBK-Highlights` principal set.
No service-account keys are used. The scheduled GitHub processing workflow has
been removed; this identity remains available for possible future use.
A fork or pull-request branch cannot assume
the upload identity.

Both buckets use uniform bucket-level access. Media soft-delete retention is
disabled so removed videos release storage instead of staying as hidden retained
copies. Private state keeps the default seven-day soft-delete safety window.
Media CORS permits GET/HEAD from the Pages origin and the local development URLs.

The pipeline uploads new media, atomically replaces `feed.json`, saves completed
video IDs, then removes old and abandoned media. It never deletes outside this
app's `clips/`, `posters/`, and `players/` prefixes. Music and state are managed
separately. Count/byte limits are enforced after each publication; temporary new
uploads may briefly exceed the retained-feed size before cleanup finishes.

Cloud Storage requests and outbound traffic use the existing project's billing.
Retention caps stored highlights, not traffic charges. The existing Firebase
daily-challenge backend has not been redeployed or given new permissions.

Manual PC updates use the owner's Google ADC or existing Firebase CLI session.
These credentials remain local and are refreshed in memory. The local uploader
only targets the dedicated buckets above; it does not deploy Firebase functions
or change the existing challenge data. No permanent PC/GitHub runner is installed.

If rebuilding infrastructure, create the buckets/account/provider above and set
the repository variables. The provider resource value is:

```text
projects/1034086450839/locations/global/workloadIdentityPools/obk-highlights/providers/github
```

If a domain is added, update the bucket's CORS origins and Kobweb base path.
No Firebase Hosting or Firestore browser access is required for this website.
