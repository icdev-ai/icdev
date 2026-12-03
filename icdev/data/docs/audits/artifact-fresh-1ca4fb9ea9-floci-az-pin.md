# CUI // SP-CTI — `floci-az` moves 0.15.0 → 0.18.0 (artifact-fresh-1ca4fb9ea9)

This is the same class as `artifact-fresh-95d11e24a8-floci-az-pin.md`: `floci-az` is the
emulator **container itself**, so no consumer-side knob chooses its tag. ICDEV
names it in three places: `docker-compose.yml`, `tools/cloud/emulator_az.py::IMAGE`
(a test keeps those two equal) and `args/pinned_artifacts.yaml` (another test keeps
it equal to the seam).

## What the card said

> This tree pins `floci/floci-az:0.15.0`. Upstream publishes `0.18.0`.
> Decided on `version_tag`.

## Measured 2026-12-03

The 0.15.0 and 0.18.0 images were pulled and run side by side, plus 0.18.0 again
with `FLOCI_AZ_PARITY=azure`. They ran on the operator's Linux laptop, because this
PC no longer runs Docker. All three were loopback-only, with no docker socket
mounted. The same estate was PUT into each, and this branch's `FlociAzConnector`
read every table it declares from each. Full table: `docs/spikes/flx-az-parity.md` §12.

| | 0.15.0 (pinned) | 0.18.0 (upstream) |
|---|---|---|
| digest | `sha256:530635d6…7974c89` (matches the tree's record) | `sha256:2fd1b14fb921e5039c81cb4faa1ae6d8c2cb4610c32ac1defc5f3cee8a394cfe` |
| `/_floci/health` | `"version":"0.15.0"` | `"version":"0.18.0"` and a `services` map |
| connector, all 9 tables | ok, identical row counts | ok, identical row counts (also under `PARITY=azure`) |
| §1 subscription-scope trap | reproduces | **fixed** (also under `PARITY=azure`) |
| controls / §9 lanes | 404 / 200 | identical |

## Decision: move the pin

Every row the seam reads is identical. Two measured facts changed:

* **`SUBSCRIPTION_SCOPED_LIST_IS_EMPTY` changes True → False.** The trap is fixed
  upstream. The per-RG fan-out stays, because it is correct on every release and
  on real Azure, so connector behaviour does not change.
* **`HEALTH_HAS_SERVICE_MAP` stays False, deliberately.** 0.18.0 added a
  `services` key, but it reports every container-backed service as `running` with
  no docker socket. That is a configuration echo, not liveness, so nothing reads it.

Six providers that were absent in §4 now answer 200. `floci-az` can now pull
`floci/floci-ui:0.9.0` on demand for `/_floci/ui`. Neither is designed against.
The spike's §12 names re-deriving `ARM_RESOURCE_TYPES` and
`DECLARED_UNREACHABLE_SERVICES` as follow-ons. `floci-az` does not pull runtime
images on the seam's read paths, so there is no `args/floci_runtime_images.yaml`
table to re-derive.

## What moved

* `docker-compose.yml`: the image moves `0.15.0` → `0.18.0`, and the digest comment is updated.
* `tools/cloud/emulator_az.py` (+ `icdev/` mirror): `IMAGE_TAG`, `IMAGE_DIGEST`,
  `SUBSCRIPTION_SCOPED_LIST_IS_EMPTY` → False, and comments/docstrings.
* `tools/databridge/connectors/floci_az_connector.py` (+ mirror): the docstring only.
* `tests/cloud/test_floci_az_seam.py`: the trap assertion now pins False, and the
  per-RG structural assertions are unchanged.
* `args/pinned_artifacts.yaml` (+ `icdev/data` copy): `floci-az.pinned` → `"0.18.0"`.
* `tools/manifest/cloud-agnostic-architecture.md` (+ mirror) and
  `docs/spikes/flx-az-parity.md` (+ copy): §12 is appended.
