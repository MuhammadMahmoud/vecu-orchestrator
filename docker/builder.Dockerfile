# vecu-builder: the tools a layer build needs, WITHOUT QNX.
#
# The QNX SDP is not in this image and must never be: it is proprietary and the
# free licence does not allow redistributing it. `vorch build` mounts your own
# install read-only at /opt/qnx800 (and your licence at /home/vecu/.qnx) for the
# length of one build. Delete the container and nothing of QNX is left in Docker.
#
# linux/amd64 because the QNX host tools (qcc, mkifs, ...) are x86_64 Linux binaries.
FROM --platform=linux/amd64 ubuntu:24.04

RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        bash ca-certificates coreutils file findutils git make python3 xxd \
        qemu-utils \
        openssh-client sshpass \
    && rm -rf /var/lib/apt/lists/*
# qemu-utils: qemu-img, to convert disk images between raw/vmdk/qcow2.
# openssh-client: ssh-keygen, so bsp-ext can bake a root key into its image.

# Builds run as YOUR uid (docker run --user), which has no entry in /etc/passwd
# here, so give it a writable HOME.
RUN mkdir -p /home/vecu && chmod 1777 /home/vecu
ENV HOME=/home/vecu

# Load the SDP environment (qcc, mkifs on PATH) for every command, if it is mounted.
COPY builder-entrypoint.sh /usr/local/bin/builder-entrypoint.sh
ENTRYPOINT ["/usr/local/bin/builder-entrypoint.sh"]
