"""Remotes: where finished layer packages are uploaded, and fetched from when
they are not in the local cache.

How a package is found (`obtain`), the same for build, fetch and flash:
    1. the local cache ~/.vecu/cache            (fast, offline)
    2. each configured remote, in order          (downloaded, then cached)
    3. not found -> error, or with --build-missing build it from its repo

The project default is in stack.json ("default_remote"): private GitHub
Releases. You can add others per machine in ~/.vecu/remotes.json
(`vorch remote add`); once you have any, they replace the default.

Backends are pluggable: each is a small class with upload() and download().
Four are built in, picked by the URL's prefix:

    dir:/mnt/d/vecu-packages      a folder: D: drive, USB disk, NAS share
    gh:owner/repo                 GitHub Releases of a private repo (gh CLI)
    oci:ghcr.io/owner/vecu        an OCI registry: GitHub Packages (ghcr.io), or a
                                  self-hosted registry (registry:2, Zot, Harbor) (oras CLI)
    s3://bucket/prefix            S3-style object storage: AWS S3, or MinIO on your
                                  own machine (aws CLI; --endpoint for MinIO)

QNX rule: a package with contains_qnx=true holds QNX binaries, which the free
non-commercial licence does not let you redistribute. Upload refuses unless the
remote is known to be private: gh: asks GitHub; dir: is your own disk; for
oci: and s3: you state it when adding the remote (--private).
"""
import json
import shutil
import subprocess
from pathlib import Path

from . import cache, config
from .log import die, info, ok, warn
from .package import filename, read_meta

REMOTES_FILE = config.CACHE_DIR.parent / "remotes.json"


def _tool(*argv, capture=True):
    try:
        return subprocess.run(list(argv), capture_output=capture, text=True, check=True).stdout
    except FileNotFoundError:
        raise RemoteMiss(f"'{argv[0]}' is not installed (needed for this remote, see docs/how-it-works.md section 8)")
    except subprocess.CalledProcessError as e:
        raise RemoteMiss((e.stderr or e.stdout or "").strip())


class RemoteMiss(Exception):
    """The remote answered, but does not have the package (or the call failed)."""


class Remote:
    """Base class. A backend implements upload(pkg, meta) and download(name, version, dest_dir)."""
    prefix = ""

    def __init__(self, name, url, private=False, endpoint=None):
        self.name, self.url, self.private, self.endpoint = name, url, private, endpoint
        self.where = url[len(self.prefix):]

    def is_private(self) -> bool:
        return self.private

    def check_allowed(self, meta):
        if meta["contains_qnx"] and not self.is_private():
            die(f"remote '{self.name}' ({self.url}) is not known to be private and "
                f"{meta['name']}@{meta['version']} contains QNX binaries. Use a private remote "
                "(vorch remote add ... --private) or keep it in the local cache.")

    def __str__(self):
        return f"{self.name} ({self.url})"


class DirRemote(Remote):
    prefix = "dir:"

    def is_private(self):
        return True  # your own disk

    def _path(self, name, version):
        return Path(self.where).expanduser() / name / version / filename(name, version)

    def upload(self, pkg, meta):
        dst = self._path(meta["name"], meta["version"])
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(pkg, dst)

    def download(self, name, version, dest_dir):
        src = self._path(name, version)
        if not src.exists():
            raise RemoteMiss(f"{src} not found")
        shutil.copy2(src, dest_dir / src.name)


class GitHubReleasesRemote(Remote):
    """One release per package, tagged <layer>-v<version>, the .vpkg.tar.gz attached."""
    prefix = "gh:"

    def is_private(self):
        return bool(json.loads(_tool("gh", "api", f"repos/{self.where}")).get("private"))

    def upload(self, pkg, meta):
        tag = f"{meta['name']}-v{meta['version']}"
        if subprocess.run(["gh", "release", "view", tag, "-R", self.where], capture_output=True).returncode:
            _tool("gh", "release", "create", tag, "-R", self.where, "-t", tag, "-n", f"vECU layer package {tag}")
        _tool("gh", "release", "upload", tag, str(pkg), "-R", self.where, "--clobber")

    def download(self, name, version, dest_dir):
        _tool("gh", "release", "download", f"{name}-v{version}", "-R", self.where,
              "-p", filename(name, version), "-D", str(dest_dir), "--clobber")


class OciRemote(Remote):
    """Stores each package as an OCI artifact <registry>/<path>/<layer>:<version>,
    the same way container images are stored, using the `oras` CLI.
    Log in first: oras login ghcr.io -u <you> (password: a token with packages scope)."""
    prefix = "oci:"
    MEDIA = "application/vnd.vecu.package.v1.tar+gzip"

    def _ref(self, name, version):
        return f"{self.where.rstrip('/')}/{name}:{version}"

    def upload(self, pkg, meta):
        # oras records the file by its base name, so run it from the package's folder
        try:
            subprocess.run(["oras", "push", self._ref(meta["name"], meta["version"]), f"{pkg.name}:{self.MEDIA}"],
                           cwd=pkg.parent, check=True)
        except FileNotFoundError:
            die("'oras' is not installed (https://oras.land/docs/installation)")

    def download(self, name, version, dest_dir):
        _tool("oras", "pull", self._ref(name, version), "-o", str(dest_dir))


class S3Remote(Remote):
    """s3://bucket/prefix/<layer>/<version>/<file>. Works with AWS S3 and with
    MinIO (an S3-compatible server you can run yourself) via --endpoint."""
    prefix = "s3://"

    def _key(self, name, version):
        return f"s3://{self.where.rstrip('/')}/{name}/{version}/{filename(name, version)}"

    def _aws(self, *args):
        return _tool("aws", "s3", *args, *(["--endpoint-url", self.endpoint] if self.endpoint else []))

    def upload(self, pkg, meta):
        self._aws("cp", str(pkg), self._key(meta["name"], meta["version"]))

    def download(self, name, version, dest_dir):
        self._aws("cp", self._key(name, version), str(dest_dir / filename(name, version)))


BACKENDS = [DirRemote, GitHubReleasesRemote, OciRemote, S3Remote]


def make(name, url, **kw) -> Remote:
    for cls in BACKENDS:
        if url.startswith(cls.prefix):
            return cls(name, url, **kw)
    die(f"unknown remote URL '{url}'. Use one of: " + ", ".join(c.prefix + "..." for c in BACKENDS))


# -- configuration (~/.vecu/remotes.json) ------------------------------------
def _load_cfg() -> list[dict]:
    return json.loads(REMOTES_FILE.read_text()).get("remotes", []) if REMOTES_FILE.exists() else []


def _save_cfg(entries):
    REMOTES_FILE.parent.mkdir(parents=True, exist_ok=True)
    REMOTES_FILE.write_text(json.dumps({"schema": "vecu-remotes/1", "remotes": entries}, indent=2) + "\n")


def configured() -> list[Remote]:
    """Your remotes from ~/.vecu/remotes.json. If you have none, the project
    default from stack.json ("default_remote", private GitHub Releases)."""
    entries = _load_cfg()
    if not entries and config.STACK_FILE.exists():
        url = json.loads(config.STACK_FILE.read_text()).get("default_remote")
        entries = [{"name": "default", "url": url}] if url else []
    return [make(e["name"], e["url"], private=e.get("private", False), endpoint=e.get("endpoint"))
            for e in entries]


def add(name, url, private=False, endpoint=None):
    make(name, url)  # checks the URL
    entries = [e for e in _load_cfg() if e["name"] != name]
    entries.append({"name": name, "url": url, "private": private, **({"endpoint": endpoint} if endpoint else {})})
    _save_cfg(entries)
    ok(f"remote '{name}' -> {url}{' (private)' if private else ''}  [{REMOTES_FILE}]")


def remove(name):
    entries = _load_cfg()
    if not any(e["name"] == name for e in entries):
        die(f"no remote named '{name}'")
    _save_cfg([e for e in entries if e["name"] != name])
    ok(f"removed remote '{name}'")


def pick(spec: str | None) -> Remote:
    """A remote by configured name, or an ad-hoc URL, or the first configured one."""
    remotes = configured()
    if spec is None:
        if not remotes:
            die("no remote configured. Add one: ./vorch remote add <name> <url>")
        return remotes[0]
    for r in remotes:
        if r.name == spec:
            return r
    return make("adhoc", spec)


# -- the two operations ------------------------------------------------------
def upload(pkg: Path, spec: str | None):
    meta, r = read_meta(pkg), pick(spec)
    try:
        r.check_allowed(meta)
        info(f"uploading {pkg.name} to {r}")
        r.upload(pkg, meta)
    except RemoteMiss as e:
        die(f"upload to {r} failed: {e}")
    ok(f"uploaded {meta['name']}@{meta['version']} to {r.name}")


def obtain(name, version, extra: str | None = None) -> Path | None:
    """Return the cached package for name@version, downloading it from the
    remotes (extra first, then the configured ones) if it is not cached."""
    pkg = cache.get(name, version)
    if pkg:
        return pkg
    remotes = ([pick(extra)] if extra else []) + configured()
    tmp = config.DIST_DIR / "downloads"
    tmp.mkdir(parents=True, exist_ok=True)
    for r in remotes:
        try:
            r.download(name, version, tmp)
        except RemoteMiss as e:
            warn(f"{name}@{version} not found on {r.name}: {e}")
            continue
        ok(f"downloaded {name}@{version} from {r.name}")
        got = cache.put(tmp / filename(name, version))
        (tmp / filename(name, version)).unlink(missing_ok=True)
        return got
    return None
