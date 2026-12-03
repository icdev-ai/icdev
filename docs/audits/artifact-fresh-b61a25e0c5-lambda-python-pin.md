# CUI // SP-CTI — `lambda-python` stays on `3.12`; the digest was RE-VENDORED, and this time the content moved (artifact-fresh-b61a25e0c5)

**Decision: keep the tag `public.ecr.aws/lambda/python:3.12` and re-vendor the
digest. AWS rebuilt the image under that tag, and unlike the eleven rebuilds
before it, this one changed what is inside the image.** Measured 2026-12-03
with the same steps as
`docs/audits/artifact-fresh-01bb14635b-lambda-python-pin.md`: pull, inspect,
re-drive floci.

## What the card said

`artifact_freshness` (xrv-pin-01), decided on `digest`:

> the tag floci chooses '3.12' has moved: pinned `sha256:3856536f…`, upstream
> now serves `sha256:ad2f55fe…`

The pin it names (`3856536f…`) is the tree's pin, set by artifact-fresh-01bb14635b.

## What the survey said when this card was picked up

I re-ran the survey when I started this card
(`python -m tools.airgap.artifact_freshness --artifact lambda-python --json`).
It reported `behind` against `sha256:f7d43200…`, created 2026-12-02T15:17Z.
That build is NEWER than the `ad2f55fe…` this card names, which was created
2026-11-24T14:21Z. I vendored the newer digest because a fresh pull of the
tag returns it today.

## Why the tag is kept

The reasoning from artifact-fresh-9daf559a8b still holds. floci builds the
image ref as `lambda/python:<minor of the declared Runtime>`, and every Lambda
this repository's IaC generators emit declares `python3.12`. A newer minor
(3.13, 3.14) is reachable only by a deployment that declares it, and nothing
here does.

## What moved under the tag, measured

Docker is no longer installed on the Windows PC (dev moved to the Omarchy
laptop on 2026-10-19), so these probes ran on the laptop's Docker 29.9.2. I
pulled each image by digest and inspected it with
`docker run --entrypoint /bin/sh`:

| digest | created | `/etc/system-release` | `python3 --version` | rpm set (md5 of sorted `rpm -qa`) | awslambdaric / boto3 |
|---|---|---|---|---|---|
| `3856536f…` (old pin) | 2026-10-15T13:25Z | Amazon Linux 2023.12.20260914 | 3.12.15 | `7102b2dd…` | 4.1.0 / 1.42.97 |
| `ad2f55fe…` (card's upstream) | 2026-11-24T14:21Z | Amazon Linux 2023.12.20261109 | 3.12.16 | `7fb101df…` | 4.2.2 / 1.43.127 |
| `f7d43200…` (new pin) | 2026-12-02T15:17Z | Amazon Linux 2023.12.20261109 | 3.12.16 | `7fb101df…` | 4.2.3 / 1.43.127 |

**This is the first rebuild in this series with a real content change.** The
OS release, the rpm set, the Python patch level, the Lambda runtime interface
client and boto3 all moved. `ad2f55fe…` and `f7d43200…` differ only in
awslambdaric (4.2.2 → 4.2.3) among the probes above. A fresh
`docker pull public.ecr.aws/lambda/python:3.12` resolved to `f7d43200…`.

## Re-driven against floci

After that fresh pull I ran `floci/floci:2.0.1` as a throwaway probe
(`af-b61a25e0c5-probe`, `127.0.0.1:4597`, host docker socket). I did not use
the long-running `icdev-floci` container on the laptop. The client was the
boto3 shipped inside the new image (`--network host`). A
`create_function(Runtime="python3.12")` followed by `invoke` returned 200 with
`sys.version` = `3.12.16 (main, Nov 24 2026, 10:47:37) [GCC 11.5.0 20240719
(Red Hat 11.5.0-5)]`. floci logged `ImageCacheService  Image already present
locally, skipping pull: public.ecr.aws/lambda/python:3.12`, so it ran the
image the new pin names.

## What changed

* `vendor/images/images-floci-runtime.txt` and `args/floci_runtime_images.yaml`
  move the `lambda/python3.12` digest from `sha256:3856536f…` to
  `sha256:f7d432007df1f8c1091c66b21e8ce3983820b1b753ab725b625b292ddfbd1965`.
  The tag is unchanged.
* `icdev/data/args/floci_runtime_images.yaml` stays a byte-exact copy of
  `args/floci_runtime_images.yaml`.

## Residual risk

* **The patch-level change is unreviewed beyond the probe.** Python 3.12.16
  and awslambdaric 4.2.x worked for a trivial handler under floci. Nothing in
  this tree runs a heavier Lambda against the vendored image.
* **This card will come back.** The tag has now rebuilt fourteen times since
  2026-10-02. The fix named in artifact-fresh-c04b654d3d still stands: compare
  image content rather than digest, or stop tracking a mutable tag's digest
  between deliberate re-vendors. This rebuild shows that a content comparison
  would still have fired, and fired correctly. Both options are decisions
  about the reflex and are out of scope here.
* I did not re-run `image_vendor --save --topic floci-runtime`.
* An AI session made this decision. The PR review is the human decision the
  card asks for.

## Cleanup

I stopped and removed the probe container; its function was deleted first.
floci left no runtime container behind. All three pulled digests remain
cached on the laptop, and only `f7d43200…` carries the local `:3.12` tag.
