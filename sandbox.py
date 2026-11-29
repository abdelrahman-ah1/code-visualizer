"""Run tracer processes inside a bubblewrap (bwrap) sandbox on Linux.

The tracers themselves are unchanged; only the command that starts them is wrapped. Inside the sandbox a program sees:
  - the system's /usr (read only, so Python, g++, gdb and their libraries work), plus the few /etc files they need;
  - its own work folder (read-write) and the tracer script it runs (read only);
  - a private, empty /tmp, /proc and /dev;
  - no network, no other processes (own PID, IPC, UTS, cgroup and user namespaces), no capabilities, uid 65534.
It does not see /home, /root, the repository, the session token, or anything else on the machine.

Resource limits (CPU, memory, file size) still come from the launchers' rlimits, which bwrap and its children inherit,
and the process group is still killed as a whole on timeout; with its own PID namespace, killing bwrap ends every
process inside.

Mode, from CODEVIZ_SANDBOX:
  auto (default) use bwrap when it is installed and works here, else run unsandboxed (local development);
  on             always sandbox; a run fails if bwrap is unavailable (required when CODEVIZ_PUBLIC=1);
  off            never sandbox (trusted local use only).
"""
import functools
import os
from pathlib import Path
import shutil
import subprocess
import sys

UID = 65534   # "nobody" inside the sandbox
TMP_BYTES = 16 * 1024 * 1024   # the private /tmp lives in memory, so it is capped
# /etc entries the tools need: the dynamic loader cache and Debian/Ubuntu's alternatives symlinks (python3, c++ ...).
ETC_FILES = ("/etc/ld.so.cache", "/etc/alternatives", "/etc/localtime")


class SandboxUnavailable(RuntimeError):
    pass


def mode():
    value = os.environ.get("CODEVIZ_SANDBOX", "auto").strip().lower()
    return value if value in ("auto", "on", "off") else "on"   # an unknown value fails safe


def bwrap_path():
    return shutil.which("bwrap") if os.name == "posix" and sys.platform.startswith("linux") else None


@functools.lru_cache(maxsize=4)
def _supports_size(bwrap):
    """bwrap 0.8+ can cap a tmpfs (--size); older ones cannot."""
    try:
        return "--size" in subprocess.run([bwrap, "--help"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return False


def _base_args(bwrap):
    args = [bwrap, "--unshare-all", "--unshare-user", "--uid", str(UID), "--gid", str(UID),
            "--die-with-parent", "--new-session", "--cap-drop", "ALL",
            "--ro-bind", "/usr", "/usr", "--proc", "/proc", "--dev", "/dev"]
    args += (["--size", str(TMP_BYTES)] if _supports_size(bwrap) else []) + ["--tmpfs", "/tmp"]
    for link in ("bin", "lib", "lib64", "sbin", "lib32", "libx32"):
        target = Path("/" + link)
        if target.is_symlink():   # merged-/usr systems: /bin -> usr/bin and so on
            args += ["--symlink", os.readlink(target), "/" + link]
        elif target.is_dir():
            args += ["--ro-bind", str(target), "/" + link]
    for path in ETC_FILES:
        if os.path.exists(path):
            args += ["--ro-bind", path, path]
    return args


def _interpreter_paths():
    """Folders the running Python lives in, when they are outside /usr (a venv in the project, pyenv...)."""
    out = []
    for p in {sys.prefix, sys.base_prefix, os.path.dirname(os.path.realpath(sys.executable))}:
        if p and not p.startswith("/usr/") and p != "/usr" and os.path.isdir(p):
            out.append(p)
    return sorted(out)


@functools.lru_cache(maxsize=1)
def available():
    """True when bwrap is installed and can actually create a sandbox here (some containers forbid namespaces)."""
    bwrap = bwrap_path()
    if not bwrap:
        return False
    try:
        probe = subprocess.run(_base_args(bwrap) + ["--remount-ro", "/", "--", "/usr/bin/true"], stdin=subprocess.DEVNULL,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
        return probe.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def enabled():
    """Whether runs are sandboxed. Raises SandboxUnavailable when the mode demands a sandbox that cannot be made."""
    m = mode()
    if m == "off":
        return False
    if available():
        return True
    if m == "on":
        raise SandboxUnavailable("CODEVIZ_SANDBOX=on but bubblewrap (bwrap) is not installed or cannot create a "
                                 "sandbox on this machine (it needs unprivileged user namespaces).")
    return False


def status():
    """For /api/health and startup logs."""
    try:
        on = enabled()
    except SandboxUnavailable:
        on = False
    return {"mode": mode(), "available": available(), "active": on}


def wrap(cmd, rw=(), ro=(), home=None):
    """The command to run instead of `cmd`: unchanged when sandboxing is off, else prefixed with bwrap.

    rw: folders the program may read and write (its work folder), bound at the same path so the command's own paths
        stay valid. ro: extra files or folders it may read (the tracer script). home: value for $HOME inside.
    """
    if not enabled():
        return list(cmd)
    args = _base_args(bwrap_path())
    for p in _interpreter_paths():
        args += ["--ro-bind", p, p]
    # A tool given by absolute path outside /usr (CODEVIZ_GDB, CODEVIZ_GPP, a test's fake gdb) must be visible too.
    ro = list(ro)
    if cmd and os.path.isabs(cmd[0]) and not os.path.realpath(cmd[0]).startswith("/usr/") and os.path.exists(cmd[0]):
        ro.append(cmd[0])
    # Bound at the path the command uses (which may go through a symlink, e.g. a symlinked TMPDIR).
    for p in ro:
        args += ["--ro-bind", os.path.realpath(p), os.path.abspath(p)]
    for p in rw:
        args += ["--bind", os.path.realpath(p), os.path.abspath(p)]
    if home:
        args += ["--setenv", "HOME", os.path.abspath(home)]
    # Last, after every bind: the sandbox's own root (an in-memory folder holding the mount points) becomes read only,
    # so a program cannot fill memory by creating files next to them. Bound folders keep their own mode.
    return args + ["--remount-ro", "/", "--"] + list(cmd)
