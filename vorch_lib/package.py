"""Layer packages: one .vpkg.tar.gz per layer version.

A package is what a layer's build produced, frozen so that other layers can
use it without rebuilding it. It is a plain gzip'd tar so you can open it with
`tar tzf` and see everything. Inside:

    vpkg.json         package metadata: name, version, the exact versions of the
                      layers it was built against ("lock"), sha256 of every file
    layer.json        the layer manifest it was built from
    processes.json    the layer's process list
    artifacts/<name>  the files or folders listed under "artifacts" in layer.json
"""
import hashlib
import json
import subprocess
import tarfile
import time
from pathlib import Path

from . import config
from .log import die, info, ok, warn

PKG_SCHEMA = "vecu-package/1"


def filename(name, version):
    return f"{name}-{version}.vpkg.tar.gz"


def sha256(path: Path) -> str:
    """sha256 of a file, or of a whole folder (every file's relative path and content, sorted)."""
    h = hashlib.sha256()
    files = sorted(p for p in path.rglob("*") if p.is_file()) if path.is_dir() else [path]
    for f in files:
        if path.is_dir():
            h.update(str(f.relative_to(path)).encode() + b"\0")
        with open(f, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
    return h.hexdigest()


def _git_rev(repo: Path):
    try:
        return subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True,
                              text=True, check=True).stdout.strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        return None


def create(layer, stack_order, allow_missing=False) -> Path:
    """Pack a built layer into dist/<name>-<version>.vpkg.tar.gz and return its path."""
    files = []
    for a in layer.data["artifacts"]:
        src = layer.repo_dir / a["path"]
        if not src.exists():
            if allow_missing:
                warn(f"artifact '{a['name']}' not built yet ({src}); packing without it")
                continue
            die(f"artifact '{a['name']}' not found at {src}. Run: ./vorch build {layer.name}")
        files.append((a, src))

    meta = {
        "schema": PKG_SCHEMA,
        "name": layer.name,
        "version": layer.version,
        "kind": layer.kind,
        "contains_qnx": layer.contains_qnx,
        "created": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "source_rev": _git_rev(layer.repo_dir),
        # The lock: the exact versions of every lower layer in this stack.
        "lock": {l.name: l.version for l in stack_order if l.name != layer.name},
        "artifacts": [{"name": a["name"], "file": _arcname(a, src),
                       "partition": a.get("partition"), "sha256": sha256(src)} for a, src in files],
    }
    config.DIST_DIR.mkdir(parents=True, exist_ok=True)
    out = config.DIST_DIR / filename(layer.name, layer.version)
    with tarfile.open(out, "w:gz") as tar:
        _add_bytes(tar, "vpkg.json", json.dumps(meta, indent=2).encode())
        tar.add(layer.manifest_path, "layer.json")
        if layer.processes_path.exists():
            tar.add(layer.processes_path, "processes.json")
        for a, src in files:
            tar.add(src, _arcname(a, src))
    ok(f"package {out} ({out.stat().st_size // 1024} KiB, {len(files)} artifact(s))")
    if layer.contains_qnx:
        warn("this package contains QNX binaries: keep it in your local cache or a PRIVATE remote")
    return out


def _arcname(a, src: Path) -> str:
    """A file goes to artifacts/<name>/<file name>; a folder's content to artifacts/<name>/."""
    return f"artifacts/{a['name']}" if src.is_dir() else f"artifacts/{a['name']}/{src.name}"


def _add_bytes(tar, name, data: bytes):
    import io
    ti = tarfile.TarInfo(name)
    ti.size, ti.mtime = len(data), int(time.time())
    tar.addfile(ti, io.BytesIO(data))


def read_meta(pkg: Path) -> dict:
    with tarfile.open(pkg, "r:gz") as tar:
        return json.load(tar.extractfile("vpkg.json"))


def extract(pkg: Path, dest: Path) -> dict:
    """Unpack a package into dest and check every artifact's sha256."""
    dest.mkdir(parents=True, exist_ok=True)
    with tarfile.open(pkg, "r:gz") as tar:
        tar.extractall(dest, filter="data")  # 'data' filter refuses ../ paths and devices
    meta = json.loads((dest / "vpkg.json").read_text())
    for a in meta["artifacts"]:
        if sha256(dest / a["file"]) != a["sha256"]:
            die(f"{pkg}: checksum mismatch for {a['file']} (corrupt download?)")
    info(f"unpacked {meta['name']}@{meta['version']} -> {dest}")
    return meta
