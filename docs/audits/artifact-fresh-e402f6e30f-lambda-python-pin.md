# CUI // SP-CTI — `lambda-python`: the tag rebuilt past this card's digest before pickup; pin left as-is (artifact-fresh-e402f6e30f)

**Decision: no pin change on this card.** The tag `public.ecr.aws/lambda/python:3.12`
is kept for the reason recorded in
`docs/audits/artifact-fresh-9daf559a8b-lambda-python-pin.md`: every Lambda this
tree's IaC generators emit declares `python3.12`. The digest this card asks for
is no longer what the tag serves. It was superseded before the card was picked up.

## What the card said

`artifact_freshness` (xrv-pin-01), decided on `digest`:

> the tag floci chooses '3.12' has moved: pinned `sha256:f7d43200…`, upstream
> now serves `sha256:cd8ca7bc…`

The pin it names (`f7d43200…`) is the tree's pin, set by artifact-fresh-b61a25e0c5
(PR #2666, 2026-12-03).

## What the survey said when this card was picked up

Re-run 2026-12-11:
`python -m tools.airgap.artifact_freshness --artifact lambda-python --json`

```
status: behind   basis: digest   digest_drift: true
declared_digest: sha256:f7d432007df1f8c1091c66b21e8ce3983820b1b753ab725b625b292ddfbd1965
observed_digest: sha256:ba92c8f2bdeb994bb22bc4d04d18967adedee1e8c621415090fcf9bd7e1959fa
```

## Ordering, measured from the registry

I read each manifest list and its `linux/amd64` image config from the ECR Public
registry API. No image was pulled.

| index digest | amd64 manifest | config `created` | layers |
|---|---|---|---|
| `f7d43200…` (tree's pin) | `3cfffaba…` | 2026-12-02T15:17:30Z | 6 |
| `cd8ca7bc…` (card's upstream) | `79004e32…` | 2026-12-09T02:26:05Z | 6 |
| `ba92c8f2…` (upstream at pickup) | `d56cfb29…` | 2026-12-11T14:11:29Z | 6 |

`ba92c8f2…` is newer than the digest this card names. The card's acceptance
criterion allows this outcome: it "reports `behind` against a NEWER release than
`sha256:cd8ca7bc…`".

## Why neither `cd8ca7bc…` nor `ba92c8f2…` is vendored here

Moving the pin is a supply-chain act. Every earlier re-vendor of this line used
the same steps: `docker pull` by digest, inspect the content (OS release, rpm
set, Python, awslambdaric, boto3), and re-drive a live floci 2.0.1 to observe a
`python3.12` invoke. Docker is not installed on the host that ran this card, and
none of those steps ran. Vendoring `cd8ca7bc…` would pin a build that the tag
already stopped serving. Writing `ba92c8f2…` would claim a measurement nobody
made. `ba92c8f2…` is a new idempotency key
(`artifact-freshness:lambda-python:sha256:ba92c8f2…`), so the reflex files it as
its own card, and that card does the pull, inspect and re-drive.

## Residual risk

* **This is the third rebuild in nine days** (f7d43200 → cd8ca7bc → ba92c8f2).
  The fix named in artifact-fresh-c04b654d3d still stands, and deciding it is out
  of scope here: compare image content rather than digest, or stop tracking a
  mutable tag's digest between deliberate re-vendors.
* An AI session made this decision. The PR review is the human decision the card
  asks for.

Only `vendor/images/images-floci-runtime.txt` (a comment) and this record were
changed. The pinned digest in `vendor/images/` and `args/floci_runtime_images.yaml`
was not touched.
