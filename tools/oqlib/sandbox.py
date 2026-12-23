"""Run code of an attempt without network, without writes outside its folder, and without reads of other work.

It fails closed. Before each run a probe tests the walls. A probe that does not behave stops the check with an error.
"""
import os
import signal
import subprocess
import sys
from pathlib import Path

from . import core

BINARY = "/usr/bin/sandbox-exec"
PYTHON = os.path.realpath(sys.executable)
QUANTUM_PYTHON = Path(os.environ["OQ_QUANTUM_PYTHON"]) if os.environ.get("OQ_QUANTUM_PYTHON") else (core.REPO / ".venv" / "bin" / "python")
LEAN_BIN = Path.home() / ".elan" / "bin"
CLOSED = ["/Users", "/Volumes", "/private/tmp", "/private/var/folders", "/private/var/tmp"]
MAX_OUTPUT = 2_000_000
PROBE = """
import socket, sys
canary, outside = sys.argv[1:3]
def blocked(f):
    try:
        f()
    except PermissionError:
        return True
    except OSError as exc:
        return exc.errno == 1
    return False
def net():
    s = socket.socket(); s.settimeout(1); s.connect(("127.0.0.1", 9))
print("walls", blocked(lambda: open(canary).read()), blocked(lambda: open(outside, "w")), blocked(net))
"""


def quote(path):
    return '"' + str(path).replace("\\", "\\\\").replace('"', '\\"') + '"'


def interpreter_for(mode="system"):
    if mode == "system":
        return PYTHON, [Path(PYTHON).parents[1]], "/usr/bin:/bin"
    if mode == "quantum":
        if not QUANTUM_PYTHON.is_file():
            raise core.OqError(f"quantum python not found: {QUANTUM_PYTHON}")
        real = os.path.realpath(QUANTUM_PYTHON)
        venv_root = QUANTUM_PYTHON.parents[1]
        return str(QUANTUM_PYTHON), [venv_root, Path(real).parents[1]], f"{QUANTUM_PYTHON.parent}:/usr/bin:/bin"
    if mode == "lean":
        if not (LEAN_BIN / "lean").is_file():
            raise core.OqError(f"lean toolchain not found: {LEAN_BIN}")
        return PYTHON, [Path(PYTHON).parents[1], LEAN_BIN.parent], f"{LEAN_BIN}:/usr/bin:/bin"
    raise core.OqError(f"unknown python runtime mode: {mode!r}")


def profile(work, reads, closed, extra_reads=()):
    lines = ["(version 1)", "(allow default)", "(deny network*)", "(deny appleevent-send)", "(deny signal)", "(allow signal (target same-sandbox))",
             "(deny file-write*)", f"(allow file-write* (subpath {quote(work)}) (literal \"/dev/null\"))"]
    if closed:
        lines.append("(deny file-read-data " + " ".join(f"(subpath {quote(p)})" for p in CLOSED) + ")")
        opened = [work, *extra_reads, *reads]
        lines.append("(allow file-read-data " + " ".join(f"(subpath {quote(Path(p).resolve())})" for p in opened if Path(p).exists()) + ")")
    return "".join(lines)


def _run(interp, args, work, prof, seconds, path_env="/usr/bin:/bin"):
    env = {"PATH": path_env, "HOME": str(work), "TMPDIR": str(work), "LANG": "en_US.UTF-8", "PYTHONDONTWRITEBYTECODE": "1", "PYTHONHASHSEED": "0",
           "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1", "RAYON_NUM_THREADS": "1", "QISKIT_PARALLEL": "FALSE"}
    try:
        p = subprocess.Popen([BINARY, "-p", prof, interp, *map(str, args)], cwd=work, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             text=True, errors="replace", start_new_session=True)
    except OSError as exc:
        raise core.OqError(f"the sandbox does not start: {exc}") from exc
    try:
        out, err = p.communicate(timeout=seconds)
        return p.returncode, out[-MAX_OUTPUT:], err[-MAX_OUTPUT:]
    except subprocess.TimeoutExpired:
        return None, "", f"stopped after {seconds} s"
    finally:
        try:
            os.killpg(p.pid, signal.SIGKILL)     # also ends children that were left behind
        except (ProcessLookupError, PermissionError):
            pass
        p.wait()


def run(args, work, seconds, canary, reads=(), closed=True, python_mode="system"):
    """Return (exit code or None for a timeout, stdout, stderr). `closed` also hides the home folder and other temp folders."""
    work = Path(work).resolve()
    canary = Path(canary).resolve()
    if not canary.is_file():
        raise core.OqError("the sandbox probe has no canary file")
    interp, runtime_reads, path_env = interpreter_for(python_mode)
    code, out, err = _run(PYTHON, ["-I", "-c", PROBE, canary, canary.with_name(".sandbox-probe")], work, profile(work, reads, True, [Path(PYTHON).parents[1]]), 30)
    if code != 0 or out.split() != ["walls", "True", "True", "True"]:
        raise core.OqError(f"the sandbox probe failed: exit {code}, {out.strip()!r} {err.strip()[-200:]!r}")
    return _run(interp, args, work, profile(work, reads, closed, runtime_reads), seconds, path_env=path_env)
