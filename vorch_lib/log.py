"""Coloured console output, same look as the vecu-sdk scripts (==> ok !! ERR)."""
import sys

_C = {"info": "\033[1;34m", "ok": "\033[1;32m", "warn": "\033[1;33m", "err": "\033[1;31m", "off": "\033[0m"}
if not sys.stdout.isatty():
    _C = {k: "" for k in _C}


class VorchError(Exception):
    """Raised for user-facing errors; the CLI prints it and exits 1."""


def info(msg): print(f"{_C['info']}==>{_C['off']} {msg}")
def ok(msg):   print(f"{_C['ok']} ok{_C['off']} {msg}")
def warn(msg): print(f"{_C['warn']} !!{_C['off']} {msg}", file=sys.stderr)
def die(msg):  raise VorchError(msg)
