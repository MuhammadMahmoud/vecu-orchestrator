"""Where things live. Every path can be overridden with an environment variable.

Why environment variables: the same CLI runs on your WSL shell and inside the
builder container, where the paths are different (e.g. the SDP is mounted at
/opt/qnx800 in the container but lives at ~/qnx800 on your machine).
"""
import os
from pathlib import Path

# The orchestrator repo itself (the folder that holds ./vorch).
ROOT = Path(__file__).resolve().parent.parent

# stack.json: which layers exist and where each layer's repo is checked out.
STACK_FILE = Path(os.environ.get("VORCH_STACK", ROOT / "stack.json"))

# Local package cache. Keep it on the Linux filesystem of WSL (~), NOT under
# /mnt/c or /mnt/d: the Windows drives are mounted through a slow 9P bridge.
CACHE_DIR = Path(os.environ.get("VECU_CACHE", Path.home() / ".vecu" / "cache"))

# Scratch space: out/stage/<target>/ holds the unpacked lower layers during a build.
OUT_DIR = Path(os.environ.get("VORCH_OUT", ROOT / "out"))

# Where `vorch package` writes packages before they go to the cache or a remote.
DIST_DIR = Path(os.environ.get("VORCH_DIST", ROOT / "dist"))

# Where `vorch flash` assembles the images the virtual board boots from.
FLASH_DIR = Path(os.environ.get("VORCH_FLASH", ROOT / "flash"))

# Your QNX SDP install on the host. It is mounted read-only into the builder
# container at build time and is never copied into any Docker image.
QNX_SDP_DIR = Path(os.environ.get("QNX_SDP_DIR", Path.home() / "qnx800"))
# QNX licence files written by QNX Software Center (also mounted read-only).
QNX_LICENSE_DIR = Path(os.environ.get("QNX_LICENSE_DIR", Path.home() / ".qnx"))

# Names of the two Docker images this repo builds (see docker/).
BUILDER_IMAGE = os.environ.get("VORCH_BUILDER_IMAGE", "vecu-builder:local")
RUNNER_IMAGE = os.environ.get("VORCH_RUNNER_IMAGE", "vecu-runner:local")
