"""Running layer builds and the vECU inside Docker.

Two images, both built from docker/ in this repo, and neither holds any QNX file:

  vecu-builder  Ubuntu + the host packages QNX's tools need. Your QNX SDP and
                licence are MOUNTED read-only when a build runs (-v ...:ro), so
                they stay on your machine and never end up in an image layer.
  vecu-runner   Ubuntu + qemu-system-aarch64 + a small boot script. The flashed
                images are mounted in when it runs.

Why Docker at all: every build and run gets the same tools at the same versions
whatever is installed in your WSL, and several stacks (e.g. "bsp-ext only" and
"full p1") can run side by side as separate containers.
"""
import os
import shutil
import subprocess

from . import config
from .log import die, info

STAGE_IN_CONTAINER = "/work/stage"
HOME_IN_CONTAINER = "/home/vecu"


def need_docker():
    if not shutil.which("docker"):
        die("docker not found. In WSL install Docker Engine or enable Docker Desktop's WSL integration")


def run(argv, check=True):
    info("$ " + " ".join(map(str, argv)))
    r = subprocess.run(list(map(str, argv)))
    if check and r.returncode != 0:
        die(f"command failed with exit code {r.returncode}")
    return r.returncode


def build_images():
    need_docker()
    d = config.ROOT / "docker"
    run(["docker", "build", "-t", config.BUILDER_IMAGE, "-f", d / "builder.Dockerfile", d])
    run(["docker", "build", "-t", config.RUNNER_IMAGE, "-f", d / "runner.Dockerfile", d])


def build_layer(layer, stage_dir):
    """Run the layer's own build command (layer.json build.cmd) in the builder container.

    Mounts:
      <layer repo>    -> /work/<layer>            read-write (the build writes out/ there)
      stage_dir       -> /work/stage              read-only: unpacked packages of the
                                                  layers below, one folder per layer
      $QNX_SDP_DIR    -> /opt/qnx800              read-only, only if build.needs_qnx_sdp
      $QNX_LICENSE_DIR-> /home/vecu/.qnx          read-only, only if build.needs_qnx_sdp
    The build runs as your own uid so the files it writes are yours, not root's.
    """
    need_docker()
    b = layer.data["build"]
    workdir = f"/work/{layer.name}"
    argv = ["docker", "run", "--rm", "--user", f"{os.getuid()}:{os.getgid()}",
            "-e", f"HOME={HOME_IN_CONTAINER}", "-e", f"VECU_STAGE={STAGE_IN_CONTAINER}",
            "-v", f"{layer.repo_dir}:{workdir}", "-v", f"{stage_dir}:{STAGE_IN_CONTAINER}:ro",
            "-w", f"{workdir}/{b.get('workdir', '.')}"]
    if b.get("needs_qnx_sdp", True):
        if not (config.QNX_SDP_DIR / "qnxsdp-env.sh").exists():
            die(f"QNX SDP not found at {config.QNX_SDP_DIR} (set QNX_SDP_DIR). See vecu-sdk/README.md")
        argv += ["-v", f"{config.QNX_SDP_DIR}:/opt/qnx800:ro", "-e", "QNX_SDP_DIR=/opt/qnx800",
                 "-v", f"{config.QNX_LICENSE_DIR}:{HOME_IN_CONTAINER}/.qnx:ro"]
    for step in layer.build_steps:  # one container run per step
        run(argv + [config.BUILDER_IMAGE] + expand(step, STAGE_IN_CONTAINER))


def expand(step, stage):
    """Replace ${VECU_STAGE} in build arguments, e.g. a CMake toolchain path
    "-DCMAKE_TOOLCHAIN_FILE=${VECU_STAGE}/sdk/artifacts/cmake/qnx-aarch64le.cmake"."""
    return [s.replace("${VECU_STAGE}", str(stage)) for s in step]


def container_name(target):
    return f"vecu-{target}"


def run_vecu(target, flash_dir, ssh_port, detach):
    """Boot a flash set in the runner container. Disks are opened with QEMU's
    snapshot=on, so a run never changes the flashed images: every boot starts clean."""
    need_docker()
    argv = ["docker", "run", "--rm", "--name", container_name(target),
            "-v", f"{flash_dir}:/flash:ro", "-p", f"127.0.0.1:{ssh_port}:2222"]
    if os.path.exists("/dev/kvm") and os.environ.get("VORCH_KVM", "1") == "1":
        argv += ["--device", "/dev/kvm"]  # only helps for an x86_64 guest; aarch64 is always emulated
    argv += ["-d"] if detach else ["-it"]
    run(argv + [config.RUNNER_IMAGE])


def stop(target):
    need_docker()
    run(["docker", "stop", container_name(target)], check=False)
