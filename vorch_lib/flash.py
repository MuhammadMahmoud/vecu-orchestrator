"""Flashing: turning layer packages into the set of images a board boots from.

On a real ECU, flashing writes each image to its partition on the flash chip
(boot, system, the vOS partition, the apps partition...). Our "board" is QEMU,
so flashing means: unpack each layer's package into flash/<target>/ and write
flash/<target>/flash.json, the partition map the runner turns into QEMU disks.

Overlay rule: layers are applied bottom first. If a higher layer ships an
artifact for a partition a lower layer already filled, the higher one wins.
That is how vecu-bsp-ext replaces the stock boot image from vecu-sdk with its
own, exactly like a chip-support layer replaces the vendor's default IFS.
"""
import json
import shutil

from . import config, remote
from .log import die, ok
from .package import extract


def flash(target, stack_order) -> "Path":
    if stack_order[-1].kind == "toolchain":
        die(f"{target} is a build-only (toolchain) layer: nothing in it boots. "
            "The lowest layer you can flash and run is the first image layer above it (bsp-ext)")
    out = config.FLASH_DIR / target
    if out.exists():
        shutil.rmtree(out)
    parts = {}
    for layer in stack_order:
        if layer.kind == "toolchain":
            continue  # needed to BUILD the layers above, not to boot them
        pkg = remote.obtain(layer.name, layer.version)  # cache first, then remotes
        if not pkg:
            die(f"{layer.name}@{layer.version} is not in the cache or on any remote. "
                f"Run: ./vorch build {layer.name} && ./vorch package {layer.name} --cache")
        meta = extract(pkg, out / layer.name)
        for a in meta["artifacts"]:
            if a.get("partition"):
                parts[a["partition"]] = {"partition": a["partition"], "layer": layer.name,
                                         "file": f"{layer.name}/{a['file']}", "sha256": a["sha256"]}
    if "boot" not in parts:
        die("no layer in this stack provides a 'boot' partition (the IFS the board boots)")
    fmap = {"schema": "vecu-flash/1", "target": target,
            "layers": {l.name: l.version for l in stack_order if l.kind == "image"},
            # boot first, then disks in a stable order so /dev/hdN numbering never changes
            "partitions": [parts["boot"]] + [parts[k] for k in sorted(parts) if k != "boot"]}
    (out / "flash.json").write_text(json.dumps(fmap, indent=2))
    ok(f"flashed {target}: " + ", ".join(f"{p['partition']}<-{p['layer']}" for p in fmap["partitions"]))
    return out
