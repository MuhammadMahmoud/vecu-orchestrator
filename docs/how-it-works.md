# How vecu-orchestrator works

This page walks through every file and command, and says **why** each one
exists. Read it top to bottom once; after that, use it as a reference.

## 1. The problem it solves

The vECU is four layers, each in its own repo:

| Layer | Repo | Kind | What it gives the layers above |
|---|---|---|---|
| 0 | vecu-sdk | toolchain (build-only) | the QNX compiler setup for CMake and shared CMake helpers |
| 1 | vecu-bsp-ext | image | the boot image (startup, kernel, drivers), the launcher, board services |
| 2 | vecu-vos | image | middleware daemons (broker, logging, health monitor, parameters) |
| 3 | vecu-p1 | image | the applications and the on-target self test |

Each repo can build itself. What none of them knows is the **whole picture**:
that vos needs bsp-ext which needs sdk; that a bsp-ext you built yesterday
does not need building again; which files go on which partition of the board;
how to boot only bsp-ext, or everything. That is this repo's job. In a
production team this is the role of the integration or "system" repo plus the
package manager.

## 2. The files

```
vecu-orchestrator/
├── vorch                       the command line (Python 3, no extra packages)
├── vorch_lib/                  the code behind it, one file per idea
│   ├── cli.py                  turns "./vorch build vos" into calls below
│   ├── config.py               every path, each overridable by an env variable
│   ├── manifest.py             reads stack.json + layer.json, resolves dependencies
│   ├── processes.py            reads processes.json, validates, prints tables/CSV
│   ├── package.py              creates and unpacks .vpkg.tar.gz packages
│   ├── cache.py                the local cache in ~/.vecu/cache
│   ├── remote.py               remotes: GitHub Releases, OCI, S3, folder (pluggable)
│   ├── flash.py                lays out the partitions the board boots from
│   └── docker.py               runs builds and the vECU in containers
├── stack.json                  which layers exist, where their repos are cloned
├── layers/<layer>/layer.json   each layer's dependencies-only manifest
├── layers/<layer>/processes.json  each image layer's processes (ids, status, deps)
├── schemas/*.schema.json       formal JSON Schemas of those files (editor help)
├── docker/                     the two Docker images: builder and runner
└── tests/test_vorch.py         end-to-end test with fake layers (no QNX needed)

~/.vecu/cache/                  your local package cache (outside the repo)
~/.vecu/remotes.json            your extra remotes, if any
```

## 3. `stack.json`: the list of layers

```json
"bsp-ext": { "manifest": "layers/bsp-ext/layer.json", "repo_dir": "../vecu-bsp-ext", "git": "..." }
```

- `manifest`: where that layer's `layer.json` is.
- `repo_dir`: where you cloned the layer repo. `../vecu-bsp-ext` means "next to this repo", so clone all five side by side.
- `git`: where to clone it from (documentation for now).

Why separate from `layer.json`: a layer should not know where it is checked out
on your disk. That is a fact about **your machine**, so it lives here.

## 4. `layer.json`: the dependencies-only manifest

```json
{
  "schema": "vecu-layer/1",
  "name": "vos", "version": "0.1.0", "kind": "image",
  "requires": [ { "layer": "bsp-ext", "version": "0.1.0" } ],
  "host_tools": ["cmake", "qcc", "mkqnx6fsimg"],
  "contains_qnx": true,
  "build": { "cmd": [ ["cmake","-S",".","-B","out/build","-DCMAKE_TOOLCHAIN_FILE=${VECU_STAGE}/sdk/artifacts/cmake/qnx-aarch64le.cmake", "..."],
                      ["cmake","--build","out/build"],
                      ["cmake","--install","out/build","--prefix","out"] ] },
  "artifacts": [ { "name": "vos-fs", "path": "out/images/vos.qnx6", "partition": "vos" } ],
  "processes": "processes.json",
  "id_range": [200, 299]
}
```

It holds **no code and no binaries**: just what the layer needs and what it
produces. That is the same idea as the `requires` part of a Conan recipe.

- `schema`: a version tag for the file format. If the format ever changes, the tool can tell old files from new.
- `kind`: `toolchain` (sdk: used to build, never booted) or `image` (produces something that boots).
- `requires`: the layers directly below. You only list the **direct** ones: vos lists bsp-ext, not sdk, because the tool follows the chain itself.
- `version` in requires: `"0.1.0"` exact, `">=0.1.0"` at least, `"*"` any. A real package manager has richer ranges; this is enough to learn the idea.
- `contains_qnx`: does the build output contain QNX binaries? It decides where a package may be uploaded (section 8).
- `build.cmd`: the commands that build the layer, run from the repo root. `${VECU_STAGE}` is replaced with the folder that holds the unpacked lower layers (section 6).
- `artifacts`: the files the build leaves behind that go into the package. `partition` says where each one is "flashed" (section 9).
- `id_range`: which process ids this layer may use (section 5).

## 5. `processes.json`: every process of a layer

This follows the launcher status sheet you already work with. Each entry is
one row:

| Key | Sheet column | Meaning |
|---|---|---|
| `id` | ID | The launcher id. Unique in the whole stack, inside the layer's `id_range` |
| `name` | Name | Binary name, or marker name |
| `type` | | `process` (the launcher starts it) or `marker` (a named point in the boot, such as "bsp_ready", that others can wait for) |
| `spawn` | spawn | `EXEC` = start it and it keeps running; `EXEC_EXPECT_EXIT` = one-shot that must exit 0; `NO_EXEC` = listed but not started |
| `deps` | | Ids that must be running (or finished, for one-shots) before this one starts |
| `waitfor` | | Paths, like `/dev/hd1`, that must exist before it starts. That is how QNX launchers wait for a driver to be ready |
| `user`, `args` | | Who it runs as, its arguments |
| `phase` | Phase | Bring-up stage, `"<n> <name>"` so it sorts |
| `plan` | Planned action | What you intend to do with it |
| `status` | Status | Your work tracking: Not started, In progress, Done, Blocked, Ask architect |
| `result` | Category (latest run) | What happened on the last boot |
| `state` | State / exit | `running`, `exit 0`, `NO_EXEC`... |
| `evidence`, `root_cause`, `fix_ref` | Evidence, Root cause, Fix reference | Free text |

Only `id`, `name`, `spawn` and `phase` are required; the tool fills the rest
with defaults, so a new entry is one short line.

**Why id ranges** (bsp-ext 0-199, vos 200-299, p1 300-399): a dependency is a
plain number, as in the launcher, and you can tell from the number which
layer it belongs to. Two layers can never pick the same id by accident.

**The one rule `validate` is strict about:** a process may depend on the same
layer or a **lower** one, never a higher one. If a bsp-ext service waited for
a vos daemon, "run bsp-ext only" would hang forever. The tool also rejects
dependency cycles (A waits for B waits for A) and unknown ids.

Try it:

```bash
./vorch ps bsp-ext                  # the BSP extension's entries
./vorch ps p1 --stack --order       # every entry of the whole vECU, in start order
./vorch ps p1 --stack --summary     # the two count tables, as at the top of the sheet
./vorch ps vos --stack --csv > vos.csv   # paste into a spreadsheet
```

`--order` sorts so that every entry comes after what it depends on. That is
the order a launcher starts things in (a *topological sort*).

`--live` (once the vECU runs) logs into the guest over ssh, runs `pidin`, and
fills `result` and `state`: running services are "Running", missing `EXEC`
services are "Failed". One-shots that already exited cannot be seen in
`pidin`; the launcher in bsp-ext will write a status file for those later.

## 6. Building: `./vorch build <target>`

A **target** is a layer name, and it always means "this layer and everything
it requires". The tool works out the order with `manifest.resolve()`:

```
./vorch deps p1
sdk@0.1.0 -> bsp-ext@0.1.0 -> vos@0.1.0 -> p1@0.1.0
```

The idea: when you **finish** work on a layer, you package it with its
version (`./vorch package bsp-ext --cache --upload`). From then on, layers
above it never rebuild it: they **import the package**. For each lower layer,
bottom first:

1. **In the local cache** at exactly that version? Unpack it into `out/stage/<target>/<layer>/`. Done.
2. **Not cached?** Ask each remote in turn (by default your private GitHub Releases). Found: download it, put it in the cache, unpack it. Next time step 1 applies.
3. **Nowhere?** Stop with an error that says how to package it. Or, with `--build-missing`, build it from its repo, package it and cache it.

The **target itself** is always built from its repo: that is what you asked for.

The **stage** folder is how layers see each other's output. It is mounted
into the build as `$VECU_STAGE`. The vos build finds the toolchain file in
`$VECU_STAGE/sdk/artifacts/cmake/` and bsp-ext's headers and libraries in
`$VECU_STAGE/bsp-ext/artifacts/`. It never reaches into another repo's folder.

Options:
- `--build-missing`: build a lower layer from source when no package of it exists (first time through the stack).
- `--from <remote>`: look on this remote before the configured ones.
- `--deps-only`: prepare the lower layers in the stage and stop. Good for setting up an IDE.
- `--no-docker`: run the build commands in your own WSL shell instead of the container. Faster to debug.

**Where the build runs.** By default in the `vecu-builder` container
(`docker/builder.Dockerfile`):

```
docker run --rm --user <you>
   -v ../vecu-vos:/work/vos              the layer repo (read-write: the build writes out/)
   -v out/stage/vos:/work/stage:ro       the lower layers (read-only)
   -v ~/qnx800:/opt/qnx800:ro            YOUR QNX SDP (read-only)
   -v ~/.qnx:/home/vecu/.qnx:ro          YOUR QNX licence (read-only)
   vecu-builder:local  cmake ...
```

- `--user`: the files the build writes belong to you, not root.
- `:ro`: the build cannot change your SDP or the lower layers.
- The SDP is **mounted, not copied**: the image has no QNX file in it, so it is safe to keep, share or push. The entrypoint script sources `qnxsdp-env.sh` so `qcc` and `mkifs` are on `PATH`.

## 7. Packaging and the local cache

`./vorch package vos` packs what the build produced into
`dist/vos-0.1.0.vpkg.tar.gz`. Look inside with `tar tzf`:

```
vpkg.json                      name, version, kind, build time, git commit,
                               "lock" (exact versions it was built against),
                               sha256 of every artifact
layer.json                     the manifest it was built from
processes.json                 its processes
artifacts/vos-fs/vos.qnx6      the build output
```

- The **lock** answers "which bsp-ext was this vos built on?" months later.
- The **sha256** sums are checked on unpack, so a corrupt copy is caught before it boots.

`--cache` also copies it to `~/.vecu/cache/vos/0.1.0/`. Commands:

```bash
./vorch cache list          # what is cached, sizes, locks
./vorch cache rm vos@0.1.0  # drop one version (or "rm vos" for all)
./vorch cache path          # where it is
```

**Why the cache is in `~` and not on D:.** Your WSL home is on Linux's own
filesystem. `/mnt/c` and `/mnt/d` are Windows drives reached through a bridge
that is many times slower for many small reads. Keep builds and the cache on
the Linux side. Override with `VECU_CACHE=...` if you must.

## 8. Remotes: uploading and downloading, and the QNX rule

A **remote** is a place packages are kept outside your machine. The default
is in `stack.json`:

```json
"default_remote": "gh:MuhammadMahmoud/vecu-packages"
```

That is **GitHub Releases** of a private repo. For each package, `vorch`
creates a release tagged `<layer>-v<version>` (e.g. `bsp-ext-v0.1.0`) and
attaches the `.vpkg.tar.gz` to it, using the GitHub CLI `gh`. Releases are made
for exactly this: versioned files attached to a repo, free, no server to run.

```bash
./vorch package bsp-ext --cache --upload   # finish a layer: package, cache, upload
./vorch fetch p1                           # get every layer below p1 into the cache
./vorch remote list                        # where vorch looks
```

**Pluggable backends.** Each kind of remote is one small class in
`vorch_lib/remote.py` with two methods, `upload()` and `download()`. The URL's
prefix picks the class:

| URL | Backend | When it is a good fit |
|---|---|---|
| `gh:owner/repo` | GitHub Releases (`gh` CLI) | Default. Free, private, nothing to host |
| `oci:ghcr.io/owner/vecu` | OCI registry (`oras` CLI) | Packages stored like container images: GitHub Packages, or your own registry (`registry:2`, Zot, Harbor) |
| `s3://bucket/prefix` | S3 object storage (`aws` CLI) | AWS S3, or MinIO running on your own machine (`--endpoint http://localhost:9000`) |
| `dir:/mnt/d/vecu-packages` | A folder | D: drive, USB disk, NAS. Offline backup |

Add one with `./vorch remote add <name> <url> [--private]`. Your own remotes
live in `~/.vecu/remotes.json` (per machine) and, once you have any, replace
the default. Adding a new kind means writing one class with those two methods.

**The QNX rule.** Your images contain QNX binaries (kernel, libc, drivers).
The free non-commercial licence lets you use them, not hand them out. So when
a package has `contains_qnx: true`, upload goes only to a remote that is known
to be private:
- `gh:`: vorch asks GitHub whether the repo is private, and refuses a public one;
- `dir:`: your own disk, always allowed;
- `oci:` and `s3:`: vorch cannot ask, so you state it with `--private` when adding the remote.

The sdk package (CMake files only) has `contains_qnx: false` and may go anywhere.

## 9. Flashing: `./vorch flash <target>`

On a real ECU, "flashing" writes each image to its partition on the flash
chip. Our board is QEMU, whose "flash chip" is a set of disk image files. So
flashing here means:

1. Take each image layer of the target from the cache (sdk is skipped: build-only).
2. Unpack it into `flash/<target>/<layer>/`.
3. Write `flash/<target>/flash.json`, the **partition map**:

```json
"partitions": [
  { "partition": "boot",   "layer": "bsp-ext", "file": "bsp-ext/artifacts/boot-ifs/boot.ifs" },
  { "partition": "apps",   "layer": "p1",      "file": "p1/artifacts/apps-fs/apps.qnx6" },
  { "partition": "bsp",    "layer": "bsp-ext", "file": "..." },
  { "partition": "system", "layer": "bsp-ext", "file": "..." },
  { "partition": "vos",    "layer": "vos",     "file": "..." }
]
```

Layers are applied bottom first, so if two layers ship the same partition,
the higher one wins. `boot` always comes first; the rest are sorted by name,
so `/dev/hd0`, `/dev/hd1`... always point at the same partition whatever the
target. Flashing `bsp-ext` alone gives only `boot`, `bsp` and `system`; the
vos and apps partitions are simply not there, which is exactly "run the BSP
extension only".

## 10. Running: `./vorch run <target>`

```bash
./vorch run bsp-ext          # console in this terminal (Ctrl-A x quits QEMU)
./vorch run p1 -d            # in the background, container "vecu-p1"
docker logs -f vecu-p1       # its serial console
ssh -p 2222 qnxuser@127.0.0.1
./vorch ps p1 --stack --live
./vorch stop p1
```

`vecu-runner` (`docker/runner.Dockerfile`) holds QEMU and
`runner-entrypoint.py`, which reads `flash.json` and starts:

```
qemu-system-aarch64 -machine virt,gic-version=3 -cpu cortex-a57 -smp 2 -m 1G -nographic
  -kernel /flash/bsp-ext/.../boot.ifs               the boot IFS, loaded straight into RAM
  -drive file=...,if=none,id=hd0,snapshot=on        one virtio disk per other partition
  -device virtio-blk-device,drive=hd0
  -netdev user,hostfwd=tcp:0.0.0.0:2222-:22         guest ssh -> container port 2222
  -device virtio-net-device,netdev=net0
```

- `-kernel`: on the `virt` board QEMU itself plays the boot loader and jumps into the IFS's startup program.
- `snapshot=on`: the guest's writes go to a throwaway overlay. Every boot starts from the flashed state, and `/flash` is mounted read-only anyway.
- `-netdev user`: QEMU's built-in NAT. No bridge, no systemd, nothing to set up inside a container. The port forward makes the guest's ssh reachable from WSL on port 2222 (only on 127.0.0.1).
- Different ports (`--port 2223`) let two stacks run side by side.

The aarch64 guest is **emulated** (no KVM for Arm on an x86 PC), so expect a
boot of a minute or two.

## 11. Tests

```bash
python3 -m unittest discover -s tests
```

The test builds a throwaway stack of fake layers (a toolchain and two image
layers whose "build" writes small files) and checks: dependency order, building
on top of cached packages, downloading a package from a remote when it is not
cached, failing when a dependency has no package, refusing to upload a QNX
package to a remote not known to be private, flashing with the override rule,
that a toolchain layer cannot be flashed, and that `validate` rejects a
dependency on a higher layer. It needs neither QNX nor Docker.
