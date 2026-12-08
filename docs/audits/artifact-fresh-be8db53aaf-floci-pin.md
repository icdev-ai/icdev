# CUI // SP-CTI — `floci` stays on `2.0.1` past `2.6.0`, the fourth keep, and the gap is now six releases nobody has driven (artifact-fresh-be8db53aaf)

This is the fourth time the `artifact_freshness` reflex has filed against the
emulator itself:

| card | upstream | decision | record |
|---|---|---|---|
| `artifact-fresh-1f206ea0ad` | `2.1.0` (2026-09-15) | keep `2.0.1` | [`artifact-fresh-1f206ea0ad-floci-pin.md`](artifact-fresh-1f206ea0ad-floci-pin.md) |
| `artifact-fresh-145e1b11e9` | `2.2.0` (2026-10-07) | keep `2.0.1` | [`artifact-fresh-145e1b11e9-floci-pin.md`](artifact-fresh-145e1b11e9-floci-pin.md) |
| `artifact-fresh-aacec4a146` | `2.3.0` (2026-10-17) | keep `2.0.1` | [`artifact-fresh-aacec4a146-floci-pin.md`](artifact-fresh-aacec4a146-floci-pin.md) |
| `artifact-fresh-be8db53aaf` | `2.6.0` (2026-11-30) | **keep `2.0.1`** | this file |

The previous record ended: *"Three keeps in a row is also a signal. The useful
next act is the re-measurement card, not a fourth record."* No re-measurement
card was ever opened, so this is the fourth record anyway. It says the same thing
louder. **This card does not open that card for you either.** Driving every
container-backed floci service pulls the full RDS / OpenSearch / MSK / EKS /
EMR runtime set. That is a human's call on a host where Docker is load-bearing,
and an autonomous runner should not start it.

## What the card said

> This tree pins `floci/floci:2.0.1`. Upstream publishes `2.6.0`. Decided on
> `version_tag`.

Re-derived 2026-12-07 (`python -m tools.airgap.artifact_freshness --artifact
floci --json`) and confirmed: `status: behind`, `basis: version_tag`, `newest:
"2.6.0"`, `tags_seen: 584`, `digest_drift: false`. Declared and observed digests
are both
`sha256:4e451c39c7bb88e3cd4f87e8fc0c25d5b47695a51185d521e2241fa00486e8eb`, so
`2.0.1` has not moved under us. The finding is a real version gap.

## What I checked before deciding

These are the GitHub releases on `floci-io/floci` since the last record. None of
the three is marked `BREAKING`.

| release | published | `* ` entries |
|---|---|---|
| `2.4.0` | 2026-10-31 | 514 |
| `2.5.0` | 2026-11-15 | 512 |
| `2.6.0` | 2026-11-30 | 503 |

That adds ~1,500 entries to the ~1,000 the last record already would not cross
blind. Entries that land on surfaces this tree **measured on 2.0.1**, or that
`args/floci_runtime_images.yaml` would have to start covering:

| area | entries (release) | what it touches here |
|---|---|---|
| **elasticache** | `add an explicit shell-less backend path for Redis-compatible images` (2.6.0); `keep requested EngineVersion and AutoMinorVersionUpgrade`, `enforce IAM auth engine version` (2.5.0); `provision ElastiCache replication groups` via CloudFormation (2.6.0) | The `elasticache-valkey` consumer entry was measured on a binary where **EngineVersion is never read** (every request started `valkey/valkey:8`). "Keep requested EngineVersion" may change exactly that. A new backend path for Redis-compatible images joins the 2.2.0 `Engine=redis` change that already contradicts a measured line. |
| **rds** | `serve a DB instance at its own address in its VPC, on its Port`, `serve a DB cluster's instances in its VPC` (2.6.0); `wake PostgreSQL initialization on startup logs`, MySQL/MariaDB snapshot restore, blue/green deployments (2.5.0); automated backups, proxy endpoints (2.4.0) | The container networking and lifecycle behind the `rds-postgres` / `rds-mysql` entries, which pinned `postgres:<EngineVersion>-alpine` / `mysql:<EngineVersion>` by driving `create_db_instance`. Snapshot restore and blue/green both create new DB containers that nobody has observed. |
| **dsql** | `back clusters with an external PostgreSQL server` (2.6.0) | A new PostgreSQL-backed service. The table does not cover it. |
| **eks** | EKS Auto Mode: node pools, NodeClaims, `launch EKS Auto Mode nodes for pods no node can take`, `mirror the cluster's ... ECR hosts to Floci` (2.6.0); `size the k3s node from a configured instance type` (2.5.0) | What an EKS cluster is made of, and what it pulls. The k3s node image row was measured before any of this existed. |
| **lambda** | `resolve python3.15, ruby4.0 and the Java AL2023 runtimes to their base images` (2.6.0); provisioned-concurrency environments (2.4.0) | The runtime-to-base-image map behind the `lambda/python:3.12` entry that has been re-vendored four times. There are new runtime images that the bundle does not hold. |
| **emr / emr-serverless** | Spark, Hive, Pig and hadoop steps in a docker runner mode; Hive metastore; job runs in custom images (2.4.0–2.6.0) | A whole new class of container-creating service with nothing vendored for it |
| **msk** | SCRAM credentials applied in the redpanda cluster (2.4.0) | The MSK/redpanda variant row |
| **ec2** | SUSE and Red Hat images in the image catalog (2.4.0); systemd guests bind `/lib/modules` (2.5.0) | The `describe_images()` AMI catalogue that the `ec2-amazonlinux` entry was measured against. It now has new AMIs → images. |
| **docker / core** | per-service container budgets, a limit on concurrent creates, fail-fast when the daemon is unreachable, a configurable image-pull timeout, `ssh://` Docker hosts (2.4.0–2.6.0) | When and whether containers come up during a measurement window. On a memory-tight host the concurrency limits change what a drive observes. |

Nothing in 2.4.0–2.6.0 reverts the 2.2.0 / 2.3.0 findings: the falsified
`Engine=redis` line, RDS SQL Server, ElastiCache serverless and EKS EC2 nodes.

## The decision

**Keep `floci/floci:2.0.1`.** The reasoning is the same as the last three
records, and every release has made the gap worse. On the target binary:

- at least one measured line of `args/floci_runtime_images.yaml` is expected to
  be false (2.2.0 `#3634`), and the ElastiCache EngineVersion behaviour that
  `elasticache-valkey` relies on may have changed (2.5.0);
- new image classes exist that the air-gap bundle does not hold: RDS SQL
  Server, DSQL-backed PostgreSQL, the python3.15 / ruby4.0 / Java AL2023 Lambda
  bases, EMR runner images, and new EC2 catalogue AMIs;
- nobody has observed the new container-creating paths: ElastiCache serverless,
  EKS EC2 and Auto Mode nodes, RDS snapshot restore and blue/green, EMR docker
  runners.

Moving the tag without driving the emulator would ship a runtime-image table
and an air-gap bundle for a binary this tree does not run. On a disconnected
host, the first `create_db_instance` or `create_cluster` that asks for an image
nobody vendored would fail. That is the failure the card's own body warns about.

Like the previous records, this one did **not** start the drive. It needs
multi-gigabyte pulls of RDS / OpenSearch / MSK / EKS / EMR containers on a host
where Docker is load-bearing for Postgres and the CI runners. A heavy Docker
build on this host has already crashed the engine and restarted Postgres once.
The drive also covers three releases' worth of new services. It is not
chore-sized.

The only file changes are this record and the `note` on the `floci` entry in
`args/pinned_artifacts.yaml`, plus its `icdev/data/` mirrors.
`docker-compose.yml`, `vendor/images/images-floci.txt`,
`args/floci_iac_gate.yaml` and `args/floci_runtime_images.yaml` are untouched,
because nothing here claims a re-measurement happened.

## What would need to happen before this pin moves

Every step in the three earlier records still applies, with `2.6.0` (or newer)
in place of `2.1.0`. This record adds:

1. ElastiCache: drive `create_replication_group` with the default and with
   `EngineVersion=7.1` / `99.99`, and record whether the started image now
   follows EngineVersion. If it does, `elasticache-valkey` changes class from a
   constant to a default.
2. DSQL: create a cluster and record whether it starts a PostgreSQL container,
   and from which image.
3. Lambda: create one function each on `python3.15`, `ruby4.0` and a Java AL2023
   runtime, and record the base images pulled.
4. EKS Auto Mode: create an Auto Mode cluster, schedule a pod that forces a
   node launch, and record every image pulled.
5. EMR / EMR Serverless: decide whether these are in scope for the air-gap
   bundle at all. If they are, drive one step per runner type. If they are not,
   record the exclusion in `args/floci_runtime_images.yaml` with a reason.
6. EC2: re-read `describe_images()` and add a row for each new AMI → image, or
   record why it is not vendored.

**Recommended:** open this as its own card under the `flx` project, with
`airgap` as the natural epic. A human should hold it and run it on a host with
Docker headroom, which is a different host from this one. Then move
`compose:floci`, `vendor/images/images-floci.txt` and the runtime table together
in one reviewed diff.

## Verify

```bash
python -m tools.airgap.artifact_freshness --artifact floci --json
# status: behind, basis: version_tag, newest: "2.6.0", digest_drift: false
```

This keeps reading `behind` until the re-measurement lands or upstream publishes
past `2.6.0`. The reflex's idempotency key is `artifact-freshness:floci:2.6.0`.
A further release gets a new key and a fifth card. Writing a fifth keep record
would not move anything forward. The re-measurement card would.
