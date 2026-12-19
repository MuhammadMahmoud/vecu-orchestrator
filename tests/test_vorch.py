"""End-to-end test of vorch without QNX or Docker.

It makes a throwaway stack of three fake layers (a toolchain and two image layers) whose "build" just writes small
files, then runs: validate, build --no-docker, package --cache, flash, and the
upload guard. Run with:  python3 -m unittest discover -s tests
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VORCH = [sys.executable, str(ROOT / "vorch")]


def layer(name, req, rng, parts):
    """An image layer whose build writes one small file per partition. It checks
    that the toolchain from the layer below was staged, like a CMake build would."""
    script = " && ".join(f"mkdir -p out && echo {name}-{p} > out/{p}.img" for p in parts)
    return {"schema": "vecu-layer/1", "name": name, "version": "1.0.0", "kind": "image", "description": name,
            "requires": [{"layer": r, "version": "1.0.0"} for r in req], "contains_qnx": True,
            "build": {"cmd": [["test", "-f", "${VECU_STAGE}/a/artifacts/cmake/toolchain.cmake"],
                              ["sh", "-c", script]], "needs_qnx_sdp": False},
            "artifacts": [{"name": p, "path": f"out/{p}.img", "partition": p} for p in parts],
            "id_range": rng}


def toolchain(name):
    return {"schema": "vecu-layer/1", "name": name, "version": "1.0.0", "kind": "toolchain", "description": name,
            "requires": [], "contains_qnx": False, "artifacts": [{"name": "cmake", "path": "out/cmake"}],
            "build": {"cmd": ["sh", "-c", "mkdir -p out/cmake && echo '# toolchain' > out/cmake/toolchain.cmake"],
                      "needs_qnx_sdp": False}}


class Flow(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        # a = toolchain (like sdk), b = first bootable layer (like bsp-ext), c on top
        layers = {"a": toolchain("a"),
                  "b": layer("b", ["a"], [0, 19], ["boot", "system"]),
                  "c": layer("c", ["b"], [20, 29], ["boot", "apps"])}
        procs = {"b": [{"id": 0, "name": "kern", "spawn": "NO_EXEC", "phase": "1"},
                       {"id": 10, "name": "launcher", "spawn": "EXEC", "phase": "2", "deps": [0]}],
                 "c": [{"id": 20, "name": "app", "spawn": "EXEC", "phase": "3", "deps": [10]}]}
        stack = {"schema": "vecu-stack/1", "layers": {}}
        for n, d in layers.items():
            (self.tmp / "m" / n).mkdir(parents=True)
            (self.tmp / "repos" / n).mkdir(parents=True)
            (self.tmp / "m" / n / "layer.json").write_text(json.dumps(d))
            if n in procs:
                (self.tmp / "m" / n / "processes.json").write_text(
                    json.dumps({"schema": "vecu-processes/1", "layer": n, "processes": procs[n]}))
            stack["layers"][n] = {"manifest": f"m/{n}/layer.json", "repo_dir": f"repos/{n}"}
        (self.tmp / "stack.json").write_text(json.dumps(stack))
        self.env = {**os.environ, "VORCH_STACK": str(self.tmp / "stack.json"), "VECU_CACHE": str(self.tmp / "cache"),
                    "VORCH_DIST": str(self.tmp / "dist"), "VORCH_FLASH": str(self.tmp / "flash"), "VORCH_OUT": str(self.tmp / "out")}

    def vorch(self, *args, ok=True):
        r = subprocess.run(VORCH + list(args), env=self.env, capture_output=True, text=True)
        if ok:
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r

    def test_build_package_flash(self):
        self.vorch("validate")
        self.assertIn("a@1.0.0 -> b@1.0.0 -> c@1.0.0", self.vorch("deps", "c").stdout)
        self.vorch("build", "c", "--no-docker", "--build-missing")  # builds a and b, caches them, builds c
        self.vorch("package", "c", "--cache")
        self.assertEqual(len(list((self.tmp / "cache").glob("*/*/*.vpkg.tar.gz"))), 3)
        out = self.vorch("build", "c", "--no-docker").stdout  # a and b now come from the cache
        self.assertIn("using package", out)
        self.vorch("flash", "c")
        fmap = json.loads((self.tmp / "flash" / "c" / "flash.json").read_text())
        parts = {p["partition"]: p["layer"] for p in fmap["partitions"]}
        self.assertEqual(parts, {"boot": "c", "system": "b", "apps": "c"})  # c overrides b's boot
        self.assertNotIn("a", fmap["layers"])  # the toolchain is not flashed
        self.assertEqual(fmap["partitions"][0]["partition"], "boot")

    def test_toolchain_cannot_run(self):
        r = self.vorch("flash", "a", ok=False)
        self.assertIn("build-only", r.stderr)

    def test_missing_dependency_fails_without_build_missing(self):
        r = self.vorch("build", "b", "--no-docker", ok=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("not in the cache or on any remote", r.stderr)

    def test_cache_then_remote(self):
        """A lower layer missing from the cache is downloaded from a remote and cached."""
        self.vorch("remote", "add", "shelf", f"dir:{self.tmp / 'remote'}")
        self.vorch("build", "a", "--no-docker")
        self.vorch("package", "a", "--cache", "--upload")  # default remote = first configured
        self.vorch("cache", "rm", "a")                    # gone from the cache...
        out = self.vorch("build", "b", "--no-docker").stdout
        self.assertIn("downloaded a@1.0.0 from shelf", out)  # ...so it came from the remote
        self.assertIn("a ", self.vorch("cache", "list").stdout)

    def test_qnx_package_needs_private_remote(self):
        self.vorch("remote", "add", "reg", "oci:registry.example.invalid/vecu")  # not marked --private
        self.vorch("build", "b", "--no-docker", "--build-missing")
        r = self.vorch("package", "b", "--upload", "reg", ok=False)
        self.assertIn("not known to be private", r.stderr)

    def test_bad_dep_rejected(self):
        p = self.tmp / "m" / "b" / "processes.json"
        p.write_text(json.dumps({"schema": "vecu-processes/1", "layer": "b",
                                 "processes": [{"id": 0, "name": "kern", "spawn": "NO_EXEC", "phase": "1", "deps": [20]}]}))
        r = self.vorch("validate", "c", ok=False)
        self.assertIn("higher layer", r.stdout)


if __name__ == "__main__":
    unittest.main()
