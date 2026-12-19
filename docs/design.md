# Design: vecu-orchestrator

Status: first draft, 19 Dec 2026. Skeleton built and tested without QNX or
Docker; the real layer builds come with steps 2 to 4.

## Goal

One tool that, for any layer of the vECU:

1. builds it **with everything it depends on** (bsp-ext alone, vos with all below, p1 with all);
2. describes its dependencies in a manifest that holds **only** dependencies and metadata;
3. turns a build into a **package** that is either kept in a **local cache** in WSL or **uploaded**;
4. lists every **process** it adds, with ids, status and dependencies, in one JSON file;
5. **flashes** the images and **runs** them in Docker.

## Decisions

| # | Decision | Why |
|---|---|---|
| D1 | A target is one layer name and always means "this layer + all it requires" | One rule covers all three run options, and a layer can never be run without what it boots on |
| D2 | Layers form a chain: `sdk <- bsp-ext <- vos <- p1`, declared in each `layer.json` under `requires` | Mirrors the real stack; the tool resolves the order with a topological sort, so adding a side layer later works too |
| D2b | Two kinds of layer. `sdk` is `kind: toolchain`: the QNX CMake toolchain file and the shared CMake helpers every layer builds with. It is built and packaged, never flashed or run. `bsp-ext`, `vos`, `p1` are `kind: image` | Your call (19 Dec): the SDK layer is the build framework, the BSP layer holds startup, kernel, drivers and services. So the first thing that boots is bsp-ext |
| D2c | Every image layer builds the same way: `cmake -S . -B out/build -DCMAKE_TOOLCHAIN_FILE=${VECU_STAGE}/sdk/artifacts/cmake/qnx-aarch64le.cmake`, then `--build`, then `--install --prefix out` | One build system for all layers; the orchestrator only needs to know "run these three commands" |
| D3 | `layer.json` = dependencies-only manifest (no code, no binaries) | Same idea as a Conan recipe's `requires` or a `package.json`: you can read what a layer needs without building it |
| D4 | Package = `<layer>-<version>.vpkg.tar.gz` with `vpkg.json` (lock + sha256), `layer.json`, `processes.json`, `artifacts/` | Plain tar: open it with `tar tzf`. The lock records the exact lower versions it was built against; sha256 catches a corrupt copy |
| D5 | Local cache at `~/.vecu/cache/<layer>/<version>/` on the WSL Linux filesystem | Rebuilding everything under emulation is slow. `/mnt/c` and `/mnt/d` go through a slow bridge, so the cache stays in `~` |
| D5b | A lower layer is always imported as a finished, versioned package: local cache first, then download from the remotes, and only with `--build-missing` built from its repo | Your call (19 Dec): finishing a layer means packaging it with a version; upper layers import that package. Same model as Conan's `install` with `--build=missing` |
| D6 | Remotes are pluggable backends (one small class each): `gh:` GitHub Releases, `oci:` OCI registry (ghcr.io or self-hosted, via `oras`), `s3://` S3 or MinIO (via `aws`), `dir:` a folder. Default: private GitHub Releases in `MuhammadMahmoud/vecu-packages` | Your pick (19 Dec). Free and needs no server. Upload refuses any remote not known to be private when `contains_qnx` is true |
| D6b | Docker lives only in this repo; layer repos have no Dockerfile | Your call (19 Dec): one place for the build and run environment |
| D7 | Process ids are unique across the stack: each image layer owns an id range (bsp-ext 0-199, vos 200-299, p1 300-399; sdk has none) | A dependency is then a plain integer, like the launcher ids in the tracker, and you can tell an id's layer at a glance |
| D8 | A dependency may point to the same layer or a lower one, never higher | Otherwise "run bsp-ext only" would wait forever for a vos process |
| D9 | `processes.json` fields follow the tracker sheet's columns (table below); `vorch ps --summary` prints its two count tables; `--csv` uses its headings | You keep working the same way, and can paste a run straight into a sheet |
| D10 | Two Docker images, neither with QNX: `vecu-builder` (SDP mounted read-only per build) and `vecu-runner` (QEMU, flash set mounted read-only) | Same tools for every build; QNX never ends up in an image layer you might push |
| D11 | Flash = unpack packages bottom first into `flash/<target>/` + `flash.json` partition map; a higher layer's partition replaces a lower one's | bsp-ext provides the boot IFS; a higher layer can still ship its own (e.g. a test build of p1 with an extra boot script) |
| D12 | Runner boots with `-kernel <boot IFS>`, one virtio-blk disk per other partition in a fixed order, `snapshot=on`, user-mode networking with ssh on host port 2222 | No bridge or systemd needed inside a container; every boot starts from the flashed state |
| D13 | Python 3 standard library only, one CLI `./vorch` | JSON, graphs and tar files are clumsy in bash; no `pip install` keeps setup at zero |
| D14 | For now the four `layer.json` / `processes.json` files live here under `layers/` | The three upper repos are stubs. Each moves into its own repo when that layer is built (see Q1) |

## Process JSON vs the tracker sheet

| Sheet column | JSON key | Values |
|---|---|---|
| ID | `id` | integer inside the layer's `id_range` |
| Name | `name` | binary or marker name |
| (ECU) spawn | `spawn` | `EXEC`, `EXEC_EXPECT_EXIT`, `NO_EXEC` |
| Planned action | `plan` | free text |
| Phase | `phase` | `"<n> <name>"`, e.g. `"4 Boot to launcher"` |
| Status | `status` | Not started, In progress, Done, Blocked, Ask architect |
| Category (latest run) | `result` | Not run yet, Running (resident service), Done: one-shot (executed and exited), Done: storage chain, Done: network chain, Done: NO_EXEC (by design), Done: NO_EXEC on vECU (HW not modelled), Finished, then exited, In progress, Failed |
| State / exit | `state` | running, exit 0, NO_EXEC... |
| Evidence (log) | `evidence` | free text |
| Root cause | `root_cause` | free text |
| Fix reference (commit) | `fix_ref` | free text |
| (launcher fields) | `deps`, `waitfor`, `user`, `args`, `type` | ids, paths, user name, argv, process or marker |

The columns that compared one board with another were left out: in this
project there is one board. Add them back as extra keys if you want them (Q3).

## Flows

**Build vos** (`./vorch build vos`): resolve `sdk -> bsp-ext -> vos`. For sdk
and bsp-ext, use the cached package if the exact version is there, else build
it in `vecu-builder`, package it and cache it. Unpack each into
`out/stage/vos/<layer>/` and mount that read-only into vos's build as
`$VECU_STAGE`. The vos build then finds the toolchain and CMake helpers in
`$VECU_STAGE/sdk/` and the BSP's headers and libraries in `$VECU_STAGE/bsp-ext/`.
Then build vos.

**Run vos** (`./vorch run vos -d`): flash `bsp-ext, vos` from the cache (sdk is skipped: build-only)
into `flash/vos/`, start `vecu-runner` named `vecu-vos` with `flash/vos`
mounted at `/flash`. `./vorch ps vos --stack --live` then reads `pidin` over
ssh and fills the latest-run columns.

## Contract for a layer repo

vecu-sdk (toolchain) must provide, in its package's `artifacts/cmake/` folder:
- `qnx-aarch64le.cmake`, the CMake toolchain file (sets qcc and the QNX sysroot from `QNX_SDP_DIR`);
- the shared helpers (e.g. `VecuLayer.cmake` with `vecu_add_executable`, `vecu_add_library`, `vecu_add_ifs`, `vecu_add_partition`) found with `find_package` from `${VECU_STAGE}`.

An image layer repo must provide:
- a build command (`build.cmd`), run from its root, that writes the files listed under `artifacts`;
- if it needs lower layers' files, it reads them from `$VECU_STAGE/<layer>/artifacts/...`;
- on target, a launcher config generated from `processes.json` (bsp-ext's launcher does that in step 2).

## Answered (19 Dec)

- "Dependencies-only package": each finished layer is packaged with its version; an upper layer imports it from the cache, or downloads it (D5b).
- Uploads: private GitHub Releases, backend kept pluggable (D6).
- Docker: only in this repo (D6b).

## Open questions

- **Q1. Where do manifests live?** Recommended: each layer repo owns its own
  `layer.json` and `processes.json`, and `stack.json` here only says where the
  repos are. They are here for now because three repos are stubs.
- **Q2. Who reports live status?** `pidin` over ssh sees resident services but
  not one-shots that already exited. Better: bsp-ext's launcher writes a status
  file (`/var/run/vecu/status.json`) in this same schema, and `ps --live` reads it.
- **Q3. Extra sheet columns.** Keep only the generic columns, or add the
  board-comparison and fallback-note columns as optional keys?
- **Q4. One disk or several?** Here bsp-ext, vos and p1 each ship their own
  partition image and the runner attaches them as separate virtio disks.
  The alternative is one disk image with a partition table. Separate disks are
  simpler to learn and let you swap one layer's partition alone; one disk is
  closer to real flash.
- **Q5. Versioning.** Exact versions and `>=` for now. Bump by hand in
  `layer.json`, or derive from git tags?

## To verify on your machine

- The artifact paths in `layers/*/layer.json` once vecu-sdk and vecu-bsp-ext are rewritten for CMake.
- The QEMU options in `docker/runner-entrypoint.py` against what `mkqnximage --run` uses.
- That the QNX licence check works with the licence folder mounted read-only.
- Docker could not be tested in the cloud sandbox; `./vorch images` is untested.
