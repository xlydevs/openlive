"""Updates: is there a newer openlive on GitHub, and install it.

A new version is out when __version__ on the main branch is higher than ours. Installs made by install.sh /
install.ps1 (uv tool, from the GitHub archive) or `uv tool install openlive` update themselves: openlive closes,
installs the new version and opens again. Any other install gets the command to run.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from importlib import metadata
from pathlib import Path

from . import __version__, config, net

REPO = "https://github.com/xlydevs/openlive"
VERSION_URL = "https://raw.githubusercontent.com/xlydevs/openlive/main/src/openlive/__init__.py"
CHECK_EVERY = 3600  # while openlive is open; every start checks right away
STATE = "update.json"


def parse(v):
    return tuple(int(x) for x in re.findall(r"\d+", v or "")[:3])


def source():
    return f"{REPO}/archive/refs/heads/main.{'zip' if config.WIN else 'tar.gz'}"


def latest(force=False):
    """The version on GitHub (checked at most once an hour unless forced), or None when it can't be told."""
    state = config.read_json(STATE) or {}
    if not force and time.time() - state.get("checked", 0) < CHECK_EVERY:
        return state.get("version")
    try:
        text, _ = net.fetch(VERSION_URL, timeout=10)
    except net.NetError:
        return state.get("version")
    m = re.search(r'__version__\s*=\s*"([^"]+)"', text)
    if not m:
        return state.get("version")
    config.write_json(STATE, {"checked": time.time(), "version": m[1]})
    return m[1]


def newer(force=False):
    """The newer version's number, or None when this one is the latest."""
    v = latest(force)
    return v if v and parse(v) > parse(__version__) else None


def uv_path():
    exe = "uv.exe" if config.WIN else "uv"
    return shutil.which("uv") or next((str(p) for p in (Path.home() / ".local" / "bin" / exe, Path.home() / ".cargo" / "bin" / exe)
                                       if p.exists()), None)


def how_installed():
    """"github" (openlive's installers: a uv tool from the GitHub archive), "uv" (uv tool from PyPI), "pipx",
    "pip" (from PyPI some other way) or "source" (a checkout, editable)."""
    try:
        info = json.loads(metadata.distribution("openlive").read_text("direct_url.json") or "{}")
    except (metadata.PackageNotFoundError, ValueError, OSError):
        return "source"
    parts = Path(sys.prefix).parts
    if info.get("url", "").startswith(f"{REPO}/archive/"):
        return "github" if "uv" in parts else "source"
    if info:  # a local folder or another URL
        return "source"
    return "uv" if "uv" in parts else "pipx" if "pipx" in parts else "pip"


def installed_from_github():
    return how_installed() == "github"


def command():
    if how_installed() == "uv":
        return [uv_path() or "uv", "tool", "upgrade", "openlive"]
    return [uv_path() or "uv", "tool", "install", "--force", "--python", "3.12", "--refresh-package", "openlive",
            "--reinstall-package", "openlive", f"openlive @ {source()}"]


def manual_command():
    """What to run by hand when openlive can't update itself."""
    how = how_installed()
    if how == "pipx":
        return "pipx upgrade openlive"
    if how == "pip":
        return "pip install --upgrade openlive"
    if config.WIN:
        return "irm https://raw.githubusercontent.com/xlydevs/openlive/main/install.ps1 | iex"
    return "curl -LsSf https://raw.githubusercontent.com/xlydevs/openlive/main/install.sh | sh"


def can_update():
    return how_installed() in ("github", "uv") and uv_path() is not None


UPDATED_ENV = "OPENLIVE_UPDATED"  # set on the restarted openlive: the version it was meant to update to


def restart_args(argv):
    return [sys.executable, "-m", "openlive", *argv]


def run_with_bar(cmd, label, out=sys.stdout, tick=0.15):
    """Run cmd with its output hidden, drawing one progress line. Returns (ok, output)."""
    tty = getattr(out, "isatty", lambda: False)()
    try:
        proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    except OSError as e:
        return False, str(e)
    chunks = []
    reader = threading.Thread(target=lambda: chunks.append(proc.stdout.read()), daemon=True)
    reader.start()
    p, acc = 0, 0
    if not tty:
        out.write(label + "\n")
    while proc.poll() is None:
        if tty:
            acc += 95 - p  # creeps towards 95% and slows down near it: uv doesn't say how far along it is
            if acc >= 40:
                p, acc = p + 1, 0
            out.write("\r\033[K" + bar(p) + "  " + label)
            out.flush()
        time.sleep(tick)
    reader.join(5)
    if tty:
        out.write("\r\033[K" + bar(100 if proc.returncode == 0 else p) + "  " + label + "\n")
        out.flush()
    return proc.returncode == 0, "".join(chunks)


def bar(p, width=24):
    n = p * width // 100
    return f"\033[38;2;242;204;143m{'█' * n}\033[38;2;75;85;112m{'░' * (width - n)}\033[0m {p:3d}%"


def update_and_restart(version, argv, out=sys.stdout):
    """Called after openlive has closed: install the new version, then start openlive again with the same flags.

    macOS / Linux: right here, with one progress line, then exec the new openlive. Windows can't replace
    openlive while it runs, so a new console window waits for this process to end, updates and opens openlive.
    Returns an exit code when it doesn't exec."""
    from .i18n import t
    cmd = command()
    if config.WIN:
        return _update_windows(cmd, version, argv, out)
    ok, log = run_with_bar(cmd, t("Updating openlive to {v}…", v=version), out)
    if not ok:
        out.write(log.strip()[-1500:] + "\n\n")
        out.write(t("It did not work. Run this in a terminal:") + "\n  " + manual_command() + "\n")
        return 1
    os.environ[UPDATED_ENV] = version
    try:
        os.execv(sys.executable, restart_args(argv))
    except OSError:
        out.write(t("openlive {v} is installed. Run openlive again.", v=version) + "\n")
    return 0


def _ps(s):
    return "'" + str(s).replace("'", "''") + "'"


def _win_after_exit(cmd, working, then_ps, out, manual=None):
    """Windows can't replace or remove openlive while it runs: a new console window waits for this process to
    end, runs cmd quietly (output to a log) and then runs then_ps (PowerShell). On failure it shows the log."""
    from .i18n import t
    manual = manual or manual_command()
    log = Path(os.environ.get("TEMP", config.DATA)) / "openlive-update.log"  # not in DATA: uninstall may delete it
    config.DATA.mkdir(parents=True, exist_ok=True)
    script = "; ".join([
        "$host.UI.RawUI.WindowTitle = 'openlive'",
        f"Wait-Process -Id {os.getpid()} -ErrorAction SilentlyContinue",
        "Start-Sleep -Milliseconds 700",  # the openlive.exe launcher ends right after Python
        f"Write-Host {_ps(working)} -ForegroundColor Yellow",
        f"& {_ps(cmd[0])} {' '.join(_ps(a) for a in cmd[1:])} *> {_ps(log)}",
        f"if ($LASTEXITCODE -eq 0) {{ {then_ps} }}"
        f" else {{ Get-Content {_ps(log)} -Tail 15; Write-Host ''; Write-Host {_ps(t('It did not work. Run this in a terminal:'))} -ForegroundColor Red;"
        f" Write-Host {_ps('  ' + manual)}; Read-Host | Out-Null }}",
    ])
    new_console, breakaway = 0x00000010, 0x01000000  # CREATE_NEW_CONSOLE, CREATE_BREAKAWAY_FROM_JOB
    args = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script]
    for flags in (new_console | breakaway, new_console):  # a terminal's job may not allow breaking away
        try:
            subprocess.Popen(args, stdin=subprocess.DEVNULL, creationflags=flags)
            return True
        except OSError:
            continue
    out.write(t("It did not work. Run this in a terminal:") + "\n  " + manual + "\n")
    return False


def _update_windows(cmd, version, argv, out):
    from .i18n import t
    exe = shutil.which("openlive") or str(Path.home() / ".local" / "bin" / "openlive.exe")
    then = f"Clear-Host; $env:{UPDATED_ENV} = {_ps(version)}; & {_ps(exe)} {' '.join(_ps(a) for a in argv)}"
    if not _win_after_exit(cmd, t("Updating openlive to {v}…", v=version), then, out):
        return 1
    out.write(t("openlive is updating to {v} in a new window.", v=version) + "\n")
    return 0


# ───────────────────────── openlive upgrade / uninstall ─────────────────────────

def upgrade_command():
    """The command that installs the latest version, or None for a checkout."""
    how = how_installed()
    if how in ("github", "uv"):
        return command() if uv_path() else None
    if how == "pipx" and shutil.which("pipx"):
        return [shutil.which("pipx"), "upgrade", "openlive"]
    if how == "pip":
        return [sys.executable, "-m", "pip", "install", "--upgrade", "openlive"]
    return None


def uninstall_command():
    how = how_installed()
    if how in ("github", "uv"):
        return [uv_path() or "uv", "tool", "uninstall", "openlive"]
    if how == "pipx":
        return [shutil.which("pipx") or "pipx", "uninstall", "openlive"]
    if how == "pip":
        return [sys.executable, "-m", "pip", "uninstall", "-y", "openlive"]
    return None


def cli_upgrade(out=sys.stdout):
    """openlive upgrade: install the latest version if there is one."""
    from .i18n import t
    v = newer(force=True)
    if not v:
        out.write(t("openlive {v} is the latest version.", v=__version__) + "\n")
        return 0
    cmd = upgrade_command()
    if cmd is None:
        out.write(t("openlive {v} is out. Update it with:", v=v) + "\n  " + manual_command() + "\n")
        return 1
    label = t("Updating openlive to {v}…", v=v)
    if config.WIN:
        then = f"Write-Host {_ps(t('openlive {v} is installed.', v=v))} -ForegroundColor Green; Start-Sleep -Seconds 3"
        if not _win_after_exit(cmd, label, then, out):
            return 1
        out.write(t("openlive is updating to {v} in a new window.", v=v) + "\n")
        return 0
    ok, log = run_with_bar(cmd, label, out)
    if not ok:
        out.write(log.strip()[-1500:] + "\n\n" + t("It did not work. Run this in a terminal:") + "\n  " + manual_command() + "\n")
        return 1
    out.write(t("openlive {v} is installed.", v=v) + "\n")
    return 0


def _data_dirs():
    """What uninstall may delete: the data folder and the config file, plus the config folder only when it is
    openlive's own (a config set with OPENLIVE_CONFIG may sit in a folder shared with other things)."""
    cfg = config.config_path()
    out = [config.DATA, cfg.parent if cfg.parent.name == "openlive" else cfg]
    return [p for p in dict.fromkeys(out) if p.exists()]


def cli_uninstall(yes=False, out=sys.stdout, ask=input):
    """openlive uninstall: remove openlive, and (if asked) its settings, sign-ins and channel lists."""
    from .i18n import t
    cmd = uninstall_command()
    if cmd is None:
        out.write(t("This openlive runs from a source folder: remove that folder to uninstall it.") + "\n")
        return 1

    def confirm(q):
        if yes:
            return True
        try:
            return ask(q + " [y/N] ").strip().lower() in ("y", "yes", "s", "si", "sí")
        except EOFError:
            return False
    if not confirm(t("Uninstall openlive?")):
        return 0
    dirs = _data_dirs()
    wipe = bool(dirs) and confirm(t("Also delete your settings, sign-ins and channel lists ({paths})?",
                                    paths=", ".join(str(d) for d in dirs)))
    if config.WIN:
        then = "; ".join(f"Remove-Item -Recurse -Force -LiteralPath {_ps(d)} -ErrorAction SilentlyContinue" for d in dirs) if wipe else ""
        then += f"; Write-Host {_ps(t('openlive is uninstalled.'))} -ForegroundColor Green; Start-Sleep -Seconds 3"
        if not _win_after_exit(cmd, t("Uninstalling openlive…"), then.lstrip("; "), out, manual=" ".join(cmd)):
            return 1
        out.write(t("openlive is being uninstalled in a new window.") + "\n")
        return 0
    ok, log = run_with_bar(cmd, t("Uninstalling openlive…"), out)
    if not ok:
        out.write(log.strip()[-1500:] + "\n")
        return 1
    if wipe:
        for d in dirs:
            shutil.rmtree(d, ignore_errors=True) if d.is_dir() else d.unlink(missing_ok=True)
    out.write(t("openlive is uninstalled.") + "\n")
    return 0
