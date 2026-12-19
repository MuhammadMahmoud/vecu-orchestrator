# vecu-orchestrator: build, package, flash and run the vECU layers

This repo sits beside the four layer repos and ties them together. The layer
repos each know how to build **themselves**. This repo knows how they fit
**together**: which layer needs which, where the built packages are kept, how
they are written ("flashed") onto the virtual board, and how to boot the result
in Docker.

```
                      vecu-orchestrator  (./vorch)
       build / package / cache / upload / flash / run / ps
                                |
   +------------+------------+--+---------+------------+
   |  vecu-sdk  |vecu-bsp-ext|  vecu-vos  |  vecu-p1   |
   |  layer 0   |  layer 1   |  layer 2   |  layer 3   |
   | build-only:| first boot-| vOS        | P1 apps,   |
   | QNX tool-  | able layer:| daemons    | self test  |
   | chain +    | kernel,    |            |            |
   | shared     | drivers,   |            |            |
   | CMake      | launcher   |            |            |
   +------------+------------+------------+------------+
```

**Learning by doing? Follow [docs/ROADMAP.md](docs/ROADMAP.md)**: the stages from setting up WSL to the full vECU, with exercises.

**New here? Read [docs/how-it-works.md](docs/how-it-works.md)** for a guided
tour of every file and command, and [docs/design.md](docs/design.md) for the
design decisions and what is still open.

## The three ways to run it

A *target* is a layer name. A target always brings every layer below it.
`sdk` is build-only: every layer is compiled with its toolchain and CMake
helpers, but nothing of it boots, so `bsp-ext` is the lowest layer you can run.

| You want                                  | Command               | Built with | Layers booted        |
|-------------------------------------------|-----------------------|------------|----------------------|
| Only the BSP extension and its services   | `./vorch run bsp-ext` | sdk        | bsp-ext              |
| vOS with all the layers below it          | `./vorch run vos`     | sdk        | bsp-ext, vos         |
| P1 with all its dependencies (whole vECU) | `./vorch run p1`      | sdk        | bsp-ext, vos, p1     |

## Commands

| Command | What it does |
|---|---|
| `./vorch layers` | List the layers, their versions, id ranges and what each requires |
| `./vorch deps <target>` | Show the layers a target needs, bottom first, and which are already cached |
| `./vorch validate [target]` | Check every `stack.json`, `layer.json` and `processes.json` |
| `./vorch ps <target> [--stack] [--summary] [--order] [--live] [--csv]` | Show the process list: ids, status, dependencies. `--live` reads the running guest |
| `./vorch build <target> [--build-missing] [--deps-only]` | Build the target on top of the **packages** of the layers below it: local cache first, then download. `--build-missing` builds a lower layer from its repo when no package exists |
| `./vorch package <target> [--cache] [--upload REMOTE]` | Pack the target's build output into `dist/<layer>-<version>.vpkg.tar.gz` |
| `./vorch fetch <target>` | Download the packages of every layer below the target into the local cache |
| `./vorch upload <target> [--to REMOTE]` | Upload a package (default: private GitHub Releases in `vecu-packages`) |
| `./vorch remote list \| add <name> <url> [--private] \| rm <name>` | Other places to keep packages: `dir:`, `gh:`, `oci:` (ghcr.io or own registry), `s3://` (S3 or MinIO) |
| `./vorch cache list \| put <file> \| rm <layer>[@ver] \| path` | Manage the local cache in `~/.vecu/cache` |
| `./vorch flash <target>` | Unpack the target's stack into `flash/<target>/` with a partition map |
| `./vorch run <target> [-d] [--port 2222]` | Flash if needed, then boot it in the `vecu-runner` container |
| `./vorch stop <target>` | Stop that container |
| `./vorch images` | Build the `vecu-builder` and `vecu-runner` Docker images |

## One-time setup: the private package repo

Finished layer packages are kept as GitHub Releases in a **private** repo,
`MuhammadMahmoud/vecu-packages` (set in `stack.json` as `default_remote`).

1. Create it on GitHub: name `vecu-packages`, **Private**, no README needed.
   Private because every image package contains QNX binaries, which you may use but not share.
2. In WSL: `sudo apt install gh` then `gh auth login` (GitHub.com, HTTPS, log in with a browser).
   `vorch` calls the `gh` CLI to create releases, attach files and download them, and `gh` needs to be logged in as you to see a private repo.
   No separate token is needed: `gh auth login` stores one for you, with the `repo` scope that covers private releases.
3. Check: `./vorch remote list` shows `default  gh:MuhammadMahmoud/vecu-packages`.

## Quick start (WSL Ubuntu)

```bash
# 1. Clone the five repos side by side (stack.json expects ../vecu-<layer>)
mkdir -p ~/vecu && cd ~/vecu
for r in sdk bsp-ext vos p1 orchestrator; do git clone https://github.com/MuhammadMahmoud/vecu-$r.git; done
cd vecu-orchestrator

# 2. Check the layer files, look at the processes
./vorch validate
./vorch ps p1 --stack --order

# 3. Docker images (no QNX inside them)
./vorch images

# 4. One-time: log the GitHub CLI in (used to upload/download packages)
gh auth login

# 5. Finish a layer = package it with its version, cache it, upload it
./vorch build sdk && ./vorch package sdk --cache --upload
# 6. The next layer imports sdk's package (from the cache, or downloaded if missing)
./vorch build bsp-ext && ./vorch package bsp-ext --cache --upload
./vorch run bsp-ext
```

Needs: Python 3.10+ (no extra packages), Docker Engine in WSL (or Docker
Desktop with WSL integration), and your own QNX SDP 8.0 install (see
`vecu-sdk`). Run the tests with `python3 -m unittest discover -s tests`.

## QNX rule

QNX is not open source. SDP 8.0 is free for non-commercial use, which does not
let you redistribute it. So:

- the Docker images contain **no** QNX file; your SDP is mounted read-only for each build;
- built images and packages **do** contain QNX binaries (`contains_qnx: true`):
  they go only to your local cache and your **private** `vecu-packages` repo;
  `upload` checks with GitHub and refuses a public repo;
- `.gitignore` keeps `out/`, `dist/`, `flash/` and image files out of git.

## Licence

MIT for this repo's own files. QNX and its tools are under QNX's licence.
