"""Boot the flash set in /flash with QEMU. Runs as the vecu-runner entrypoint.

Reads /flash/flash.json (written by `vorch flash`) and turns it into a QEMU command:
  - the 'boot' partition is the IFS, loaded straight into RAM with -kernel
    (on the virt board QEMU plays the boot loader);
  - every other partition becomes a virtio-blk disk, in flash.json order, so the
    guest always sees them as the same /dev/hd0, /dev/hd1, ...;
  - snapshot=on: guest writes go to a temporary overlay that is thrown away when
    QEMU exits, so /flash stays exactly as flashed (it is mounted read-only anyway);
  - user-mode networking (no bridge needed in a container) with guest port 22
    forwarded to container port 2222, which `docker run -p` forwards to your host.

Extra QEMU options can be passed in VECU_QEMU_EXTRA. Memory and cores: VECU_RAM, VECU_SMP.
TO VERIFY against what `mkqnximage --run` generates (see `./vecu inspect` in vecu-sdk):
machine options, CPU model and whether the IFS goes in -kernel or -bios.
"""
import json
import os
import shlex
import sys

FLASH = "/flash"
fmap = json.load(open(f"{FLASH}/flash.json"))
fmt = lambda f: {"vmdk": "vmdk", "qcow2": "qcow2"}.get(f.rsplit(".", 1)[-1], "raw")

cmd = ["qemu-system-aarch64", "-machine", "virt,gic-version=3", "-cpu", os.environ.get("VECU_CPU", "cortex-a57"),
       "-smp", os.environ.get("VECU_SMP", "2"), "-m", os.environ.get("VECU_RAM", "1G"), "-nographic",
       "-kernel", f"{FLASH}/{fmap['partitions'][0]['file']}",
       "-netdev", "user,id=net0,hostfwd=tcp:0.0.0.0:2222-:22", "-device", "virtio-net-device,netdev=net0"]
for i, p in enumerate(fmap["partitions"][1:]):
    f = f"{FLASH}/{p['file']}"
    cmd += ["-drive", f"file={f},if=none,id=hd{i},format={fmt(f)},snapshot=on",
            "-device", f"virtio-blk-device,drive=hd{i}"]
    print(f"[runner] /dev/hd{i} <- {p['partition']} ({p['layer']})", file=sys.stderr)
cmd += shlex.split(os.environ.get("VECU_QEMU_EXTRA", ""))
print("[runner] " + " ".join(cmd), file=sys.stderr, flush=True)
os.execvp(cmd[0], cmd)
