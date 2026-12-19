"""Layer manifests (layer.json) and the stack (stack.json).

A *layer manifest* is the "dependencies-only package recipe" of one layer:
its name and version, which other layers it requires, which host tools it
needs, how to build it and which files (artifacts) the build produces.
It holds no code and no binaries, only metadata, like a conanfile's
`requires` section or a package.json without node_modules.

The *stack* says which layers exist and where each layer's repo is checked out.
"""
import json
from pathlib import Path

from . import config
from .log import die

LAYER_SCHEMA = "vecu-layer/1"
STACK_SCHEMA = "vecu-stack/1"
# toolchain: build-only (CMake toolchain, helper modules); nothing of it boots.
# image:     produces flashable images and the processes that run from them.
KINDS = ["toolchain", "image"]


def _read_json(path: Path):
    try:
        return json.loads(Path(path).read_text())
    except FileNotFoundError:
        die(f"file not found: {path}")
    except json.JSONDecodeError as e:
        die(f"{path}: invalid JSON at line {e.lineno}: {e.msg}")


class Layer:
    """One layer: its manifest plus where its repo lives on disk."""

    def __init__(self, name, manifest_path: Path, repo_dir: Path, data: dict):
        self.name = name
        self.manifest_path = manifest_path
        self.repo_dir = repo_dir
        self.data = data

    version = property(lambda s: s.data["version"])
    requires = property(lambda s: s.data.get("requires", []))
    contains_qnx = property(lambda s: bool(s.data.get("contains_qnx", True)))
    kind = property(lambda s: s.data.get("kind", "image"))
    id_range = property(lambda s: tuple(s.data.get("id_range", (0, -1))))

    @property
    def build_steps(self) -> list[list[str]]:
        """build.cmd is one argv (["./build.sh"]) or a list of argvs (several steps)."""
        cmd = self.data["build"]["cmd"]
        return cmd if cmd and isinstance(cmd[0], list) else [cmd]

    @property
    def processes_path(self) -> Path:
        return self.manifest_path.parent / self.data.get("processes", "processes.json")

    def __repr__(self):
        return f"{self.name}@{self.version}"


def validate_layer(data: dict, where: str) -> list[str]:
    """Return a list of problems (empty = valid). Mirrors schemas/layer.schema.json."""
    errs = []
    if data.get("schema") != LAYER_SCHEMA:
        errs.append(f"{where}: 'schema' must be '{LAYER_SCHEMA}'")
    for key, typ in (("name", str), ("version", str), ("description", str),
                     ("requires", list), ("artifacts", list), ("build", dict)):
        if not isinstance(data.get(key), typ):
            errs.append(f"{where}: '{key}' missing or not a {typ.__name__}")
    for i, r in enumerate(data.get("requires", []) or []):
        if not isinstance(r, dict) or not {"layer", "version"} <= r.keys():
            errs.append(f"{where}: requires[{i}] needs 'layer' and 'version'")
    if data.get("kind", "image") not in KINDS:
        errs.append(f"{where}: 'kind' must be one of {KINDS}")
    rng = data.get("id_range")
    if data.get("kind", "image") == "image" and rng is None:
        errs.append(f"{where}: an image layer needs 'id_range' (the process ids it owns)")
    if isinstance(rng, list) and not (len(rng) == 2 and all(isinstance(x, int) for x in rng) and rng[0] <= rng[1]):
        errs.append(f"{where}: 'id_range' must be [first, last] integers")
    for i, a in enumerate(data.get("artifacts", []) or []):
        if not isinstance(a, dict) or not {"name", "path"} <= a.keys():
            errs.append(f"{where}: artifacts[{i}] needs 'name' and 'path'")
    b = data.get("build")
    if isinstance(b, dict) and not (isinstance(b.get("cmd"), list) and b["cmd"]):
        errs.append(f"{where}: build.cmd must be an argv list, e.g. [\"./build.sh\"], or a list of them")
    return errs


def load_stack() -> dict[str, Layer]:
    stack = _read_json(config.STACK_FILE)
    if stack.get("schema") != STACK_SCHEMA:
        die(f"{config.STACK_FILE}: 'schema' must be '{STACK_SCHEMA}'")
    base = config.STACK_FILE.parent
    layers = {}
    for name, entry in stack["layers"].items():
        mpath = (base / entry["manifest"]).resolve()
        data = _read_json(mpath)
        errs = validate_layer(data, str(mpath))
        if errs:
            die("\n".join(errs))
        if data["name"] != name:
            die(f"{mpath}: name '{data['name']}' does not match stack key '{name}'")
        layers[name] = Layer(name, mpath, (base / entry.get("repo_dir", ".")).resolve(), data)
    return layers


def resolve(target: str, layers: dict[str, Layer]) -> list[Layer]:
    """Return the target layer and everything below it, bottom first.

    This is a depth-first topological sort: a layer is added only after all
    the layers it requires. `resolve("vos")` gives [sdk, bsp-ext, vos].
    It also checks that the required version matches what the stack provides
    and that there is no dependency cycle.
    """
    if target not in layers:
        die(f"unknown layer '{target}' (known: {', '.join(layers)})")
    order, done, path = [], set(), []

    def visit(name):
        if name in done:
            return
        if name in path:
            die("dependency cycle: " + " -> ".join(path + [name]))
        if name not in layers:
            die(f"'{path[-1]}' requires unknown layer '{name}'")
        path.append(name)
        for req in layers[name].requires:
            have = layers.get(req["layer"])
            if have and not version_matches(have.version, req["version"]):
                die(f"{name} requires {req['layer']} {req['version']} but the stack has {have.version}")
            visit(req["layer"])
        path.pop()
        done.add(name)
        order.append(layers[name])

    visit(target)
    return order


def version_matches(have: str, want: str) -> bool:
    """Tiny version rule: '*' = any, '>=X.Y.Z' = at least, otherwise exact.
    Enough for learning; a real package manager has full semver ranges."""
    if want == "*":
        return True
    if want.startswith(">="):
        return _vt(have) >= _vt(want[2:])
    return have == want


def _vt(v: str):
    return tuple(int(x) for x in v.split("-")[0].split("."))
