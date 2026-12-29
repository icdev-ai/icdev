# CUI // SP-CTI — `lambda-python`: tag `3.12` KEPT, digest NOT moved — the re-measurement could not run, and upstream has already rebuilt past this card (artifact-fresh-6855ba1e3b)

**Decision: no pin change on this card.** The tag `public.ecr.aws/lambda/python:3.12`
is kept deliberately, for the reason recorded in
`docs/audits/artifact-fresh-9daf559a8b-lambda-python-pin.md`: every Lambda emitted
by this tree's IaC generators declares `python3.12`, and floci builds the image ref
as `lambda/python:<minor of the declared Runtime>`. The digest stays at
`sha256:f7d432007df1f8c1091c66b21e8ce3983820b1b753ab725b625b292ddfbd1965`
(pinned by artifact-fresh-b61a25e0c5, PR #2666), because the measurement that every
earlier re-vendor of this line made could not be made here.

## What the card said

`artifact_freshness` (xrv-pin-01), decided on `digest`:

> the tag floci chooses '3.12' has moved: pinned `sha256:f7d43200…`, upstream now
> serves `sha256:a02e8fe4…`

## What the survey said when this card was picked up

Re-run 2026-12-11T19:56Z:
`python -m tools.airgap.artifact_freshness --artifact lambda-python --json`

```
status: behind   basis: digest   digest_drift: true
declared_digest: sha256:f7d432007df1f8c1091c66b21e8ce3983820b1b753ab725b625b292ddfbd1965
observed_digest: sha256:ba92c8f2bdeb994bb22bc4d04d18967adedee1e8c621415090fcf9bd7e1959fa
```

The card's `a02e8fe4…` is already superseded. Per its acceptance criterion, reporting
`behind` against a NEWER release than `a02e8fe4…` is an allowed outcome.

## Registry metadata (read-only, no pull)

I read the amd64 image config of each digest through the ECR Public registry API
(anonymous pull token). Nothing was pulled or run.

| digest | config `created` | layers | layer 1 (base) | layers 2–6 |
|---|---|---|---|---|
| `f7d43200…` (tree pin) | 2026-12-02T15:17:30Z | 6 | `5812d068116d` | `cd3959fd…`, `11e7874e…`, `b129d271…`, `521d59dd…`, `1ba08796…` |
| `a02e8fe4…` (card's upstream) | 2026-12-07T21:26:04Z | 6 | `5812d068116d` | `c43366f7…`, `b8b30574…`, `5c1d3f99…`, `d7b85239…`, `d8913c07…` |
| `ba92c8f2…` (upstream now) | 2026-12-11T14:11:29Z | 6 | `5812d068116d` | `b7294bca…`, `c99fa642…`, `a06f1e82…`, `38ab649b…`, `ee4d9954…` |

So `ba92c8f2…` is strictly newer than `a02e8fe4…`. All three share the base layer,
and the five layers above it changed in each rebuild. Layer digests do not show
whether the *content* changed: the earlier rebuilds in this series also changed
layer digests while the OS release, rpm set, Python, awslambdaric and boto3 stayed
the same (see artifact-fresh-1bc0da203d through 01bb14635b). Only
b61a25e0c5 recorded a real content move.

## Why the pin is NOT moved to `ba92c8f2…` (or `a02e8fe4…`)

Moving the pin is a supply-chain act. Every earlier re-vendor of this line did three
things: `docker pull` by digest, inspect the content (`/etc/system-release`,
`python3 --version`, `rpm -qa`, awslambdaric/boto3), and re-drive a live floci 2.0.1
to watch a `python3.12` invoke. None of those could run for this card:

* This Windows PC has no Docker (`docker: command not found`). It was removed when
  dev moved to the Omarchy laptop on 2026-10-19.
* The laptop that ran the earlier probes (`ssh omarchy`, 192.168.1.179) was
  unreachable: `ssh: connect to host 192.168.1.179 port 22: Connection timed out`.

If `ba92c8f2…` went into the pin file without those steps, the file would claim a
measurement nobody made. The card says explicitly that "a digest changed here
without a re-measurement is a claim nobody observed."

## What happens next

`ba92c8f2…` is a new idempotency key
(`artifact-freshness:lambda-python:sha256:ba92c8f2…`), so the reflex files it as its
own card. That card should do the pull, inspect and re-drive on a host with Docker.

## Residual risk

* **The vendored image is two rebuilds behind the tag.** An air-gap bundle re-cut
  from the tag today would contain `ba92c8f2…`, not the digest the pin file names.
  The pin file stays the source of truth for the bundle. It still names an image
  that was measured end to end, and that image is still pullable by digest.
* **This card will keep coming back.** The tag has rebuilt more than sixteen times
  since 2026-10-02. The fix named in artifact-fresh-c04b654d3d still stands, and it
  is a decision about the reflex, not this pin: compare image content instead of
  the digest, or stop tracking a mutable tag's digest between deliberate re-vendors.
* An AI session wrote this record. Reviewing the PR is the human decision the card
  asks for.
