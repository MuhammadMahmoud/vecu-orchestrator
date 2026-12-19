"""Per-layer process lists (processes.json), modelled on a launcher status tracker.

Each layer lists every process (or boot marker) it adds to the vECU, with:
  - how the launcher starts it   -> id, name, spawn, type, user, args
  - what it waits for            -> deps (other ids), waitfor (paths that must appear)
  - where it is in the bring-up  -> phase, plan, status
  - what happened on the last run -> result, state, evidence, root_cause, fix_ref

`vorch ps` prints these as a table plus the two summary tables (progress by
status, last run by result), and can export CSV to paste into a spreadsheet.
"""
import csv
import io
import json
from collections import Counter
from pathlib import Path

from .log import die

SCHEMA = "vecu-processes/1"

# How the launcher handles an entry (same three modes as the tracker's "spawn" column).
SPAWN = ["EXEC", "EXEC_EXPECT_EXIT", "NO_EXEC"]
# 'process' = something the launcher starts; 'marker' = a named point in the boot
# (e.g. "storage mounted") that other entries wait for. Markers are never spawned.
TYPES = ["process", "marker"]
# Work-tracking status (the tracker's "Status" dropdown).
STATUS = ["Not started", "In progress", "Done", "Blocked", "Ask architect"]
# Outcome of the latest run (the tracker's "Category (latest run)" dropdown).
RESULT = [
    "Not run yet",
    "Running (resident service)",
    "Done: one-shot (executed and exited)",
    "Done: storage chain",
    "Done: network chain",
    "Done: NO_EXEC (by design)",
    "Done: NO_EXEC on vECU (HW not modelled)",
    "Finished, then exited",
    "In progress",
    "Failed",
]

# JSON key -> column heading, in the tracker's column order. Used for the table and CSV.
COLUMNS = [
    ("id", "ID"), ("name", "Name"), ("layer", "Layer"), ("spawn", "Spawn"),
    ("plan", "Planned action"), ("phase", "Phase"), ("status", "Status"),
    ("result", "Category (latest run)"), ("state", "State / exit"),
    ("evidence", "Evidence (log)"), ("root_cause", "Root cause"),
    ("fix_ref", "Fix reference (commit)"), ("deps", "Deps"), ("waitfor", "Waits for"),
    ("user", "User"), ("args", "Args"), ("notes", "Notes"),
]

DEFAULTS = {"type": "process", "user": "root", "args": [], "deps": [], "waitfor": [],
            "plan": "", "status": "Not started", "result": "Not run yet", "state": "",
            "evidence": "", "root_cause": "", "fix_ref": "", "notes": ""}


def load(layer) -> list[dict]:
    """Read a layer's processes.json and return its entries with defaults filled in."""
    path: Path = layer.processes_path
    if not path.exists():
        return []
    data = json.loads(path.read_text())
    if data.get("schema") != SCHEMA:
        die(f"{path}: 'schema' must be '{SCHEMA}'")
    if data.get("layer") != layer.name:
        die(f"{path}: 'layer' is '{data.get('layer')}', expected '{layer.name}'")
    return [{**DEFAULTS, **p, "layer": layer.name} for p in data.get("processes", [])]


def validate(stack_order, procs_by_layer) -> list[str]:
    """Check one resolved stack (bottom layer first). Returns a list of problems.

    Rules:
      - every value is one of the allowed words above;
      - each id is inside its layer's id_range, and unique across the stack;
      - deps point to an existing id in the same layer or a layer BELOW it
        (a lower layer must never wait for a higher one: you could not run it alone);
      - deps have no cycles; markers are never spawned (spawn must be NO_EXEC).
    """
    errs, owner, rank = [], {}, {l.name: i for i, l in enumerate(stack_order)}
    for layer in stack_order:
        lo, hi = layer.id_range
        for p in procs_by_layer[layer.name]:
            w = f"{layer.name}:{p.get('id')}"
            if not isinstance(p.get("id"), int) or not isinstance(p.get("name"), str):
                errs.append(f"{w}: needs integer 'id' and string 'name'"); continue
            for key, allowed in (("spawn", SPAWN), ("type", TYPES), ("status", STATUS), ("result", RESULT)):
                if p.get(key) not in allowed:
                    errs.append(f"{w} {p['name']}: {key}='{p.get(key)}' not in {allowed}")
            if not lo <= p["id"] <= hi:
                errs.append(f"{w} {p['name']}: id outside {layer.name} id_range {lo}-{hi}")
            if p["id"] in owner:
                errs.append(f"{w} {p['name']}: id already used by {owner[p['id']]['layer']}:{owner[p['id']]['name']}")
            if p["type"] == "marker" and p["spawn"] != "NO_EXEC":
                errs.append(f"{w} {p['name']}: a marker must have spawn NO_EXEC")
            owner[p["id"]] = p
    for p in owner.values():
        for d in p["deps"]:
            if d not in owner:
                errs.append(f"{p['layer']}:{p['id']} {p['name']}: dep {d} does not exist in this stack")
            elif rank[owner[d]["layer"]] > rank[p["layer"]]:
                errs.append(f"{p['layer']}:{p['id']} {p['name']}: dep {d} is in higher layer {owner[d]['layer']}")
    errs += _cycles(owner)
    return errs


def _cycles(owner):
    state, errs = {}, []

    def visit(i, path):
        if state.get(i) == "done":
            return
        if state.get(i) == "open":
            errs.append("process dependency cycle: " + " -> ".join(map(str, path + [i])))
            return
        state[i] = "open"
        for d in owner[i]["deps"]:
            if d in owner:
                visit(d, path + [i])
        state[i] = "done"

    for i in owner:
        visit(i, [])
    return errs


def start_order(procs) -> list[dict]:
    """Order entries so each comes after its deps (what a launcher would do)."""
    by_id, out, seen = {p["id"]: p for p in procs}, [], set()

    def visit(p):
        if p["id"] in seen:
            return
        seen.add(p["id"])
        for d in p["deps"]:
            if d in by_id:
                visit(by_id[d])
        out.append(p)

    for p in sorted(procs, key=lambda p: p["id"]):
        visit(p)
    return out


def summary(procs) -> str:
    """The two count tables at the top of the tracker, as text."""
    st, rs = Counter(p["status"] for p in procs), Counter(p["result"] for p in procs)
    lines = [f"Entries: {len(procs)}   NO_EXEC: {sum(p['spawn'] == 'NO_EXEC' for p in procs)}", "",
             f"{'Status':<42}Entries"]
    lines += [f"{s:<42}{st[s]}" for s in STATUS] + [f"{'Total':<42}{sum(st.values())}", "",
                                                     f"{'Category (latest run)':<42}Entries"]
    lines += [f"{r:<42}{rs[r]}" for r in RESULT] + [f"{'Total':<42}{sum(rs.values())}"]
    return "\n".join(lines)


def _cell(v):
    return ", ".join(map(str, v)) if isinstance(v, list) else str(v)


def table(procs, keys=("id", "name", "layer", "spawn", "phase", "status", "result", "deps")) -> str:
    heads = dict(COLUMNS)
    rows = [[heads[k] for k in keys]] + [[_cell(p[k]) for k in keys] for p in procs]
    widths = [min(32, max(len(r[i]) for r in rows)) for i in range(len(keys))]
    return "\n".join("  ".join(c[:w].ljust(w) for c, w in zip(r, widths)) for r in rows)


def to_csv(procs) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([h for _, h in COLUMNS])
    for p in procs:
        w.writerow([_cell(p[k]) for k, _ in COLUMNS])
    return buf.getvalue()


def apply_live(procs, running: set[str]) -> list[dict]:
    """Fill 'result'/'state' from the names seen running in the guest (pidin output).

    Only what can be told from a process list is set: a resident service that is
    running, a NO_EXEC entry, or an EXEC service that is missing (Failed).
    One-shots that already exited leave no trace in pidin, so they keep their
    old value; the launcher's own log is the better source for those (step 3).
    """
    out = []
    for p in procs:
        p = dict(p)
        if p["name"] in running:  # first: procnto is NO_EXEC (not launched) yet runs
            p["result"], p["state"] = "Running (resident service)", "running"
        elif p["spawn"] == "NO_EXEC":
            p["result"], p["state"] = "Done: NO_EXEC (by design)", "NO_EXEC"
        elif p["spawn"] == "EXEC":
            p["result"], p["state"] = "Failed", "not running"
        out.append(p)
    return out
