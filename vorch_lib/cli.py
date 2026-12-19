"""Command line: ./vorch <command> ...   (./vorch -h lists the commands)

A *target* is a layer name. Every command that takes a target works on that
layer PLUS all the layers it depends on, bottom first:

    sdk is build-only (the shared CMake toolchain): it can be built and packaged
    but not flashed or run. bsp-ext is the lowest layer that boots.

    bsp-ext  ->  sdk, bsp-ext                (BSP extension and its services only)
    vos      ->  sdk, bsp-ext, vos           (vOS with everything below it)
    p1       ->  sdk, bsp-ext, vos, p1       (the whole vECU)
"""
import argparse
import os
import shlex
import shutil
import subprocess
import sys

from . import cache, config, docker, flash, manifest, package, processes, remote
from .log import VorchError, die, info, ok, warn


def _stack(target):
    layers = manifest.load_stack()
    return layers, manifest.resolve(target, layers)


# -- inspect -----------------------------------------------------------------
def cmd_layers(a):
    for name, l in manifest.load_stack().items():
        reqs = ", ".join(f"{r['layer']} {r['version']}" for r in l.requires) or "-"
        lo, hi = l.id_range
        ids = f"ids {lo:>3}-{hi:<4}" if l.kind == "image" else "build-only  "
        print(f"{name:<9} {l.version:<8} {l.kind:<9} {ids} requires: {reqs}\n          {l.data['description']}")


def cmd_deps(a):
    _, order = _stack(a.target)
    print(" -> ".join(repr(l) for l in order))
    for l in order[:-1]:
        print(f"  {l!r:<16} {'cached' if cache.get(l.name, l.version) else 'NOT cached'}")


def cmd_validate(a):
    layers = manifest.load_stack()
    targets = [a.target] if a.target else list(layers)
    errs = []
    for t in targets:
        order = manifest.resolve(t, layers)
        errs += processes.validate(order, {l.name: processes.load(l) for l in order})
    for e in sorted(set(errs)):
        print(e)
    if errs:
        die(f"{len(set(errs))} problem(s)")
    ok(f"stack.json, layer.json and processes.json files are valid ({', '.join(targets)})")


def cmd_ps(a):
    _, order = _stack(a.target)
    if order[-1].kind == "toolchain":
        die(f"{a.target} is build-only: it adds no processes to the vECU")
    layers = [l for l in (order if a.stack else order[-1:]) if l.kind == "image"]
    procs = [p for l in layers for p in processes.load(l)]
    if a.live:
        procs = processes.apply_live(procs, _running_names())
    procs = processes.start_order(procs) if a.order else sorted(procs, key=lambda p: p["id"])
    if a.csv:
        sys.stdout.write(processes.to_csv(procs)); return
    if a.json:
        import json; print(json.dumps(procs, indent=2)); return
    print(processes.summary(procs) if a.summary else processes.table(procs))


def _running_names() -> set[str]:
    """Ask the running guest which processes exist (pidin) and return their names."""
    ssh = shlex.split(os.environ.get(
        "VORCH_SSH", "sshpass -p qnxuser ssh -p 2222 -o StrictHostKeyChecking=no "
                     "-o UserKnownHostsFile=/dev/null -o LogLevel=ERROR qnxuser@127.0.0.1"))
    r = subprocess.run(ssh + ["pidin", "-f", "a"], capture_output=True, text=True)
    if r.returncode != 0:
        die(f"could not reach the guest over ssh ({r.stderr.strip()}). Is it running? ./vorch run <target> -d")
    return {os.path.basename(line.split()[0]) for line in r.stdout.splitlines()[1:] if line.strip()}


# -- build -------------------------------------------------------------------
def cmd_build(a):
    _, order = _stack(a.target)
    stage = config.OUT_DIR / "stage" / a.target
    shutil.rmtree(stage, ignore_errors=True); stage.mkdir(parents=True)
    for layer in order:
        is_target = layer.name == a.target
        if is_target and a.deps_only:
            ok(f"dependencies of {a.target} are ready in {stage}"); return
        # Lower layers are imported as finished packages: cache first, then the remotes.
        pkg = None if is_target else remote.obtain(layer.name, layer.version, a.source)
        if pkg:
            info(f"{layer!r}: using package {pkg}"); package.extract(pkg, stage / layer.name); continue
        if not is_target and not a.build_missing:
            die(f"{layer!r} is not in the cache or on any remote. Either package it from its repo "
                f"(./vorch build {layer.name} && ./vorch package {layer.name} --cache) or rerun with --build-missing")
        info(f"{layer!r}: building from {layer.repo_dir}")
        if not layer.repo_dir.exists():
            die(f"{layer.repo_dir} does not exist. Clone the layer repo there (see stack.json)")
        if a.no_docker:
            env = {**os.environ, "VECU_STAGE": str(stage)}
            for step in layer.build_steps:
                r = subprocess.run(docker.expand(step, stage), env=env,
                                   cwd=layer.repo_dir / layer.data["build"].get("workdir", "."))
                if r.returncode: die(f"{layer.name} build failed at: {' '.join(step)}")
        else:
            docker.build_layer(layer, stage)
        if not is_target:  # lower layers are packaged and cached right away so the next build skips them
            pkg = cache.put(package.create(layer, order[:order.index(layer) + 1]))
            package.extract(pkg, stage / layer.name)
    ok(f"built {a.target}. Next: ./vorch package {a.target} --cache")


def cmd_package(a):
    _, order = _stack(a.target)
    pkg = package.create(order[-1], order, allow_missing=a.allow_missing)
    if a.cache:
        cache.put(pkg)
    if a.upload is not None:
        remote.upload(pkg, a.upload or None)


def cmd_fetch(a):
    """Dependencies only: make sure every layer BELOW the target is in the cache."""
    _, order = _stack(a.target)
    for l in order[:-1]:
        if not remote.obtain(l.name, l.version, a.source):
            die(f"{l!r} is not in the cache or on any remote")
    ok(f"all dependencies of {a.target} are in the cache")


def cmd_upload(a):
    _, order = _stack(a.target)
    l = order[-1]
    pkg = cache.get(l.name, l.version) or config.DIST_DIR / package.filename(l.name, l.version)
    if not pkg.exists():
        die(f"no package for {l!r}. Run: ./vorch package {l.name}")
    remote.upload(pkg, a.to)


def cmd_remote(a):
    if a.action == "list":
        rs = remote.configured()
        if not rs:
            info(f"no remotes yet ({remote.REMOTES_FILE}). Add one: ./vorch remote add <name> <url>")
        for r in rs:
            print(f"{r.name:<12} {r.url}{'  (private)' if r.private else ''}{'  endpoint ' + r.endpoint if r.endpoint else ''}")
    elif a.action == "add":
        if not (a.name and a.url):
            die("usage: ./vorch remote add <name> <url> [--private] [--endpoint URL]")
        remote.add(a.name, a.url, a.private, a.endpoint)
    elif a.action == "rm":
        remote.remove(a.name)


def cmd_cache(a):
    if a.action == "list":
        rows = cache.entries()
        if not rows:
            info(f"cache is empty ({config.CACHE_DIR})")
        for name, ver, p in rows:
            m = package.read_meta(p)
            print(f"{name:<9} {ver:<8} {p.stat().st_size // 1024:>8} KiB  built {m['created']}  lock {m['lock']}")
    elif a.action == "put":
        cache.put(config.DIST_DIR / a.file if not os.path.exists(a.file) else __import__("pathlib").Path(a.file))
    elif a.action == "rm":
        name, _, ver = a.ref.partition("@")
        cache.remove(name, ver or None)
    elif a.action == "path":
        print(config.CACHE_DIR)


# -- flash / run -------------------------------------------------------------
def cmd_flash(a):
    _, order = _stack(a.target)
    flash.flash(a.target, order)


def cmd_run(a):
    _, order = _stack(a.target)
    out = flash.flash(a.target, order) if a.reflash or not (config.FLASH_DIR / a.target / "flash.json").exists() \
        else config.FLASH_DIR / a.target
    docker.run_vecu(a.target, out, a.port, a.detach)
    if a.detach:
        ok(f"running in container {docker.container_name(a.target)}. Console: docker logs -f "
           f"{docker.container_name(a.target)}  ssh: port {a.port}  status: ./vorch ps {a.target} --stack --live")


def cmd_stop(a):
    docker.stop(a.target)


def cmd_images(a):
    docker.build_images()


def main(argv=None):
    p = argparse.ArgumentParser(prog="vorch", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True, metavar="<command>")

    def add(name, fn, help_, target=True, opt_target=False):
        s = sub.add_parser(name, help=help_, description=help_)
        if target:
            s.add_argument("target", nargs="?" if opt_target else None, help="layer name: sdk, bsp-ext, vos or p1")
        s.set_defaults(fn=fn)
        return s

    add("layers", cmd_layers, "list the layers in stack.json", target=False)
    add("deps", cmd_deps, "show the layers a target needs, bottom first, and which are cached")
    add("validate", cmd_validate, "check stack.json, every layer.json and processes.json", opt_target=True)
    s = add("ps", cmd_ps, "show a layer's processes with their ids, status and dependencies")
    s.add_argument("--stack", action="store_true", help="include all the layers below too")
    s.add_argument("--summary", action="store_true", help="only the count tables (progress, latest run)")
    s.add_argument("--order", action="store_true", help="sort in start order (deps first) instead of by id")
    s.add_argument("--live", action="store_true", help="fill the latest-run columns from the running guest")
    s.add_argument("--csv", action="store_true", help="CSV with the tracker's column headings")
    s.add_argument("--json", action="store_true", help="JSON, defaults filled in")
    s = add("build", cmd_build, "build a target on top of the packages of the layers below it (cache, then remotes)")
    s.add_argument("--build-missing", action="store_true",
                   help="build a lower layer from its repo if no package of it is found (default: fail)")
    s.add_argument("--from", dest="source", metavar="REMOTE", help="look on this remote first (name or URL)")
    s.add_argument("--deps-only", action="store_true", help="prepare the lower layers, don't build the target")
    s.add_argument("--no-docker", action="store_true", help="run the build in your own shell instead of the builder container")
    s = add("package", cmd_package, "pack the target layer's build output into dist/<layer>-<version>.vpkg.tar.gz")
    s.add_argument("--cache", action="store_true", help="also save it in the local cache (~/.vecu/cache)")
    s.add_argument("--upload", metavar="REMOTE", nargs="?", const="", help="also upload it (remote name or URL; default: first configured remote)")
    s.add_argument("--allow-missing", action="store_true", help="pack even if some artifacts are not built (testing)")
    s = add("fetch", cmd_fetch, "get the packages of every layer below the target into the local cache (cache, then remotes)")
    s.add_argument("--from", dest="source", metavar="REMOTE")
    s = add("upload", cmd_upload, "upload the target's package to a remote")
    s.add_argument("--to", metavar="REMOTE", help="remote name or URL (default: first configured remote)")
    s = add("remote", cmd_remote, "remotes: list | add <name> <url> [--private] [--endpoint URL] | rm <name>", target=False)
    s.add_argument("action", choices=["list", "add", "rm"])
    s.add_argument("name", nargs="?")
    s.add_argument("url", nargs="?", help="dir:/path, gh:owner/repo, oci:registry/path, s3://bucket/prefix")
    s.add_argument("--private", action="store_true", help="you confirm the remote is private (needed for QNX packages on oci:/s3:)")
    s.add_argument("--endpoint", help="S3 endpoint URL, e.g. http://localhost:9000 for MinIO")
    s = add("cache", cmd_cache, "local cache: list | put <file> | rm <layer>[@version] | path", target=False)
    s.add_argument("action", choices=["list", "put", "rm", "path"])
    s.add_argument("ref", nargs="?", help="for rm: layer or layer@version")
    s.add_argument("file", nargs="?", help=argparse.SUPPRESS)
    add("flash", cmd_flash, "unpack the target's stack from the cache into flash/<target>/ with a partition map")
    s = add("run", cmd_run, "flash (if needed) and boot the target in the runner container")
    s.add_argument("-d", "--detach", action="store_true", help="run in the background")
    s.add_argument("--port", type=int, default=2222, help="host port forwarded to the guest's ssh (default 2222)")
    s.add_argument("--reflash", action="store_true", help="flash again even if flash/<target> exists")
    add("stop", cmd_stop, "stop a running target's container")
    add("images", cmd_images, "build the vecu-builder and vecu-runner Docker images", target=False)

    a = p.parse_args(argv)
    if a.cmd == "cache" and a.action == "put":
        a.file = a.ref
    try:
        a.fn(a)
    except VorchError as e:
        print(f"\033[1;31mERR\033[0m {e}", file=sys.stderr)
        sys.exit(1)
