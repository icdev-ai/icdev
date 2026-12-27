# CUI // SP-CTI — `elasticache-valkey`: the tag stays on `8`, and the digest move goes to a human this time because the ENGINE changed (artifact-fresh-533ea352df)

**Decision: keep the tag `valkey/valkey:8`. Leave the digest pin at
`sha256:640c5e62...` (Valkey 8.1.10) until a human decides whether to vendor
the 8.1.x patch line.** Measured 2026-12-11.

## What the card said

The `artifact_freshness` reflex said the tag `8` had moved off the pinned
`sha256:640c5e62...` to `sha256:834e588e...`.

## The card's target is already stale

A re-run on 2026-12-11 shows the tag has moved AGAIN, five days after the
card's digest was published:

```
$ python -m tools.airgap.artifact_freshness --artifact elasticache-valkey --json
  "status": "behind", "basis": "digest",
  "observed_digest": "sha256:d7fbb828d41b0d6859be1f33d53f65b5f7c3f07a4052e6b83b3b3664d2f147cd"
```

So the survey already reports `behind` against a release NEWER than
`834e588e...`, which is the second branch of this card's acceptance criterion.
If we pinned `834e588e...`, the pin would be behind on the day it landed.

## Tag half: unchanged

`9` is still out of reach. `artifact-fresh-ee3339893b` showed that floci 2.0.1
treats `valkey/valkey:8` as a CONSTANT, and the floci pin has not moved since
(`vendor/images/images-floci.txt` is still
`floci/floci@sha256:4e451c39...`, and nothing has touched it since a4686cff0).
Moving to `9` would leave every ElastiCache path unvendored.

## Digest half: measured from the registry (this host has no docker)

This host has no docker CLI, so I read the amd64 image config of each digest
straight from the Docker Hub registry API (manifest index, then amd64 manifest,
then config blob):

| digest | created | `VALKEY_VERSION` | base (`debian.sh ... trixie @epoch`) |
|---|---|---|---|
| `sha256:640c5e62...` (pinned) | 2026-09-21 | **8.1.10** | `@1789689600` |
| `sha256:834e588e...` (this card) | 2026-12-04 | **8.1.12** | `@1795392000` |
| `sha256:d7fbb828...` (tag today) | 2026-12-09 | **8.1.13** | `@1795392000` |

Both earlier valkey cards (`ee3339893b`, `6ba5fc339e`) moved the digest on
their own authority because the engine stayed the same and only the Debian
base changed. **That reasoning does not apply here.** This is three Valkey
patch releases on a new base, so the vendored server binary would change.
Under the card's own rule ("moving the pin is a supply-chain act ... decide,
then move the pin in a reviewed diff"), that choice belongs to a human. I could
not run the container on this host to confirm `valkey-server --version`.

## Recommendation for the human decision

Move the digest to the one the tag serves when the move is made (today that is
`sha256:d7fbb828...`, Valkey 8.1.13), not to `834e588e...`. Then:

1. Run `docker pull valkey/valkey:8` and `docker run --rm valkey/valkey@<digest> valkey-server --version`
   on a host with docker, to confirm the engine version.
2. Update the `valkey/valkey@` line and its comment in
   `vendor/images/images-floci-runtime.txt`.
3. Update the `valkey/valkey:8` row (`digest:` and note) in
   `args/floci_runtime_images.yaml` so `tests/cloud/test_floci_runtime_images.py` still agrees.
4. Update the re-measured/stale pair in
   `tests/airgap/test_artifact_freshness.py::test_the_valkey_digest_is_the_one_re_measured_after_the_tag_moved`.
5. Run `python -m tools.airgap.artifact_freshness --artifact elasticache-valkey --json`
   again. It should report `current`.

## Residual risk

* Until that move happens, the vendored ElastiCache image is Valkey 8.1.10,
  three patch releases behind what floci would pull live.
* The reflex keys idempotency on the upstream digest, so the `d7fbb828...`
  move will get its own card. That card should carry out the recommendation
  above instead of filing again.

## Reproducing

```bash
python -m tools.airgap.artifact_freshness --artifact elasticache-valkey --json
```
