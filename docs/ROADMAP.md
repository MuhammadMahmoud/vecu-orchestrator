# Roadmap: build a vECU yourself, layer by layer

This is the path to follow to build the whole vECU **yourself**, learning by
doing. Each stage gives you a working result before you move on, so you always
have something that runs.

```
Stage 0  Set up WSL and the tools                     (your PC)
Stage 1  Layer 0, vecu-sdk: cross-compile for QNX      (build only)
Stage 2  Boot a stock QNX image in QEMU                (learn how QNX boots)
Stage 3  Layer 1, vecu-bsp-ext: your own boot image    (first bootable layer)
Stage 4  The orchestrator: package, cache, flash, run  (vecu-orchestrator)
Stage 5  Layer 2, vecu-vos: middleware daemons         (message passing)
Stage 6  Layer 3, vecu-p1: apps and the self test      (whole vECU)
Stage 7  The full stack, and where to go next
```

Every stage has the same parts:

| Part | What it is for |
|---|---|
| **Goal** | The one thing you have at the end of the stage |
| **Concepts** | What to understand, and why it matters on a real ECU |
| **Do it** | The exact commands |
| **Success looks like** | How you know the stage is done |
| **Exercises** | Code **you** write. Try first, then ask Claude to review |
| **Checkpoint questions** | Answer them in your own words before moving on. If you can't, re-read or ask |
| **Common failures** | What usually goes wrong, and the fix |
| **Ask Claude** | Good things to ask for help with in this stage |

> **How to learn with this roadmap.** Type the commands yourself rather than
> copying whole blocks. Read every file a command touches. Do the exercises
> before looking at an answer. When stuck for more than ~20 minutes, ask
> Claude, and paste the exact command and the full error.

---

## How to work with Claude in this project

- **Ask in the project chat** (or the thread for the stage you are on).
  Claude can read all five repos on GitHub, so you can say "look at
  `vecu-bsp-ext/bsp/launcher/main.c` on my branch `stage3`".
- **For code review:** push your exercise to a branch and ask
  *"review my branch stage3-resmgr, don't fix it, tell me what is wrong and why"*.
  Ask for hints, not answers, when you want to keep learning.
- **For errors:** paste the command, the full output, and what you expected.
  `script -q build.log` records a whole terminal session into a file you can attach.
- **Claude Code in WSL** (`claude` in a repo folder) can run commands on your
  machine with you watching. Use it to debug real QNX builds, which the cloud
  sandbox can't do (no QNX SDP there, and never will be: QNX may not be
  redistributed).
- **Claude cannot:** install QNX for you, see your QNX licence, or create
  GitHub repos. You do those by hand.

Keep a short learning log (`~/vecu/NOTES.md`, not committed): what you did,
what broke, how you fixed it. It becomes your own reference.

---

## Stage 0: Set up WSL and the tools

**Goal:** an Ubuntu (WSL2) shell where `git`, `gh`, `cmake`, `ninja`,
`python3`, `docker` and `qemu-system-aarch64` all work, with the five repos
cloned side by side.

### Concepts

- **WSL2** is a real Linux kernel in a light VM on Windows. QNX's host tools
  run on Linux, and so does Docker Engine. Keep your work in the Linux
  filesystem (`~/vecu`), **not** in `/mnt/c` or `/mnt/d`: file access across
  the Windows boundary is 10 to 50 times slower, and builds feel broken.
- **Host vs target.** Your PC (x86_64 Linux) is the **host**, where you build.
  The vECU (aarch64 QNX) is the **target**, where the code runs. Everything in
  this project is cross-compiled: built on one, run on the other.
- **Why Docker only in the orchestrator:** each layer repo stays a plain
  CMake project you can build anywhere. Docker is just how the orchestrator
  gives everyone the same QEMU and build tools.

### Do it

In Windows PowerShell (once):

```powershell
wsl --install -d Ubuntu-24.04     # skip if you already have Ubuntu in WSL2
wsl --update
wsl -l -v                          # VERSION must say 2
```

In Ubuntu:

```bash
sudo apt update
sudo apt install -y git cmake ninja-build build-essential python3 python3-venv \
                    qemu-system-arm file sshpass gh
git config --global user.name  "Your Name"
git config --global user.email "you@example.com"

# GitHub CLI: needed to push and for private package uploads later
gh auth login                      # GitHub.com, HTTPS, log in with a browser
gh auth status

# Claude Code CLI (optional but useful)
curl -fsSL https://claude.ai/install.sh | bash
claude --version
```

Docker: either install **Docker Desktop** on Windows and turn on
*Settings > Resources > WSL integration* for your Ubuntu, or install Docker
Engine inside Ubuntu from Docker's apt repository
(<https://docs.docker.com/engine/install/ubuntu/>). Then:

```bash
sudo usermod -aG docker $USER      # Engine only; then close and reopen the WSL window
docker run --rm hello-world
```

Clone the repos side by side (the orchestrator expects `../vecu-<layer>`):

```bash
mkdir -p ~/vecu && cd ~/vecu
for r in sdk bsp-ext vos p1 orchestrator; do
  gh repo clone MuhammadMahmoud/vecu-$r
done
ls     # vecu-bsp-ext  vecu-orchestrator  vecu-p1  vecu-sdk  vecu-vos
```

### Success looks like

```bash
cd ~/vecu/vecu-orchestrator
./vorch validate                   # all manifests OK
./vorch ps p1 --stack --order      # the full process list, in start order
python3 -m unittest discover -s tests   # OK
qemu-system-aarch64 --version
docker run --rm hello-world
```

### Exercises

1. Run `./vorch ps p1 --stack --order` and draw the dependency graph on paper,
   from `procnto-smp-instr` (id 0) up to `p1-selftest` (id 303). Which process
   has to be up before `sshd` can start, and why?
2. Read `vorch_lib/processes.py`. Find the function that decides start order.
   What algorithm is it? (Hint: it is a classic graph algorithm.)

### Checkpoint questions

- Why is cloning into `/mnt/d/...` a bad idea?
- What is the difference between the host and the target here?
- What does `gh auth login` store, and which later command needs it?

### Common failures

| Symptom | Fix |
|---|---|
| `docker: permission denied ... docker.sock` | You skipped `usermod -aG docker`, or didn't reopen the WSL window |
| `Cannot connect to the Docker daemon` | Docker Desktop not running, or WSL integration off for this distro |
| `wsl -l -v` shows VERSION 1 | `wsl --set-version Ubuntu-24.04 2` |
| Everything is very slow | Your repos are under `/mnt/c` or `/mnt/d`; move them to `~/vecu` |
| `gh: command not found` on Ubuntu 22.04 | Install gh from GitHub's apt repo: <https://github.com/cli/cli/blob/trunk/docs/install_linux.md> |

### Ask Claude

- "Explain what `wsl --install` actually set up."
- "Walk me through `vorch_lib/processes.py` and how it orders processes."

---

## Stage 1: Layer 0, vecu-sdk: cross-compile for QNX

**Goal:** QNX SDP 8.0 installed in `~/qnx800`, and `./scripts/build.sh
--selftest` printing an `ELF 64-bit ... ARM aarch64` line: you compiled a QNX
program for ARM on your x86 PC.

### Concepts

- **QNX SDP** (Software Development Platform) = host tools (`qcc`, `mkifs`,
  `mkqnx6fsimg`, `gdb`) + the target sysroot (headers and libraries for every
  QNX CPU). `qnxsdp-env.sh` sets `QNX_HOST` (the tools) and `QNX_TARGET`
  (the sysroot).
- **`qcc`** is QNX's compiler driver, a wrapper around GCC. `-Vgcc_ntoaarch64le`
  picks "QNX (nto) on aarch64 little-endian".
- **CMake toolchain file** (`cmake/qnx-aarch64le.cmake`) tells CMake "you are
  cross-compiling: use this compiler, this sysroot, and don't try to run what
  you build". Every layer uses the same file, so every binary is built the
  same way. This is exactly why a real vECU has an SDK layer.
- **Shared CMake helpers** (`cmake/VecuLayer.cmake`): `vecu_add_executable`,
  `vecu_add_library`, `vecu_add_ifs`, `vecu_add_partition`,
  `vecu_export_layer`. One place to change how all layers build.
- **Stage** (`VECU_STAGE`): the folder where lower layers' outputs are
  installed, so an upper layer can `find_package()` them. Layer N only ever
  reads stage, never the source of layer N-1.

### Do it

Licence steps by hand first (see `vecu-sdk/README.md`, "Licence steps"):
myQNX account, non-commercial licence at <https://qnx.com/getqnx>, licence
key, QNX Software Center for Linux Hosts downloaded.

```bash
cd ~/vecu/vecu-sdk
./scripts/01-install-host-deps.sh
./scripts/02-install-qnx-sdp.sh       # asks for myQNX login + key; several GB
./scripts/00-check-host.sh            # every line "ok"
./scripts/build.sh --selftest
```

Look at what you made:

```bash
source ~/qnx800/qnxsdp-env.sh
find out/sdk -type f
file out/build/selftest/stage/aarch64le/bin/vecu-hello
ntoaarch64-readelf -d out/build/selftest/stage/aarch64le/bin/vecu-hello | grep NEEDED
```

### Success looks like

```
vecu-hello: ELF 64-bit LSB executable, ARM aarch64, ... interpreter /usr/lib/ldqnx-64.so.2
```

and `readelf` shows `libvecu-greet.so` in `NEEDED`: the program links your
own shared library.

### Exercises

1. **Your first CMake target.** In `tests/consumer`, add a second program
   `vecu-sysinfo` that prints the host name (`gethostname`) and the number of
   CPUs (`sysconf(_SC_NPROCESSORS_ONLN)`). Use `vecu_add_executable`. Rebuild
   with `--selftest` and check it with `file`.
2. **A static library.** Add `vecu-mathx` as a `STATIC` library with one
   function, and link it into `vecu-sysinfo`. Compare `NEEDED` between the
   two programs. Why does the static one not appear there?
3. **Read the helper.** Open `cmake/VecuLayer.cmake`, read `vecu_add_executable`
   line by line, and write a comment above each line saying what it does.
4. **Write your own helper.** Add `vecu_add_test_program(name SOURCES ...)`
   that does what `vecu_add_executable` does but installs into `bin/tests`.
   Use it in the consumer.

### Checkpoint questions

- What would happen if you built `hello.c` with plain `gcc` instead of `qcc`?
- What do `QNX_HOST` and `QNX_TARGET` point to?
- Why does the sdk layer produce only CMake files, and no binary?
- How does an upper layer find the toolchain file? (Hint: `VECU_STAGE`.)

### Common failures

| Symptom | Fix |
|---|---|
| `qcc: command not found` | `source ~/qnx800/qnxsdp-env.sh` (the scripts do it for you via `lib.sh`) |
| `license check failed` / `no valid license` | The key is not on this machine: run QSC again with `-addLicenseKey`, check `~/.qnx/license` exists |
| QSC installer: `java not found` | Re-run `01-install-host-deps.sh` |
| `CMAKE_C_COMPILER ... is not able to compile a simple test program` | The toolchain file is not used: check `-DCMAKE_TOOLCHAIN_FILE` path |
| Install stops half-way | Disk space: SDP needs several GB free in WSL (`df -h ~`) |

### Ask Claude

- "My self-test fails with this output: ... What is wrong?"
- "Review my `vecu_add_test_program` helper."
- "Explain each line of `qnx-aarch64le.cmake`."

---

## Stage 2: Boot a stock QNX image in QEMU

**Goal:** a QNX 8 shell on QEMU's aarch64 `virt` board, using the image
QNX's own `mkqnximage` generates. You learn how QNX boots **before** you write
your own boot image.

### Concepts

- **The boot chain:** QEMU loads the **IFS** (Image File System) into RAM and
  jumps into its **startup program**. Startup sets up the CPU, memory and
  interrupt controller, writes the **syspage** (a table describing the
  hardware), then starts **procnto** (the microkernel + process manager).
  procnto runs the **boot script** inside the IFS, which starts the first
  drivers.
- **Buildfile:** the text file `mkifs` reads to make an IFS: the bootstrap
  line (startup + kernel), the `[+script]` that runs at boot, and the list
  of files to pack. It is the "recipe" of the boot image.
- **Microkernel:** in QNX the kernel only does scheduling, IPC, timers and
  memory. Drivers, file systems and the network stack are **ordinary
  processes**. If a driver crashes the system keeps running, and you can
  restart it. That is the main reason QNX is used in cars.
- **Resource manager:** a process that owns a path like `/dev/ser1`.
  `open/read/write` on that path become messages to that process.
- **virtio:** QEMU's simple virtual devices (disk, network). The guest needs
  drivers for them: `devb-virtio` for disks, a virtio network driver for
  `io-sock` (QNX 8's network stack).
- **What QEMU gives us:** [qemu-features.md](qemu-features.md) lists every
  QEMU feature the layers use (machine type, CPU, GIC, disks, network,
  console, QMP, debugging, fault injection) with a must-have / nice-to-have /
  skip call, and how QEMU itself is pinned and recorded.

### Do it

Claude already wrote a draft for bsp-ext (a `vecu` wrapper CLI around
`mkqnximage`, board CMake files, the `dev-vecu-hwsim` driver and a
`discover-bsp.sh` script). It is in the project's shared files, not on GitHub
yet: ask Claude to push it to a `draft` branch of `vecu-bsp-ext`, then
`git fetch && git switch draft`. Or use `mkqnximage` directly:

```bash
source ~/qnx800/qnxsdp-env.sh
mkdir -p ~/vecu/stock && cd ~/vecu/stock
mkqnximage --help | less                    # read the options
mkqnximage --type=qemu --arch=aarch64le --hostname=vecu --build
mkqnximage --run                            # serial console; Ctrl-A then x quits
```

In the guest:

```sh
uname -a
pidin                 # every process: notice the drivers are just processes
pidin -p devc-pl011 mem
ls /proc/boot         # what is inside the IFS
slog2info | tail      # the system log
```

From another WSL terminal: `mkqnximage --getip`, then
`ssh qnxuser@<ip>` (password `qnxuser`).

Look at how it was made:

```bash
ls output/build/                 # the generated buildfiles
dumpifs output/ifs.bin | less    # the files inside the IFS
```

### Success looks like

A `#` or `$` prompt in QEMU, `pidin` lists `procnto-smp-instr`,
`devc-pl011` (or similar serial driver), `devb-virtio`, `io-sock`, `sshd`,
and you can ssh in from WSL.

### Exercises

1. In the guest, stop the `random` service with `slay random`, check
   `ls /dev/random`, then start it again by hand (`random -t &`, or the line
   from the boot script). This is a driver restart without rebooting.
2. Find the boot script in the generated buildfile. Add one line that
   `echo`s a message at boot, rebuild the IFS with `mkifs` by hand, and boot
   it. You just changed the boot image.
3. Write down, from the buildfile, the **startup program name**, its options,
   and the **image format** for the `virt` board. You need these exact
   values in Stage 3 (the draft `board.cmake` has placeholders for them).
4. Run `scripts/discover-bsp.sh` from the bsp-ext draft (or read it) and
   compare its findings with yours.

### Checkpoint questions

- What runs first: procnto or startup? What does each one do?
- What is the syspage, and who writes it?
- If `devb-virtio` crashes, what happens to the kernel? To files on the disk?
- Where does `/proc/boot` come from?

### Common failures

| Symptom | Fix |
|---|---|
| QEMU prints nothing | Wrong console: virt's UART is PL011; check the serial driver in the buildfile and `-nographic` |
| Boot takes minutes | Normal: aarch64 on x86 is fully emulated (no KVM for Arm) |
| `mkqnximage --getip` hangs | DHCP not done yet, or network driver missing; check `pidin` for `io-sock` |
| ssh `Permission denied` as root | Expected: stock image refuses root passwords; use `qnxuser`, or the serial console |

### Ask Claude

- "Explain this buildfile line by line." (paste it)
- "What is the difference between `[+script]` and `[virtual=...]`?"
- "Which QNX driver handles the virtio network card in QNX 8?"

---

## Stage 3: Layer 1, vecu-bsp-ext: your own boot image

**Goal:** `vecu-bsp-ext` builds **your own** `boot.ifs` and partition images
with CMake on top of the sdk package, boots in QEMU, starts drivers through
**your launcher** in the order of `processes.json`, and runs your own
simulated hardware driver `dev-vecu-hwsim`.

This is the biggest stage. Split it in four parts and commit after each.

### Concepts

- **BSP (Board Support Package):** everything specific to one board: startup
  program, drivers, buildfile fragments. "BSP extension" = your additions on
  top of the vendor BSP: extra drivers, the launcher, board services,
  partitions, security policy.
- **Minimal boot script, then a launcher.** Production systems keep the IFS
  script tiny (start logging, the console, mount storage, start the
  launcher). The **launcher** then starts everything else from a config,
  respecting dependencies and `waitfor` paths. That gives parallel boot,
  restart policies and a single place to see what is running.
- **Partitions:** QNX6 file system images (`mkqnx6fsimg`), one per layer
  (`system`, `bsp`, `vos`, `apps`). Each layer owns its partition, so you can
  update one layer without rebuilding the rest. The runner attaches each
  as a virtio disk (`/dev/hd0`, `/dev/hd1`, ...).
- **`spawn` types** in `processes.json`: `EXEC` (long-running service),
  `EXEC_EXPECT_EXIT` (one-shot that must exit 0, like `mount`), `NO_EXEC`
  (a marker: nothing to start, just a point others depend on).
- **Resource manager** in detail: `resmgr_attach()` registers a path,
  `dispatch_block()/dispatch_handler()` loop on messages, `iofunc_*` defaults
  handle permissions and the rest.

### Do it

**3a. Repo skeleton and the boot IFS.**

```bash
cd ~/vecu/vecu-bsp-ext
git switch -c stage3
git checkout draft -- bsp                    # the draft from Stage 2, as a starting point
```

Write a top-level `CMakeLists.txt` that does `include(VecuLayer)`,
`vecu_layer(bsp-ext)`, `add_subdirectory(bsp)`, and `vecu_export_layer()`.
Fill the board placeholders in `bsp/board/qemu-virt/board.cmake` with the
values you wrote down in Stage 2, exercise 3. Then build like the
orchestrator will:

```bash
cd ~/vecu/vecu-sdk && cmake -S . -B out/build && cmake --install out/build --prefix out/sdk
mkdir -p ~/vecu/stage/sdk/artifacts && cp -r out/sdk/cmake ~/vecu/stage/sdk/artifacts/

cd ~/vecu/vecu-bsp-ext
source ~/qnx800/qnxsdp-env.sh
cmake -S . -B out/build \
  -DCMAKE_TOOLCHAIN_FILE=$HOME/vecu/stage/sdk/artifacts/cmake/qnx-aarch64le.cmake \
  -DVECU_STAGE=$HOME/vecu/stage
cmake --build out/build && cmake --install out/build --prefix out
dumpifs out/images/boot.ifs
```

Boot it directly with QEMU first (no Docker yet):

```bash
qemu-system-aarch64 -machine virt,gic-version=3 -cpu cortex-a57 -smp 2 -m 1G \
  -nographic -kernel out/images/boot.ifs
```

Before you rely on `gic-version=3` and an unversioned `virt`, read
[What to verify first](qemu-features.md#what-to-verify-first): copy the
`-machine` options from what `mkqnximage --run` generates, and pin a versioned
machine such as `virt-10.2`.

**3b. Storage and partitions.** Add `system.qnx6` and `bsp.qnx6` with
`vecu_add_partition`, attach them with `-drive ... -device virtio-blk-device`,
and mount them from the boot script.

**3c. Your driver: dev-vecu-hwsim** (see exercise 1).

**3d. Your launcher** (see exercise 2), then networking and `sshd` with a
root SSH key baked into the image.

### Success looks like

```sh
# in the guest
pidin | grep -E 'vecu-launcher|dev-vecu-hwsim|sshd'
cat /dev/vecu/hwsim                 # temp_c=46.2 voltage_v=13.85 relay=off
echo relay=on > /dev/vecu/hwsim
cat /dev/vecu/hwsim                 # ... relay=on
```

and from WSL: `ssh -p 2222 root@127.0.0.1` works with your key, no password.

### Exercises

1. **Write your own resource manager.** Without opening the draft `main.c`,
   write `dev-vecu-hwsim` from the QNX docs ("Writing a Resource Manager").
   Register `/dev/vecu/hwsim`, return a status line on `read`, accept
   `relay=on|off` on `write`. Then compare with the draft and ask Claude to
   review the differences. Extra: add a `devctl()` command `VECU_HWSIM_GET_TEMP`
   that returns the temperature as a `float` (binary API vs text API).
2. **Write the launcher** (`vecu-launcher`, C). Version 1: read a simple text
   config (one process per line: id, path, args, deps) and start each one
   with `posix_spawn()` once its deps are up. Version 2: honour `waitfor`
   (poll for the path with `stat()`, timeout 5 s). Version 3: write
   `/var/run/vecu/status.json` with each process's state, so
   `./vorch ps --live` can read it (design question Q2 in `docs/design.md`).
   Generate the launcher config from `processes.json` at build time with a
   small CMake or Python step.
3. **Add a process.** Add `hwsim_selftest` (id 106, `EXEC_EXPECT_EXIT`,
   deps `[104]`) to `layers/bsp-ext/processes.json` in the orchestrator. Run
   `./vorch validate`, then try ids 99 and 250 and read the errors: why are
   they refused?
4. **Restart policy.** Make the launcher restart `dev-vecu-hwsim` if it dies.
   Test with `slay dev-vecu-hwsim` and watch it come back.

### Checkpoint questions

- What is in the boot IFS and what is on the partitions? Why split them?
- Why does the launcher wait on `/dev/hd0` before mounting?
- What exactly happens, message by message, when a program calls
  `read()` on `/dev/vecu/hwsim`?
- Why is `procnto-smp-instr` listed with `NO_EXEC`?

### Common failures

| Symptom | Fix |
|---|---|
| QEMU starts, then silence | Wrong startup program or options for virt; compare with Stage 2's buildfile |
| `Unable to start "xyz" (2)` at boot | errno 2 = file not found: the binary or a `.so` it needs is not in the IFS (`dumpifs`, `ldd`-like check with `readelf -d`) |
| `mount: No such device` | `devb-virtio` not started yet: add a `waitfor /dev/hd0` |
| `resmgr_attach: Operation not permitted` | Needs root or the right ability (`procmgr_ability`); run as root for now |
| Driver works, then `cat` hangs | Your read handler didn't reply (`MsgReply`/return `_RESMGR_NPARTS`) or didn't handle offset/EOF |

### Ask Claude

- "Review my resource manager on branch stage3-resmgr. Hints only."
- "Help me design the launcher's state machine before I code it."
- "My image fails to boot with this console output: ..."
- "Commit the bsp-ext draft from project files to a branch `draft` of vecu-bsp-ext."

---

## Stage 4: The orchestrator: package, cache, flash, run

**Goal:** `./vorch run bsp-ext` boots **your** Stage 3 layer inside the
`vecu-runner` container, from versioned packages in your local cache and your
private `vecu-packages` repo.

### Concepts

- **Package = finished layer.** `bsp-ext-0.1.0.vpkg.tar.gz` holds the
  layer's artifacts, a lock file (which versions of lower layers it was built
  on) and sha256 sums. An upper layer is built against **packages**, never
  against the lower layer's source tree. This is how big teams work: each
  layer is released and consumed like a product.
- **Cache and remote:** `~/.vecu/cache` first, then download from the remote
  (`gh:MuhammadMahmoud/vecu-packages`, private GitHub Releases). Private
  because the packages contain QNX binaries you may use but not share.
- **Flashing** = putting each partition image where the board expects it,
  following a partition map (`flash.json`). On QEMU the "flash chip" is a set
  of disk files.
- **Reproducible environment:** the `vecu-builder` and `vecu-runner` Docker
  images give everyone the same tools; your QNX SDP is mounted read-only.

### Do it

One-time: create the **private** repo `vecu-packages` on GitHub (no README),
and check `gh auth status`.

```bash
cd ~/vecu/vecu-orchestrator
./vorch images                         # build vecu-builder and vecu-runner
./vorch remote list                    # default  gh:MuhammadMahmoud/vecu-packages

./vorch build sdk   && ./vorch package sdk --cache --upload
./vorch build bsp-ext && ./vorch package bsp-ext --cache --upload
./vorch cache list
./vorch flash bsp-ext && cat flash/bsp-ext/flash.json
./vorch run bsp-ext                    # Ctrl-A then x quits
```

Prove the cache and remote work:

```bash
./vorch cache rm bsp-ext
./vorch fetch vos                      # downloads sdk and bsp-ext again
./vorch deps vos                       # both "cached"
```

### Success looks like

`./vorch run bsp-ext` reaches your launcher's prompt, `ssh -p 2222
root@127.0.0.1` works, and `gh release list -R MuhammadMahmoud/vecu-packages`
shows `sdk-0.1.0` and `bsp-ext-0.1.0`.

### Exercises

1. **A local remote.** `./vorch remote add usb dir:/mnt/d/vecu-pkgs`, upload
   to it with `--to usb`, then read `vorch_lib/remote.py` and explain how the
   `dir:` backend differs from `gh:`.
2. **Version bump.** Change bsp-ext to `0.2.0` in `layer.json`, rebuild,
   package. What does `./vorch deps vos` say now that vos still requires
   `0.1.0`? Decide how you want versions to work (design question Q5) and
   write your answer in `docs/design.md`.
3. **Add a command.** Add `./vorch info <layer>` that prints a cached
   package's lock file and sha256 sums. Add a unit test for it in
   `tests/test_vorch.py`.
4. **Move the manifests** (design question Q1): move `layers/bsp-ext/*.json`
   into the `vecu-bsp-ext` repo and make `stack.json` point there.

### Checkpoint questions

- Why does `vos` build against bsp-ext's **package** and not its repo?
- What would go wrong if `vecu-packages` were public?
- What does `snapshot=on` do to the disks, and why is it useful?
- Where do `/dev/hd0`, `/dev/hd1` come from, and why is their order fixed?

### Common failures

| Symptom | Fix |
|---|---|
| `upload refused: repo is public` | That is the QNX rule working. Make `vecu-packages` private |
| `gh: HTTP 404` on upload | Repo doesn't exist yet, or `gh auth login` was for another account |
| Build in Docker: `license check failed` | The licence folder isn't mounted; check the mounts in `vorch_lib/docker.py` |
| `artifact not found: out/images/boot.ifs` | Your bsp-ext install step writes elsewhere; match `artifacts` in `layer.json` |
| Port 2222 already in use | A container is still running: `./vorch stop bsp-ext`, or `--port 2223` |

### Ask Claude

- "Explain what `./vorch build vos` does step by step, with my actual files."
- "Review my `vorch info` command and its test."
- "Docker builds work by hand but not via vorch: here is the output."

---

## Stage 5: Layer 2, vecu-vos: middleware daemons

**Goal:** four vOS daemons on their own `vos` partition, started by your
launcher after `bsp_ready`, talking to each other through **QNX native
message passing**: `vos-brokerd`, `vos-logd`, `vos-paramd`, `vos-sysmond`.
`./vorch run vos` boots bsp-ext + vos.

### Concepts

- **QNX message passing:** `MsgSend()` (client blocks), `MsgReceive()`
  (server waits), `MsgReply()` (server unblocks the client). Synchronous,
  zero-copy where possible, priority inherited. Everything in QNX, including
  `read()`/`write()`, is built on it.
- **Name lookup:** `name_attach()` (server publishes a name under
  `/dev/name/local/`) and `name_open()` (client finds it). No hard-coded ids.
- **Pulses:** small, non-blocking notifications (`MsgSendPulse`). Used for
  events and timers, when the sender must never block.
- **Publish/subscribe broker:** daemons and apps don't know each other, only
  the broker. This is the core idea of most automotive middleware.
- **Health monitoring:** a monitor watches heartbeats and restarts or
  reports failed services. This is where "the system keeps running when a
  process crashes" becomes real.
- **Parameters / persistency:** configuration loaded at boot and published to
  everyone (`vos-paramd` is a one-shot: load, publish, exit).

### Do it

```bash
cd ~/vecu/vecu-vos
git switch -c stage5
# CMakeLists.txt: include(VecuLayer); vecu_layer(vos); find_package(vecu-bsp-ext REQUIRED)
mkdir -p src/brokerd src/logd src/paramd src/sysmond include/vecu
cd ~/vecu/vecu-orchestrator
./vorch build vos            # uses sdk + bsp-ext packages from your cache
./vorch package vos --cache --upload
./vorch run vos
```

### Success looks like

```sh
# in the guest
ls /dev/name/local/          # vos-broker
pidin | grep vos-
slog2info -b vos-logd | tail
slay vos-logd; sleep 2; pidin | grep vos-logd   # sysmond brought it back
```

and on WSL, `./vorch ps vos --stack --live` shows ids 200 to 205 as running
(or exited OK for `vos-paramd`).

### Exercises

1. **Echo server first.** Before the broker, write a 40-line server that
   `name_attach("vos-echo")` and replies with the uppercase of what it got,
   and a client that sends a string. Measure 10,000 round trips with
   `ClockCycles()`. This is your mental model for everything else.
2. **The broker.** Message types `SUBSCRIBE(topic)`, `PUBLISH(topic, data)`.
   Subscribers get a pulse when a topic changes, then fetch the data. Put the
   message structs in `include/vecu/broker.h` and export a small client
   library `libvecu-broker` with `vecu_add_library`, so upper layers just
   call `broker_publish()`.
3. **logd and paramd.** `vos-logd` subscribes to `log/*` and writes to
   `slog2`. `vos-paramd` reads `/vos/etc/params.conf` and publishes each key
   as `param/<key>`.
4. **sysmond.** Each daemon sends a heartbeat pulse every second.
   `vos-sysmond` restarts (through the launcher) any daemon silent for 3 s.
   Test by `slay`.
5. **Bridge to hardware.** A small `vos-hwctrl` that reads `/dev/vecu/hwsim`
   from Stage 3 every 500 ms and publishes `hw/temp`. Add it as id 206 in
   `layers/vos/processes.json`.

### Checkpoint questions

- What state is a client in between `MsgSend()` and the server's
  `MsgReply()`? What if the server never replies?
- Why does the broker notify with a pulse instead of a message?
- What is priority inheritance, and which problem does it solve?
- Why can vos depend on bsp-ext but never on p1?

### Common failures

| Symptom | Fix |
|---|---|
| `name_open: No such file or directory` | The server isn't up yet: add the dependency in `processes.json` / `waitfor /dev/name/local/...` |
| Client blocked forever (`pidin` shows `REPLY`) | The server received but never replied on some code path |
| `find_package(vecu-bsp-ext)` fails | bsp-ext package not in the stage: run `./vorch fetch vos`, check bsp-ext ran `vecu_export_layer()` |
| Daemon works by hand, not at boot | Wrong environment: library path or a missing `/vos` mount in the launcher config |

### Ask Claude

- "Review my broker protocol design before I write it."
- "Explain this `pidin` state column: SEND, RECEIVE, REPLY."
- "My client hangs, here is `pidin -p myclient` output."

---

## Stage 6: Layer 3, vecu-p1: apps and the self test

**Goal:** `./vorch run p1` boots the **whole vECU**: a sensor simulator and a
controller app on the `apps` partition, using the vOS broker, plus
`p1-selftest` that checks every layer from inside the guest, and a Python
test tool on the host that runs it and reports pass or fail.

### Concepts

- **Applications only talk to middleware**, never directly to drivers. That
  keeps apps portable between boards: swap bsp-ext, keep p1.
- **Closed loop:** sensor sim publishes `hw/temp`, controller decides, writes
  `relay=on/off` back through vOS to the hwsim driver. You have a tiny ECU
  function end to end.
- **On-target self test:** a one-shot (`EXEC_EXPECT_EXIT`) that checks the
  stack is healthy and exits 0 or not. The launcher's result is the test
  result.
- **Host test harness:** a script that boots the image, waits for ssh, runs
  checks per layer, and collects logs. The same idea as any HIL/SIL test
  bench, just on QEMU.

### Do it

```bash
cd ~/vecu/vecu-p1
git switch -c stage6
mkdir -p src/sensor-sim src/controller src/selftest tools
cd ~/vecu/vecu-orchestrator
./vorch build p1 && ./vorch package p1 --cache --upload
./vorch run p1 -d
docker logs -f vecu-p1
python3 ../vecu-p1/tools/vecu_test.py --port 2222 --layer all
./vorch stop p1
```

### Success looks like

```
[bsp-ext] launcher up ..................... PASS
[bsp-ext] /dev/vecu/hwsim readable ........ PASS
[vos]     broker reachable ................ PASS
[vos]     sysmond restarts logd ........... PASS
[p1]      controller switches relay ....... PASS
[p1]      p1-selftest exit 0 .............. PASS
6 passed, 0 failed
```

### Exercises

1. **The controller.** Hysteresis: relay on above 48.0 °C, off below 44.0 °C.
   Write it as a pure function first and unit-test it on the **host**
   (plain gcc), then build it for QNX. Why is that split useful?
2. **The self test** (`p1-selftest`, C): check the broker answers, each vOS
   daemon is in `pidin`, `/dev/vecu/hwsim` reads, a publish round-trips.
   Exit code = number of failures.
3. **The host test tool** (`tools/vecu_test.py`, Python stdlib + `ssh`):
   `--layer bsp-ext|vos|p1|all` runs only the checks of that layer and the
   ones below. Save the guest's `slog2info` to `logs/` on failure.
4. **Fault injection.** Add a check that `slay`s `vos-brokerd` and expects
   the controller to recover within 5 s. Make it pass.
5. Add your apps to `layers/p1/processes.json` and look at the full start
   order with `./vorch ps p1 --stack --order`.

### Checkpoint questions

- Why does `p1-controller` never open `/dev/vecu/hwsim` itself?
- What is tested on the host, what on the target, and why both?
- How would you run only the bsp-ext checks on a bsp-ext-only image?

### Common failures

| Symptom | Fix |
|---|---|
| Test tool can't connect | Boot not finished: wait for port 2222 **and** a successful `ssh true`, with a timeout |
| Self test passes alone, fails at boot | It starts before vOS is ready: deps must include `205 vos_ready` |
| Flaky timing failures | Emulated CPU is slow: use timeouts of seconds, not milliseconds, and poll |

### Ask Claude

- "Review my hysteresis function and its tests."
- "Help me structure `vecu_test.py` so each layer's checks are separate."

---

## Stage 7: The full stack, and where to go next

**Goal:** one command rebuilds everything that changed and runs the tests:

```bash
./vorch build p1 --build-missing && ./vorch run p1 -d && \
  python3 ../vecu-p1/tools/vecu_test.py --layer all; ./vorch stop p1
```

and you can explain every step of it.

### Final checkpoint

Explain out loud (or write in your notes), without looking:

1. From power-on to `p1-selftest` exiting 0: every program that runs, in order.
2. What each of the four layers owns, and why the borders are where they are.
3. What happens when you change one line in `vos-logd`: what is rebuilt,
   repackaged, reflashed, and what is not.

### Next topics (pick what interests you)

| Topic | What you would build | What you learn |
|---|---|---|
| **Debugging on target** | Run `pdebug` in the guest, attach `ntoaarch64-gdb` from WSL over a forwarded port | Remote debugging, core dumps (`dumper`) |
| **Tracing** | Capture a boot with `tracelogger`, read it with `traceprinter` | Where boot time goes, scheduling, IPC latency |
| **Boot time** | Measure time to `bsp_ready` and `vos_ready`, then cut it | Parallel start, what really blocks |
| **Security policy** | A `secpol` policy giving each daemon only the abilities it needs | Least privilege on QNX |
| **Scheduling** | Priorities and `SCHED_FIFO` for the controller; CPU load test | Real-time behaviour, priority inversion |
| **CI** | A GitHub Actions workflow running `./vorch validate` and unit tests on every push (no QNX in CI) | What can and can't be tested without the SDP |
| **Second board** | A `qemu-virt-a72` board in bsp-ext with other CPU/memory | How a BSP abstracts the board |
| **CAN / SOME/IP** | A virtual CAN bus between two vECUs, or a SOME/IP-like service over the broker | Vehicle networks |

---

## Progress tracker

Copy this into your notes and tick as you go.

```
[ ] Stage 0  tools work, repos cloned, ./vorch validate OK
[ ] Stage 1  SDP installed, --selftest prints ARM aarch64
[ ]          exercise: vecu-sysinfo + static lib + own CMake helper
[ ] Stage 2  stock QNX boots in QEMU, ssh works
[ ]          exercise: own echo line in boot script; startup values noted
[ ] Stage 3  own boot.ifs boots
[ ]          own dev-vecu-hwsim resource manager
[ ]          own launcher (v1 deps, v2 waitfor, v3 status.json)
[ ]          root ssh key, partitions mounted
[ ] Stage 4  vecu-packages private repo, run bsp-ext via vorch
[ ]          exercise: dir: remote, version bump, vorch info
[ ] Stage 5  echo server, broker + client lib, logd, paramd, sysmond
[ ] Stage 6  controller, selftest, host test tool, fault injection
[ ] Stage 7  final checkpoint answered; one "next topic" done
```
