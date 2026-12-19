"""The local package cache: ~/.vecu/cache/<layer>/<version>/<layer>-<version>.vpkg.tar.gz

Why a cache: building the whole stack under emulation is slow. Once a layer
version is packaged, every later build or run of a higher layer takes it from
here instead of rebuilding it. This is what Conan's ~/.conan2/p or Maven's
~/.m2 do. Nothing here is uploaded anywhere.
"""
import shutil
from pathlib import Path

from . import config
from .log import die, ok
from .package import filename, read_meta


def path_for(name, version) -> Path:
    return config.CACHE_DIR / name / version / filename(name, version)


def put(pkg: Path) -> Path:
    meta = read_meta(pkg)
    dst = path_for(meta["name"], meta["version"])
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(pkg, dst)
    ok(f"cached {meta['name']}@{meta['version']} -> {dst}")
    return dst


def get(name, version) -> Path | None:
    p = path_for(name, version)
    return p if p.exists() else None


def entries():
    if not config.CACHE_DIR.exists():
        return []
    return sorted((p.parent.parent.name, p.parent.name, p) for p in config.CACHE_DIR.glob("*/*/*.vpkg.tar.gz"))


def remove(name, version=None):
    target = config.CACHE_DIR / name / version if version else config.CACHE_DIR / name
    if not target.exists():
        die(f"nothing cached for {name}{'@' + version if version else ''}")
    shutil.rmtree(target)
    ok(f"removed {target}")
