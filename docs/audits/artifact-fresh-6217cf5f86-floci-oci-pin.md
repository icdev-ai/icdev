# CUI // SP-CTI — `floci-oci` HELD at 0.5.0 against upstream 0.8.0 (artifact-fresh-6217cf5f86)

**Status: pin NOT moved. 0.5.0 is deliberately kept until a live re-measurement.**
This file is the written decision record the card's acceptance criteria ask for.
It is a HOLD, not a closure: `python -m tools.airgap.artifact_freshness --artifact
floci-oci --json` still reports `behind` (newest `0.8.0`) and is expected to.

## What the card said

> This tree pins `floci/floci-oci:0.5.0`. Upstream publishes `0.8.0`.
> Decided on `version_tag`.

## Re-derived 2026-12-08

`python -m tools.airgap.artifact_freshness --artifact floci-oci --json`:
`status: behind`, `basis: version_tag`, `newest: 0.8.0`, observed 0.5.0 digest
`sha256:3cb5af867fb2a4e8b60f8cf6fd0acf4873108f01d481c0aac23c01ca00f935ae`.

Upstream 0.8.0 was published 2026-11-30 with digest
`sha256:1f2905df3e1ee41e7c629006ea3a44be4ca952e853d14e72e5c207423c341619`.
0.6.0 (2026-10-31) and 0.7.0 (2026-11-15) sit in between.

## Why it was not measured

Every previous floci-oci move (`artifact-fresh-3d8a95dede`, `-f2a465a983`,
`-6717a5a069`) was made after DRIVING the old and new containers side by side with
the `docs/spikes/flx-oci-parity.md` probe. No Docker host was reachable for this card.
The Windows PC has no Docker engine (`docker: command not found`), because development
moved to the Omarchy laptop on 2026-10-19. `ssh omarchy` (192.168.1.179:22) timed out
on both 2026-12-07 and 2026-12-08. A digest moved without that run would be a claim
nobody observed, and the card itself forbids that.

## Why 0.5.0 is kept rather than moved on release notes alone

The 0.6.0–0.8.0 release notes change facts that the seam
(`tools/cloud/emulator_oci.py`), `docker-compose.yml` and the parity spike encode:

1. **A networking lane now exists** (VNIC / NSG, regional VNIC OCIDs). Compute and VCN
   were among the 404 controls in spike §11, so those controls may now answer.
2. **There are new container-backed services**: MySQL, PostgreSQL, Container Instances
   sidecars and DNS. Spike §5 says OKE is the ONLY container-backed service, and the
   socket-mount and resource reasoning in `docker-compose.yml` rests on that.
3. **The OKE create/work-request contract changed** (0.7.0 #112). That bears on
   `FABRICATED_ACTIVE_WITH_DOCKER` and `OKE_LIFECYCLE_IS_UNVERIFIED`.
4. **Signature-required auth and session-token auth were added** (0.6.0 #77,
   0.7.0 #119). The notes say health, the control plane and PARs pass through it.
5. **Docker host ports are now picked dynamically and skip in-use ports** (0.6.0 #78).
   That bears on the documented 6443 all-interfaces OKE exposure.
6. **501 MethodNotImplemented now replaces some earlier answers** (0.6.0 #87).

Each of these could change an inventory lane ICDEV reads or a guard it relies on.
That is the case where the previous moves found differences (0.4.2 OKE, 0.5.0
`CREATING`). Keeping 0.5.0 costs nothing that ICDEV uses today, while moving blind
could silently invalidate the seam's fail-closed OKE guard.

## To finish (on a host with Docker)

1. Drive 0.5.0 and 0.8.0 side by side with the spike §11 probe. Run OKE only on a host
   that can carry k3s, because the 2026-10-19 run crashed the engine under memory pressure.
2. Move the pin in all four places: the `docker-compose.yml` image plus its digest
   comment, the `tools/cloud/emulator_oci.py` image literal (and its `icdev/` mirror),
   and `args/pinned_artifacts.yaml` (and its `icdev/data` mirror).
3. Append spike §12 and replace this record's status line with the move decision.
4. Re-run the survey. It should report `current`.
