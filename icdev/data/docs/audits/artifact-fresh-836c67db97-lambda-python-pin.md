# CUI // SP-CTI — `lambda-python`: this card was ALREADY SATISFIED when picked up; pin left as-is (artifact-fresh-836c67db97)

**Decision: no pin change on this card.** The tag `public.ecr.aws/lambda/python:3.12`
is kept for the reason recorded in
`docs/audits/artifact-fresh-9daf559a8b-lambda-python-pin.md` (every Lambda this
tree's IaC generators emit declares `python3.12`), and the digest this card asks
for is ALREADY the pin.

## What the card said

`artifact_freshness` (xrv-pin-01), decided on `digest`:

> the tag floci chooses '3.12' has moved: pinned `sha256:3856536f…`, upstream
> now serves `sha256:f7d43200…`

## What the tree already held

`vendor/images/images-floci-runtime.txt` and `args/floci_runtime_images.yaml`
already pin `sha256:f7d432007df1f8c1091c66b21e8ce3983820b1b753ab725b625b292ddfbd1965`,
moved there by artifact-fresh-b61a25e0c5 (commit `13a6e2b36`, PR #2666,
2026-12-03). That card measured the content (Amazon Linux 2023.12.20261109,
Python 3.12.16, awslambdaric 4.2.3, boto3 1.43.127) and re-drove floci 2.0.1
against the pull. This card was filed against the pin from BEFORE that move. It
is one card behind the tree, which is the same shape as 799d481d97 and
4f06323aec.

## What the survey said when this card was picked up

Re-run 2026-12-08T08:13Z:
`python -m tools.airgap.artifact_freshness --artifact lambda-python --json`

```
status: behind   basis: digest   digest_drift: true
declared_digest: sha256:f7d432007df1f8c1091c66b21e8ce3983820b1b753ab725b625b292ddfbd1965
observed_digest: sha256:a02e8fe47c7794cb2702ca10a9ae83fd35ce0a3e26b293249bd8ee9d33468738
```

`behind` is reported against `a02e8fe4…`, which is NEWER than the digest this card
names. The card's acceptance criterion allows exactly this outcome ("reports
`behind` against a NEWER release than `sha256:f7d43200…`").

## Why `a02e8fe4…` is NOT vendored here

Moving the pin is a supply-chain act. Every earlier re-vendor of this line
followed the same steps: `docker pull` by digest, inspect the content, and
re-drive a live floci 2.0.1 to observe a `python3.12` invoke. None of those steps
ran on this card. Writing `a02e8fe4…` into the pin file without them would claim
a measurement nobody made. The newer digest is a NEW idempotency key
(`artifact-freshness:lambda-python:sha256:a02e8fe4…`), so the reflex files it as
its own card, and that card does the pull, inspect and re-drive.

Nothing in `vendor/images/` or `args/floci_runtime_images.yaml` was changed by
this card.
