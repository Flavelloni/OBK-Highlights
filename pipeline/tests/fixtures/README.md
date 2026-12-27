# Real trajectory regressions

These are numerical trajectories derived from the local OBK video investigation,
not recordings, credentials or published highlights. `tracksZlibBase64` is a
zlib-compressed JSON array encoded as base64 to keep repeated frame coordinates
compact. `test_real_events.py` decodes it using Python's standard library.

- `obk-confirmed-bank`: source 4q-EHZB7aDM around 10:29?10:31. Visually checked:
  orange/brown object hits left long cushion and is potted in near-right corner;
  cue ball stays visible. Local extracted clip starts at source 10:20, so fixture
  coordinates use clip-local time. Both rebound and final pocket entry require
  bounded inference, which must be flagged and restricted to manual review.
- `obk-post-contact-rebound`: QymvyRiXJ9A around 6:18. Cue contacts object first,
  then the left cushion. It is not a kick.
- `obk-cue-ball-positioning`: QymvyRiXJ9A around 9:02. Cue-ball repositioning
  before the break; full rack intact, no object-ball pot.

Replay tests check these labelled cases and inference safeguards. They do not
measure recall across unseen footage or prove detection of all banks/kicks.

`reviewer-labels.json` records three user corrections to the rerun's false bank
predictions. `bank-example-manifest.json` records four later confirmed banks,
their source timestamps and baseline findings. These two files are labels and
research provenance, not executable regressions or claims of improved accuracy.
Keep the fourth supplied bank held out of parameter tuning.

Additional compressed numerical fixtures (coordinates rounded to six decimals):

- `bank-side-pocket`: IOS_N2vXEhU around 22:58-23:00, bank of the black ball from
  the left long cushion to the right side pocket. Automatic calibration/tracking.
- `bank-other-camera`: vUoPkyDvS9c around 15:26-15:29, orange/brown ball banks
  into the right side pocket. Automatic saturated-mask/seam calibration.
- `negative-bank-tap-in`, `negative-bank-identity`, `negative-bank-actually-kick`:
  the three user corrections in `reviewer-labels.json`, retracked from local
  source sections. Tests prohibit a bank tag; the last test does not pretend
  the pipeline reliably recovered the kick or complete cue identity.

Current end-to-end checks recover the first two supplied banks, not all four.
The two short-cushion banks remain misses. The held-out 31:35 example also
rejects an obstructed per-clip calibration sample; reusing automatic calibration
from the same recording does not resolve its tracking miss. These limitations
must not be hidden by publishing the separately user-confirmed clips.

`camera-dark-furniture.json` stores simplified colour-mask outlines, not video
pixels, from 14 calibration samples of AuybUjpIE98. Synthetic brightness layers
reproduce the failed far-rail fit and its bright-mask recovery, including moving
player obstructions and the end-of-match overlay. The expected corners are
test-only references, never runtime calibration overrides. Tests also shift
half the samples to ensure the retry still rejects a camera change.
