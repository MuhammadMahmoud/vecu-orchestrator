# vecu-runner: QEMU and a boot script. The flashed images are mounted at /flash
# (read-only) when it runs; the image itself contains no QNX file.
FROM ubuntu:24.04

RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        qemu-system-arm qemu-utils python3 \
    && rm -rf /var/lib/apt/lists/*
# qemu-system-arm provides qemu-system-aarch64 (the 'virt' board).

COPY runner-entrypoint.py /usr/local/bin/runner-entrypoint.py
# 2222: QEMU forwards this port to the guest's ssh (port 22).
EXPOSE 2222
ENTRYPOINT ["python3", "/usr/local/bin/runner-entrypoint.py"]
