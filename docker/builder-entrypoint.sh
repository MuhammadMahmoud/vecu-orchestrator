#!/usr/bin/env bash
# Runs before every build command in vecu-builder.
# If the QNX SDP is mounted, source its environment so QNX_HOST, QNX_TARGET
# and PATH (qcc, mkifs, mkqnximage, ...) are set, then run the command given.
set -e
if [[ -f "${QNX_SDP_DIR:-/opt/qnx800}/qnxsdp-env.sh" ]]; then
    set +u
    # shellcheck disable=SC1091
    source "${QNX_SDP_DIR:-/opt/qnx800}/qnxsdp-env.sh" >/dev/null
fi
exec "$@"
