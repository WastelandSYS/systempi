#!/usr/bin/env python3

# =========================================================
# systempi
# Real-time Raspberry Pi monitoring dashboard
#
# Copyright (c) 2026 WastelandSYS
# Licensed under GPLv3
# =========================================================

import argparse
import fcntl
import hashlib
import heapq
import json
import math
import os
import platform
import pty
import re
import select
import signal
import shutil
import subprocess
import sys
import termios
import textwrap
import threading
import time
import tty
import unicodedata
from collections import deque
from datetime import datetime, timezone
from pathlib import Path

import psutil

# Constants
SYSTEMPI_VERSION = "2.5.0"
# Fallback thermal thresholds used when no model-specific profile is available.
TEMP_WARNING = 60
TEMP_CRITICAL = 75
# Model-aware thermal interpretation profiles.
# These values adjust health scoring and warning thresholds only.
# Raw telemetry still comes directly from Raspberry Pi firmware utilities.
# Pi 5 values are conservative estimates and may be refined with future hardware testing.
PI_THERMAL_PROFILES = {
    "default": {"warning": 60, "critical": 75, "health_temp_start": 50, "health_penalty": 1.2},
    "pi3": {"warning": 60, "critical": 75, "health_temp_start": 50, "health_penalty": 1.2},
    "pi4": {"warning": 60, "critical": 75, "health_temp_start": 50, "health_penalty": 1.2},
    "pi400": {"warning": 65, "critical": 78, "health_temp_start": 55, "health_penalty": 1.0},
    "pi5": {"warning": 70, "critical": 82, "health_temp_start": 60, "health_penalty": 0.9},
    "zero2": {"warning": 60, "critical": 75, "health_temp_start": 50, "health_penalty": 1.2},
}
CPU_THRESHOLD_LOW = 60
CPU_THRESHOLD_MEDIUM = 85
HEAVY_DISK_WRITE_KIB = 1024
RESET = "\033[0m"
UPDATE_CHECK_INTERVAL = 300
UPDATE_STATE_PROBE_INTERVAL = 5.0
REPO_CHECK_INTERVAL = 3 * 60 * 60
REPO_CHECK_RETRY_INTERVAL = 30 * 60
REPO_CHECK_BUSY_RETRY_INTERVAL = 60
REPO_CHECK_TIMEOUT = 120
REPO_REFRESH_SUCCESS = "success"
REPO_REFRESH_FAILURE = "failure"
REPO_REFRESH_BUSY = "busy"
REPO_REFRESH_NEEDED = "refresh_needed"
PROCESS_CHECK_INTERVAL = 5
PROCESS_RANK_LIMIT = 5
APT_DPKG_STATUS_PATH = Path("/var/lib/dpkg/status")
APT_LISTS_PATH = Path("/var/lib/apt/lists")
APT_SOURCES_LIST_PATH = Path("/etc/apt/sources.list")
APT_SOURCES_LIST_D_PATH = Path("/etc/apt/sources.list.d")
APT_TRUSTED_GPG_PATH = Path("/etc/apt/trusted.gpg")
APT_TRUSTED_GPG_D_PATH = Path("/etc/apt/trusted.gpg.d")

UNICODE_GLYPHS = {
    "top_left": "╭", "top_right": "╮", "bottom_left": "╰", "bottom_right": "╯",
    "tee_left": "├", "tee_right": "┤", "vertical": "│", "horizontal": "─",
    "bar_filled": "█", "bar_empty": "░", "sparkline": "▁▂▃▄▅▆▇█",
    "bullet": " • ", "ellipsis": "…", "temperature_unit": "°C",
}
# The kernel Linux console commonly supports the traditional square box set and
# full/shaded bars, but not the eighth-height Unicode blocks used by sparklines.
# Keep this separate from the fully ASCII set so local-console users retain a
# proper dashboard frame without affecting terminal emulators or SSH sessions.
LINUX_CONSOLE_GLYPHS = {
    "top_left": "┌", "top_right": "┐", "bottom_left": "└", "bottom_right": "┘",
    "tee_left": "├", "tee_right": "┤", "vertical": "│", "horizontal": "─",
    "bar_filled": "█", "bar_empty": "░", "sparkline": "░░▒▒▓▓██",
    "bullet": " • ", "ellipsis": "…", "temperature_unit": "°C",
}
ASCII_GLYPHS = {
    "top_left": "+", "top_right": "+", "bottom_left": "+", "bottom_right": "+",
    "tee_left": "+", "tee_right": "+", "vertical": "|", "horizontal": "-",
    "bar_filled": "#", "bar_empty": ".", "sparkline": "._:-=+*@",
    "bullet": " - ", "ellipsis": ">", "temperature_unit": "C",
}
GLYPHS = UNICODE_GLYPHS.copy()

THEMES = {
    "default": {
        "green": "\033[92m",
        "yellow": "\033[93m",
        "red": "\033[91m",
        "cyan": "\033[96m",
        "blue": "\033[94m",
        "magenta": "\033[95m",
        "white": "\033[97m",
        "bold_cyan": "\033[96;1m",
        "dim": "\033[38;5;245m",
    },
    "girly": {
        "green": "\033[38;5;218m",
        "yellow": "\033[38;5;225m",
        "red": "\033[38;5;211m",
        "cyan": "\033[38;5;219m",
        "blue": "\033[38;5;218m",
        "magenta": "\033[38;5;213m",
        "white": "\033[97m",
        "bold_cyan": "\033[38;5;219;1m",
        "dim": "\033[2m",
    },
    "wasteland": {
        "green": "\033[38;5;101m",
        "yellow": "\033[38;5;136m",
        "red": "\033[38;5;166m",
        "cyan": "\033[38;5;101m",
        "blue": "\033[38;5;67m",
        "magenta": "\033[38;5;95m",
        "white": "\033[38;5;180m",
        "bold_cyan": "\033[38;5;143;1m",
        "dim": "\033[38;5;239m",
    },
    "ocean": {
        "green": "\033[38;5;86m",
        "yellow": "\033[38;5;117m",
        "red": "\033[38;5;203m",
        "cyan": "\033[38;5;51m",
        "blue": "\033[38;5;33m",
        "magenta": "\033[38;5;99m",
        "white": "\033[97m",
        "bold_cyan": "\033[38;5;45;1m",
        "dim": "\033[38;5;244m",
    },
    "matrix": {
        "green": "\033[38;5;46m",
        "yellow": "\033[38;5;118m",
        "red": "\033[38;5;196m",
        "cyan": "\033[38;5;82m",
        "blue": "\033[38;5;22m",
        "magenta": "\033[38;5;34m",
        "white": "\033[38;5;120m",
        "bold_cyan": "\033[38;5;46;1m",
        "dim": "\033[38;5;238m",
    },
    "lava": {
        "green": "\033[38;5;208m",
        "yellow": "\033[38;5;214m",
        "red": "\033[38;5;196m",
        "cyan": "\033[38;5;203m",
        "blue": "\033[38;5;88m",
        "magenta": "\033[38;5;166m",
        "white": "\033[38;5;230m",
        "bold_cyan": "\033[38;5;202;1m",
        "dim": "\033[38;5;238m",
    },
    "mono": {
        "green": "\033[38;5;252m",
        "yellow": "\033[38;5;250m",
        "red": "\033[1;97m",
        "cyan": "\033[38;5;248m",
        "blue": "\033[38;5;242m",
        "magenta": "\033[38;5;255m",
        "white": "\033[97m",
        "bold_cyan": "\033[1;97m",
        "dim": "\033[38;5;240m",
    },
    "amber": {
        "green": "\033[38;5;214m",
        "yellow": "\033[38;5;220m",
        "red": "\033[38;5;202m",
        "cyan": "\033[38;5;180m",
        "blue": "\033[38;5;172m",
        "magenta": "\033[38;5;179m",
        "white": "\033[38;5;230m",
        "bold_cyan": "\033[38;5;222;1m",
        "dim": "\033[38;5;240m",
    },
    "crt": {
        "green": "\033[38;5;120m",
        "yellow": "\033[38;5;156m",
        "red": "\033[38;5;203m",
        "cyan": "\033[38;5;84m",
        "blue": "\033[38;5;77m",
        "magenta": "\033[38;5;114m",
        "white": "\033[38;5;194m",
        "bold_cyan": "\033[38;5;120;1m",
        "dim": "\033[38;5;239m",
    },
    "vaulttec": {
        "green": "\033[38;5;226m",
        "yellow": "\033[38;5;220m",
        "red": "\033[38;5;196m",
        "cyan": "\033[38;5;39m",
        "blue": "\033[38;5;27m",
        "magenta": "\033[38;5;179m",
        "white": "\033[38;5;230m",
        "bold_cyan": "\033[38;5;39;1m",
        "dim": "\033[38;5;240m",
    },
    "synthwave": {
        "green": "\033[38;5;141m",
        "yellow": "\033[38;5;219m",
        "red": "\033[38;5;198m",
        "cyan": "\033[38;5;51m",
        "blue": "\033[38;5;99m",
        "magenta": "\033[38;5;201m",
        "white": "\033[38;5;225m",
        "bold_cyan": "\033[38;5;117;1m",
        "dim": "\033[38;5;60m",
    },
    "ice": {
        "green": "\033[38;5;123m",
        "yellow": "\033[38;5;159m",
        "red": "\033[38;5;167m",
        "cyan": "\033[38;5;87m",
        "blue": "\033[38;5;111m",
        "magenta": "\033[38;5;147m",
        "white": "\033[38;5;231m",
        "bold_cyan": "\033[38;5;123;1m",
        "dim": "\033[38;5;250m",
    },
    "biohazard": {
        "green": "\033[38;5;154m",
        "yellow": "\033[38;5;190m",
        "red": "\033[38;5;196m",
        "cyan": "\033[38;5;148m",
        "blue": "\033[38;5;58m",
        "magenta": "\033[38;5;214m",
        "white": "\033[38;5;230m",
        "bold_cyan": "\033[38;5;190;1m",
        "dim": "\033[38;5;239m",
    },
    "raspberrypi": {
        "green": "\033[38;5;76m",
        "yellow": "\033[97m",
        "red": "\033[38;5;161m",
        "cyan": "\033[38;5;161m",
        "blue": "\033[38;5;76m",
        "magenta": "\033[38;5;168m",
        "white": "\033[97m",
        "bold_cyan": "\033[38;5;161;1m",
        "dim": "\033[2m",
    },
    "bubblegum": {
        "green": "\033[38;5;218m",      # Trans Pink
        "yellow": "\033[38;5;255m",     # White
        "red": "\033[38;5;255m",        # White Accent
        "cyan": "\033[38;5;123m",       # Light Blue
        "blue": "\033[38;5;159m",       # Trans Blue
        "magenta": "\033[38;5;225m",    # Pastel Pink
        "white": "\033[97m",            # Bright White
        "bold_cyan": "\033[1;38;5;123m",
        "dim": "\033[38;5;251m",
    }
}

COLORS = THEMES["default"].copy()


def apply_theme(theme_name):
    global COLORS
    COLORS = THEMES.get(theme_name, THEMES["default"]).copy()


def disable_colors():
    global COLORS, RESET
    COLORS = {key: "" for key in THEMES["default"].keys()}
    RESET = ""


def configure_glyphs(mode="auto"):
    """Select glyphs that the active terminal can render reliably."""
    global GLYPHS
    encoding = (getattr(sys.stdout, "encoding", None) or "").lower()
    utf8_output = "utf" in encoding
    model = detect_pi_model().lower() if mode == "auto" else ""
    local_pi_zero = "pi zero" in model and not os.environ.get("SSH_CONNECTION")
    if mode == "ascii" or (mode == "auto" and not utf8_output):
        selected = ASCII_GLYPHS
    elif mode == "auto" and local_pi_zero:
        selected = LINUX_CONSOLE_GLYPHS
    else:
        selected = UNICODE_GLYPHS
    GLYPHS = selected.copy()

class SystemState:
    def __init__(self, interface=None, refresh_interval=1.0, repo_check=False):
        self.net_sample = None
        self.disk_sample = None
        self.alert_session = None
        self.disk_raw_sample = None
        self.disk_write_verified = False
        self.health_history = deque(maxlen=60)
        self.health_total = 0.0
        self.health_sample_count = 0
        self.network_interface = interface
        self.interface_locked = interface is not None
        self.throttle_occurred_latch = False
        self.history = {
            "cpu": deque(maxlen=60),
            "ram": deque(maxlen=60),
            "temp": deque(maxlen=60),
            "net": deque(maxlen=60),
            "health": deque(maxlen=60),
        }
        self.active_alerts = []
        self.session_alert_counts = {}
        self.event_log_path = default_log_path()
        self.last_top_cpu_process = "N/A"
        self.last_top_mem_process = "N/A"
        self.last_process_check = 0
        self._doctor_processes = False
        self._balanced_live = False
        self._balanced_disk_free = None
        self._balanced_leaders = ((None, "N/A"), (None, "N/A"))
        self._balanced_cpu_primed = False
        self._balanced_sample_failed = False
        self._process_attempt_at = None
        self._process_sample_at = None
        self._process_sample_failed = False
        self._process_rankings = ()
        self.pi_model = detect_pi_model()
        self.update_count = None
        self.updates_status = "Checking..."
        self.last_update_check = 0
        self.update_check_running = False
        self.last_update_state_probe = 0.0
        self.package_state_signature = None
        self.update_refresh_requested = False
        self.update_lock = threading.Lock()
        self.pi_monitor = PiMonitor(refresh_interval)
        self.pi_monitor.start()
        self.hailo_monitor = HailoMonitor()
        self.hailo_monitor.start()
        self.repo_check_monitor = RepoCheckMonitor() if repo_check else None
        if self.repo_check_monitor:
            self.repo_check_monitor.start()

def default_log_path():
    home = Path.home()
    return home / ".local" / "state" / "systempi" / "events.log"

def package_state_signature(status_path=APT_DPKG_STATUS_PATH, lists_path=APT_LISTS_PATH):
    try:
        status = status_path.stat()
    except OSError:
        return None

    list_entries = []
    try:
        with os.scandir(lists_path) as entries:
            for entry in entries:
                if entry.name in ("lock", "partial"):
                    continue
                try:
                    if entry.is_dir(follow_symlinks=False):
                        continue
                    stat_result = entry.stat(follow_symlinks=False)
                except OSError:
                    continue
                list_entries.append((
                    entry.name,
                    stat_result.st_mtime_ns,
                    stat_result.st_size,
                ))
    except OSError:
        return None

    return (
        (status.st_mtime_ns, status.st_size),
        tuple(sorted(list_entries)),
    )


def run_text_command(args, timeout=10):
    result = subprocess.run(
        args,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        timeout=timeout,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(f"command failed: {args[0]}")
    return result.stdout


def determine_relevant_apt_architectures(command_runner=run_text_command):
    native = command_runner(["dpkg", "--print-architecture"]).strip()
    foreign = [
        line.strip()
        for line in command_runner(["dpkg", "--print-foreign-architectures"]).splitlines()
        if line.strip()
    ]

    try:
        installed_arches = {
            line.strip()
            for line in command_runner(["dpkg-query", "-W", "-f=${Architecture}\\n"]).splitlines()
            if line.strip()
        }
    except Exception:
        installed_arches = None

    architectures = [native]
    for arch in foreign:
        if installed_arches is None or arch in installed_arches:
            architectures.append(arch)
    return list(dict.fromkeys(architectures))


def iter_source_config_files(
    sources_list=None,
    sources_dir=None,
    trusted_gpg=None,
    trusted_dir=None,
):
    sources_list = sources_list or APT_SOURCES_LIST_PATH
    sources_dir = sources_dir or APT_SOURCES_LIST_D_PATH
    trusted_gpg = trusted_gpg or APT_TRUSTED_GPG_PATH
    trusted_dir = trusted_dir or APT_TRUSTED_GPG_D_PATH
    if sources_list.exists():
        yield sources_list
    if sources_dir.exists():
        for pattern in ("*.list", "*.sources"):
            for path in sorted(sources_dir.glob(pattern)):
                if path.is_file():
                    yield path
    if trusted_gpg.exists():
        yield trusted_gpg
    if trusted_dir.exists():
        for path in sorted(trusted_dir.iterdir()):
            if path.is_file():
                yield path


def signed_by_paths_from_text(text):
    paths = set()
    field = None
    values = []

    def add_deb822_field():
        if field == "signed-by" and not any(
            "-----BEGIN PGP PUBLIC KEY BLOCK-----" in value for value in values
        ):
            paths.update(Path(token) for value in values
                         for token in value.split() if token.startswith("/"))

    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            continue
        if stripped and line[0].isspace() and field is not None:
            if field == "signed-by":
                values.append(stripped)
            continue

        add_deb822_field()
        field, values = None, []
        match = re.fullmatch(r"([^\s:#]+):[ \t]*(.*)", line)
        if match:
            field = match[1].lower()
            if field == "signed-by":
                values.append(match[2])
            continue

        match = re.match(r"deb(?:-src)?\s+\[([^\]]*)\](?:\s|$)", stripped.split("#", 1)[0])
        if match:
            for option in match[1].split():
                key, equals, value = option.partition("=")
                if equals and key.lower() == "signed-by":
                    paths.update(Path(token) for token in value.split(",") if token.startswith("/"))

    add_deb822_field()
    return paths


def hash_file_into(digest, path):
    digest.update(str(path).encode("utf-8", errors="surrogateescape"))
    digest.update(b"\0")
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    digest.update(b"\0")


def source_configuration_signature(architectures):
    digest = hashlib.sha256()
    digest.update(",".join(architectures).encode("utf-8"))
    digest.update(b"\0")

    paths = set(iter_source_config_files())
    for path in list(paths):
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None
        paths.update(signed_by_paths_from_text(text))

    for path in sorted(paths, key=lambda item: str(item)):
        try:
            if path.is_file():
                hash_file_into(digest, path)
        except OSError:
            return None
    return digest.hexdigest()


def repo_check_cache_root():
    return Path.home() / ".cache" / "systempi" / "apt"


def repo_status_from_count(count):
    return "Up to date" if count == 0 else f"{count} available"


def parse_utc_timestamp(value):
    try:
        if value.endswith("Z"):
            value = value[:-1] + "+00:00"
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None:
            return None
        return parsed.astimezone(timezone.utc)
    except (AttributeError, TypeError, ValueError, OverflowError):
        return None


def format_repo_age(success_utc, now=None):
    parsed = parse_utc_timestamp(success_utc)
    if parsed is None:
        return "unknown"
    now = now or datetime.now(timezone.utc)
    seconds = max(0, int((now - parsed).total_seconds()))
    if seconds < 3600:
        return f"{max(1, seconds // 60)}m"
    return f"{seconds // 3600}h"


def repo_cached_status(count, success_utc):
    return f"{count} cached, {format_repo_age(success_utc)} old"


def atomic_write_json(path, payload):
    tmp_path = path.with_name(f"{path.name}.tmp.{os.getpid()}.{time.monotonic_ns()}")
    with open(tmp_path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, sort_keys=True)
        fh.write("\n")
    os.replace(tmp_path, path)


def load_repo_result(generation_path):
    try:
        with open(generation_path / "result.json", "r", encoding="utf-8") as fh:
            payload = json.load(fh)
    except (OSError, ValueError, RecursionError):
        return None

    if not isinstance(payload, dict):
        return None
    schema = payload.get("schema")
    if type(schema) is not int or schema != 1:
        return None
    count = payload.get("update_count")
    if type(count) is not int or count < 0:
        return None
    success_utc = payload.get("success_utc")
    if not isinstance(success_utc, str) or parse_utc_timestamp(success_utc) is None:
        return None
    signature = payload.get("source_signature")
    architectures = payload.get("architectures")
    if not isinstance(signature, str) or not isinstance(architectures, list):
        return None
    if not all(isinstance(arch, str) for arch in architectures):
        return None
    return payload


def current_generation_path(cache_root):
    marker = cache_root / "current"
    try:
        target = os.readlink(marker)
    except OSError:
        return None
    path = (cache_root / target).resolve()
    generations = (cache_root / "generations").resolve()
    try:
        path.relative_to(generations)
    except ValueError:
        return None
    return path if path.is_dir() else None


def ensure_generation_layout(generation_path):
    for path in (
        generation_path / "state" / "lists" / "partial",
        generation_path / "cache" / "archives" / "partial",
        generation_path / "etc" / "apt.conf.d",
    ):
        path.mkdir(parents=True, exist_ok=True)


def repo_generation_matches(generation_path, source_signature, architectures):
    result = load_repo_result(generation_path)
    return (
        result is not None
        and result["source_signature"] == source_signature
        and result["architectures"] == architectures
    )


def copy_repo_list_tree(source_path, destination_path):
    destination_path.mkdir(parents=True, exist_ok=True)
    try:
        entries = list(os.scandir(source_path))
    except OSError:
        return

    for entry in entries:
        if entry.name in ("lock", "partial"):
            continue
        destination_entry = destination_path / entry.name
        try:
            if entry.is_dir(follow_symlinks=False):
                copy_repo_list_tree(Path(entry.path), destination_entry)
            elif entry.is_file(follow_symlinks=False):
                shutil.copy2(entry.path, destination_entry, follow_symlinks=False)
        except OSError:
            continue


def seed_generation_lists(source_generation, staging_generation):
    source_lists = source_generation / "state" / "lists"
    staging_lists = staging_generation / "state" / "lists"
    if not source_lists.is_dir():
        return False

    copy_repo_list_tree(source_lists, staging_lists)
    partial_path = staging_lists / "partial"
    shutil.rmtree(partial_path, ignore_errors=True)
    partial_path.mkdir(parents=True, exist_ok=True)
    lock_path = staging_lists / "lock"
    try:
        lock_path.unlink()
    except FileNotFoundError:
        pass
    except OSError:
        return False
    return True


def write_repo_apt_config(generation_path, architectures):
    apt_conf = generation_path / "etc" / "apt.conf"
    lines = [
        "#clear APT::Update::Post-Invoke-Success;",
        "#clear APT::Update::Post-Invoke;",
        "#clear DPkg::Post-Invoke;",
        "#clear DPkg::Pre-Install-Pkgs;",
        "#clear APT::Architectures;",
        f'APT::Architecture "{architectures[0]}";',
        "APT::Architectures {",
    ]
    lines.extend(f'    "{arch}";' for arch in architectures)
    lines.extend([
        "};",
        'Acquire::Languages { "none"; };',
        'Acquire::GzipIndexes "true";',
        'Dir::Cache::pkgcache "";',
        'Dir::Cache::srcpkgcache "";',
        'APT::Sandbox::User "";',
        'APT::Update::Error-Mode "any";',
    ])
    apt_conf.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return apt_conf


def repo_apt_options(generation_path):
    apt_conf = generation_path / "etc" / "apt.conf"
    return [
        "-c", str(apt_conf),
        "-o", f"Dir::State={generation_path / 'state'}",
        "-o", "Dir::State::lists=lists",
        "-o", f"Dir::Cache={generation_path / 'cache'}",
        "-o", "Dir::Cache::archives=archives",
        "-o", f"Dir::State::status={APT_DPKG_STATUS_PATH}",
        "-o", f"Dir::Etc::sourcelist={APT_SOURCES_LIST_PATH}",
        "-o", f"Dir::Etc::sourceparts={APT_SOURCES_LIST_D_PATH}",
        "-o", f"Dir::Etc::parts={generation_path / 'etc' / 'apt.conf.d'}",
        "-o", f"Dir::Etc::trusted={APT_TRUSTED_GPG_PATH}",
        "-o", f"Dir::Etc::trustedparts={APT_TRUSTED_GPG_D_PATH}",
    ]


def repo_apt_update_command(generation_path):
    return ["apt-get"] + repo_apt_options(generation_path) + ["update"]


def repo_apt_list_command(generation_path):
    return ["apt"] + repo_apt_options(generation_path) + ["list", "--upgradable"]


def repo_group_is_owned(proc):
    # Auto-reaping or a custom SIGCHLD handler may release the child PID.
    if proc.returncode is not None or signal.getsignal(signal.SIGCHLD) != signal.SIG_DFL:
        return False
    try:
        # This worker is the sole waiter. Keep the child PID reserved even
        # when the leader exits before its helpers close their inherited pipes.
        os.waitid(os.P_PID, proc.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
    except OSError:
        return False
    return True


def terminate_process_group(proc):
    if not repo_group_is_owned(proc):
        return
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    except OSError:
        pass

    # Neither poll nor wait here: reaping an exited leader could let another
    # group reuse this ID before escalation.
    time.sleep(0.4)
    if repo_group_is_owned(proc):
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            pass


def finish_repo_process(proc):
    terminate_process_group(proc)
    try:
        return proc.communicate(timeout=0.6)
    except (subprocess.TimeoutExpired, OSError, ValueError):
        # An escaped helper or uninterruptible process may still hold a pipe.
        return "", ""
    finally:
        for pipe in (proc.stdout, proc.stderr):
            if pipe is not None and not pipe.closed:
                try:
                    pipe.close()
                except OSError:
                    pass
        if proc.returncode is None:
            try:
                proc.wait(timeout=0.4)
            except (subprocess.TimeoutExpired, OSError):
                pass


def run_repo_process(args, stop_event, timeout):
    proc = subprocess.Popen(
        args,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    deadline = time.monotonic() + timeout
    while True:
        cancelled = stop_event.is_set()
        remaining = deadline - time.monotonic()
        timed_out = not cancelled and remaining <= 0
        if cancelled or timed_out:
            stdout, stderr = finish_repo_process(proc)
            return proc.returncode or 1, stdout, stderr, timed_out, cancelled

        try:
            stdout, stderr = proc.communicate(timeout=min(0.2, remaining))
        except subprocess.TimeoutExpired:
            continue
        except (OSError, ValueError):
            finish_repo_process(proc)
            raise

        # A completed child may have been reaped by communicate. Apply the
        # deadline and stop flag without signalling its old process group.
        cancelled = stop_event.is_set()
        timed_out = not cancelled and time.monotonic() >= deadline
        return (proc.returncode or int(cancelled or timed_out),
                stdout, stderr, timed_out, cancelled)


class RepoCheckMonitor:
    """Refresh private repository metadata for optional Doctor repo checks."""

    def __init__(
        self,
        cache_root=None,
        interval=REPO_CHECK_INTERVAL,
        retry_interval=REPO_CHECK_RETRY_INTERVAL,
        timeout=REPO_CHECK_TIMEOUT,
        command_runner=run_repo_process,
    ):
        self.cache_root = cache_root or repo_check_cache_root()
        self.interval = interval
        self.retry_interval = retry_interval
        self.timeout = timeout
        self.command_runner = command_runner
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread = None
        self._count = None
        self._success_utc = None
        self._had_failure = False
        self._status = "Checking..."
        self._refreshing = False
        self._local_recount_requested = False
        self._architectures = []
        self._source_signature = None
        self._load_initial_state()

    def _load_initial_state(self):
        try:
            self._architectures = determine_relevant_apt_architectures()
            self._source_signature = source_configuration_signature(self._architectures)
            result = self._load_current_result()
        except Exception:
            result = None

        if result:
            with self._lock:
                self._count = result["update_count"]
                self._success_utc = result["success_utc"]
                self._status = repo_status_from_count(self._count)

    def _load_current_result(self):
        generation = current_generation_path(self.cache_root)
        if generation is None:
            return None
        result = load_repo_result(generation)
        if not result:
            return None
        if result["source_signature"] != self._source_signature:
            return None
        if result["architectures"] != self._architectures:
            return None
        return result

    def start(self):
        # The worker creates the private cache under its normal retry policy.
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def get_status(self):
        with self._lock:
            if self._refreshing:
                return "Checking..."
            if self._count is None:
                return self._status
            if self._had_failure or self._local_recount_requested:
                return repo_cached_status(self._count, self._success_utc)
            parsed = parse_utc_timestamp(self._success_utc)
            if parsed is not None:
                age = (datetime.now(timezone.utc) - parsed).total_seconds()
                if age > self.interval:
                    return repo_cached_status(self._count, self._success_utc)
            return repo_status_from_count(self._count)

    def stop(self):
        self._stop.set()
        self._wake.set()
        if self._thread:
            self._thread.join(timeout=3)

    def request_local_recount(self):
        with self._lock:
            self._local_recount_requested = True
        self._wake.set()

    def _run(self):
        next_refresh_at = time.monotonic()
        next_recount_at = next_refresh_at
        busy_retry = min(REPO_CHECK_BUSY_RETRY_INTERVAL, self.retry_interval)
        while not self._stop.is_set():
            now = time.monotonic()
            with self._lock:
                wake_at = next_refresh_at
                if self._local_recount_requested:
                    wake_at = min(wake_at, next_recount_at)

            self._wake.wait(max(0, wake_at - now))
            self._wake.clear()
            if self._stop.is_set():
                break

            now = time.monotonic()
            full_refresh = now >= next_refresh_at
            with self._lock:
                pending = self._local_recount_requested
                if not full_refresh and not (pending and now >= next_recount_at):
                    continue
                # Consume only the work this attempt can satisfy. New requests
                # raised during the operation remain set for the next pass.
                self._local_recount_requested = False
                self._refreshing = True

            try:
                if full_refresh:
                    result = self._refresh_once()
                else:
                    result = self._recount_current_generation()
            except OSError:
                result = REPO_REFRESH_FAILURE

            now = time.monotonic()
            with self._lock:
                self._refreshing = False
                if result == REPO_REFRESH_SUCCESS:
                    next_recount_at = now
                    if full_refresh:
                        self._had_failure = False
                        next_refresh_at = now + self.interval
                    continue

                # Restore consumed work on unsuccessful full refreshes.
                # Failed or busy recounts always have an outstanding request.
                self._local_recount_requested |= pending
                if result == REPO_REFRESH_NEEDED:
                    next_refresh_at = now
                    # Only a successful full refresh can satisfy recount work
                    # against the new configuration.
                    next_recount_at = math.inf
                    continue

                delay = busy_retry if result == REPO_REFRESH_BUSY else self.retry_interval
                if full_refresh:
                    next_refresh_at = now + delay
                    if result == REPO_REFRESH_FAILURE:
                        self._had_failure = True
                else:
                    next_recount_at = now + delay
                if result == REPO_REFRESH_FAILURE and self._count is None:
                    self._status = "Check failed"

    def _acquire_refresh_lock(self):
        self.cache_root.mkdir(parents=True, exist_ok=True)
        lock_file = open(self.cache_root / "repo-check.lock", "a", encoding="utf-8")
        try:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            lock_file.close()
            return None
        except OSError:
            lock_file.close()
            raise
        return lock_file

    def _recount_current_generation(self):
        if shutil.which("apt") is None:
            return REPO_REFRESH_FAILURE

        lock_file = self._acquire_refresh_lock()
        if lock_file is None:
            return REPO_REFRESH_BUSY

        try:
            generation_path = current_generation_path(self.cache_root)
            result = load_repo_result(generation_path) if generation_path is not None else None
            if not result:
                with self._lock:
                    self._count = None
                    self._success_utc = None
                return REPO_REFRESH_FAILURE

            architectures = determine_relevant_apt_architectures()
            source_signature = source_configuration_signature(architectures)
            if not source_signature:
                return REPO_REFRESH_FAILURE

            generation_matches = (
                result["source_signature"] == source_signature
                and result["architectures"] == architectures
            )
            with self._lock:
                if (not generation_matches or self._source_signature != source_signature
                        or self._architectures != architectures):
                    self._count = None
                    self._success_utc = None
                    self._status = "Checking..."
            if not generation_matches:
                return REPO_REFRESH_NEEDED

            list_rc, stdout, _, timed_out, cancelled = self.command_runner(
                repo_apt_list_command(generation_path),
                self._stop,
                self.timeout,
            )
            if list_rc != 0 or timed_out or cancelled:
                return REPO_REFRESH_FAILURE

            upgradable = [
                line for line in stdout.splitlines()
                if line and not line.startswith("Listing") and "/" in line
            ]
            updated_result = dict(result)
            updated_result["update_count"] = len(upgradable)
            atomic_write_json(generation_path / "result.json", updated_result)

            with self._lock:
                self._architectures = architectures
                self._source_signature = source_signature
                self._count = updated_result["update_count"]
                self._success_utc = updated_result["success_utc"]
                self._status = repo_status_from_count(self._count)
            return REPO_REFRESH_SUCCESS
        except Exception:
            return REPO_REFRESH_FAILURE
        finally:
            lock_file.close()  # Closing the sole descriptor releases flock.

    def _refresh_once(self):
        if shutil.which("apt-get") is None or shutil.which("apt") is None:
            return REPO_REFRESH_FAILURE

        lock_file = self._acquire_refresh_lock()
        if lock_file is None:
            return REPO_REFRESH_BUSY

        generation_path = None
        generation_finalized = False
        try:
            previous_path = current_generation_path(self.cache_root)
            architectures = determine_relevant_apt_architectures()
            source_signature = source_configuration_signature(architectures)
            if not source_signature:
                return REPO_REFRESH_FAILURE

            with self._lock:
                config_changed = (
                    self._count is not None
                    and (
                        self._source_signature != source_signature
                        or self._architectures != architectures
                    )
                )
                if config_changed:
                    self._count = None
                    self._success_utc = None
                    self._status = "Checking..."
                self._architectures = architectures
                self._source_signature = source_signature

            seed_from_previous = (
                previous_path is not None
                and repo_generation_matches(previous_path, source_signature, architectures)
            )

            generations = self.cache_root / "generations"
            generations.mkdir(parents=True, exist_ok=True)
            generation_id = (
                datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
                + f"-{os.getpid()}-{time.monotonic_ns()}"
            )
            generation_path = generations / generation_id
            ensure_generation_layout(generation_path)
            if seed_from_previous:
                seed_generation_lists(previous_path, generation_path)
            write_repo_apt_config(generation_path, architectures)

            update_rc, _, _, timed_out, cancelled = self.command_runner(
                repo_apt_update_command(generation_path),
                self._stop,
                self.timeout,
            )
            if update_rc != 0 or timed_out or cancelled:
                return REPO_REFRESH_FAILURE

            list_rc, stdout, _, timed_out, cancelled = self.command_runner(
                repo_apt_list_command(generation_path),
                self._stop,
                self.timeout,
            )
            if list_rc != 0 or timed_out or cancelled:
                return REPO_REFRESH_FAILURE

            upgradable = [
                line for line in stdout.splitlines()
                if line and not line.startswith("Listing") and "/" in line
            ]
            success_utc = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
            result = {
                "schema": 1,
                "success_utc": success_utc,
                "update_count": len(upgradable),
                "source_signature": source_signature,
                "architectures": architectures,
            }
            atomic_write_json(generation_path / "result.json", result)
            self._switch_current_generation(generation_path)
            generation_finalized = True
            self._prune_generations(current=generation_path, previous=previous_path)
            with self._lock:
                self._architectures = architectures
                self._source_signature = source_signature
                self._count = result["update_count"]
                self._success_utc = success_utc
                self._status = repo_status_from_count(self._count)
            return REPO_REFRESH_SUCCESS
        except Exception:
            return REPO_REFRESH_FAILURE
        finally:
            try:
                if generation_path is not None and not generation_finalized:
                    shutil.rmtree(generation_path, ignore_errors=True)
            finally:
                lock_file.close()

    def _switch_current_generation(self, generation_path):
        relative_target = Path("generations") / generation_path.name
        tmp_link = self.cache_root / f"current.tmp.{os.getpid()}.{time.monotonic_ns()}"
        os.symlink(relative_target, tmp_link)
        os.replace(tmp_link, self.cache_root / "current")

    def _prune_generations(self, current=None, previous=None):
        keep = {path.name for path in (current, previous) if path is not None}
        generations = self.cache_root / "generations"
        try:
            entries = list(generations.iterdir())
        except OSError:
            return
        for entry in entries:
            if entry.name not in keep and entry.is_dir():
                shutil.rmtree(entry, ignore_errors=True)


def run_vcgencmd(args, stop_event=None):
    proc = None
    try:
        proc = subprocess.Popen(
            ["vcgencmd"] + args,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
        )
        deadline = time.monotonic() + 2
        while proc.poll() is None:
            if stop_event is not None and stop_event.wait(0.05):
                proc.terminate()
                try:
                    proc.wait(timeout=0.2)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
                return None
            if time.monotonic() >= deadline:
                proc.kill()
                proc.wait()
                return None
            if stop_event is None:
                time.sleep(0.05)

        stdout, _ = proc.communicate()
        if proc.returncode != 0 or (stop_event is not None and stop_event.is_set()):
            return None
        return stdout.strip()
    except Exception:
        if proc is not None and proc.poll() is None:
            try:
                proc.kill()
                proc.wait()
            except Exception:
                pass
        return None

def run_package_update_check(state):
    try:
        if shutil.which("apt") is None:
            with state.update_lock:
                state.update_count = None
                state.updates_status = "apt unavailable"
                state.update_check_running = False
            return

        result = subprocess.run(
            ["apt", "list", "--upgradable"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=30,
            check=False,
        )

        if result.returncode != 0:
            raise RuntimeError("apt update check failed")

        upgradable = [
            line for line in result.stdout.splitlines()
            if line and not line.startswith("Listing") and "/" in line
        ]

        with state.update_lock:
            state.update_count = len(upgradable)
            state.updates_status = (
                "Up to date"
                if state.update_count == 0
                else f"{state.update_count} available"
            )
            state.update_check_running = False

    except Exception:
        with state.update_lock:
            state.update_count = None
            state.updates_status = "Check failed"
            state.update_check_running = False


def refresh_package_update_status(state):
    now = time.monotonic()
    should_probe = False
    package_state_changed = False

    with state.update_lock:
        if now - state.last_update_state_probe >= UPDATE_STATE_PROBE_INTERVAL:
            state.last_update_state_probe = now
            should_probe = True

    if should_probe:
        signature = package_state_signature()
        if signature is not None:
            with state.update_lock:
                if state.package_state_signature is None:
                    state.package_state_signature = signature
                elif signature != state.package_state_signature:
                    state.package_state_signature = signature
                    state.update_refresh_requested = True
                    package_state_changed = True

    if package_state_changed and state.repo_check_monitor:
        state.repo_check_monitor.request_local_recount()

    with state.update_lock:
        if state.update_check_running:
            return

        interval_elapsed = (
            state.last_update_check == 0
            or now - state.last_update_check >= UPDATE_CHECK_INTERVAL
        )
        if not interval_elapsed and not state.update_refresh_requested:
            return

        state.update_refresh_requested = False
        state.last_update_check = now
        state.updates_status = "Checking..."
        state.update_check_running = True

    threading.Thread(
        target=run_package_update_check,
        args=(state,),
        daemon=True,
    ).start()

class HailoMonitor:
    """Background thread that keeps hailortcli monitor running and caches the latest NPU stats."""

    _HEADER_RE = re.compile(r"NNC Utilization")
    _DATA_RE = re.compile(
        r"pci/[\w:.]+\s+"          # device id
        r"\w+\s+"                   # architecture
        r"([\d.]+)\s+"              # nnc_util
        r"([\d.]+)\s+"              # cpu_util
        r"([\d.]+)\s+"              # ram_util
        r"(\d+)\s*/\s*(\d+)\s+"    # ram_used / ram_total
        r"([\d.]+)\s+"              # temp_c
        r"(\d+)"                    # voltage_mv
    )

    def __init__(self):
        self._stats = None
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None
        self.available = shutil.which("hailortcli") is not None

    def start(self):
        if not self.available:
            return
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self):
        master = None
        slave = None
        proc = None
        try:
            master, slave = pty.openpty()
            proc = subprocess.Popen(
                ["hailortcli", "monitor"],
                stdout=slave,
                stderr=slave,
            )
            os.close(slave)
            slave = None
            buf = b""
            while not self._stop.is_set():
                ready, _, _ = select.select([master], [], [], 0.2)
                # The monitor can exit while a descendant still holds the PTY.
                if proc.poll() is not None:
                    break
                if not ready:
                    continue
                try:
                    chunk = os.read(master, 4096)
                except OSError:
                    break
                if not chunk:
                    break
                buf += chunk
                # Strip ANSI escape sequences and scan completed lines
                text = re.sub(rb"\033\[[0-9;?]*[a-zA-Z]", b"", buf)
                lines = text.split(b"\n")
                buf = lines[-1]  # keep incomplete trailing chunk
                for raw in lines[:-1]:
                    line = raw.decode("utf-8", errors="replace").strip()
                    m = self._DATA_RE.search(line)
                    if m:
                        stats = {
                            "nnc_util":    float(m.group(1)),
                            "cpu_util":    float(m.group(2)),
                            "ram_util":    float(m.group(3)),
                            "ram_used_mb": int(m.group(4)),
                            "ram_total_mb":int(m.group(5)),
                            "temp_c":      float(m.group(6)),
                            "voltage_mv":  int(m.group(7)),
                        }
                        if not all(math.isfinite(value) for value in stats.values()):
                            return
                        with self._lock:
                            if not self._stop.is_set():
                                self._stats = stats
        except Exception:
            pass
        finally:
            # Invalidate before waiting for the child, even on EOF or a parse error.
            with self._lock:
                self._stats = None
            if slave is not None:
                try:
                    os.close(slave)
                except OSError:
                    pass
            if proc:
                try:
                    proc.terminate()
                    proc.wait(timeout=2)
                except Exception:
                    pass
            if master is not None:
                try:
                    os.close(master)
                except OSError:
                    pass

    def get_stats(self):
        with self._lock:
            return dict(self._stats) if self._stats else None

    def wait_ready(self, timeout=2.0):
        """Block until first stats arrive or timeout. No-op when unavailable."""
        if not self.available:
            return
        deadline = time.time() + timeout
        while time.time() < deadline:
            with self._lock:
                if self._stats is not None:
                    return
            time.sleep(0.05)

    def stop(self):
        self._stop.set()
        with self._lock:
            self._stats = None
        if self._thread:
            self._thread.join(timeout=3)


def get_pi_stats(stop_event=None):
    temp_out = run_vcgencmd(["measure_temp"], stop_event)
    if stop_event is not None and stop_event.is_set():
        return None, None, None
    freq_out = run_vcgencmd(["measure_clock", "arm"], stop_event)
    if stop_event is not None and stop_event.is_set():
        return None, None, None
    throttle_out = run_vcgencmd(["get_throttled"], stop_event)

    temperature = None
    frequency = None
    throttle = None

    match = re.fullmatch(r"temp=([+-]?[0-9]+(?:\.[0-9]+)?)'C", temp_out or "")
    if match:
        value = float(match.group(1))
        if math.isfinite(value):
            temperature = value

    match = re.fullmatch(r"frequency\([0-9]+\)=([0-9]+)", freq_out or "")
    if match:
        try:
            value = int(match.group(1))
            # The dashboard converts Hz to floating-point MHz.
            if math.isfinite(value / 1_000_000):
                frequency = value
        except (ValueError, OverflowError):
            pass

    match = re.fullmatch(r"throttled=0[xX]([0-9a-fA-F]+)", throttle_out or "")
    if match:
        value = int(match.group(1), 16)
        throttle = {
            "undervoltage": bool(value & 0x1),
            "freq_capped": bool(value & 0x2),
            "throttled": bool(value & 0x4),
            "soft_temp_limit": bool(value & 0x8),
            "undervoltage_occurred": bool(value & 0x10000),
            "freq_capped_occurred": bool(value & 0x20000),
            "throttling_occurred": bool(value & 0x40000),
            "soft_temp_limit_occurred": bool(value & 0x80000),
        }

    return temperature, frequency, throttle


class PiMonitor:
    """Collect Raspberry Pi firmware telemetry without blocking dashboard input."""

    def __init__(self, refresh_interval=1.0):
        self._stats = (None, None, None)
        self._last_success = (None, None, None)
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._ready = threading.Event()
        self._thread = None
        self.poll_interval = max(1.0, refresh_interval)
        self.stale_after = max(5.0, self.poll_interval * 3)
        self.available = shutil.which("vcgencmd") is not None

    def start(self):
        if not self.available:
            return
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self):
        while not self._stop.is_set():
            temperature, frequency, throttle = get_pi_stats(self._stop)
            if self._stop.is_set():
                break

            with self._lock:
                previous_temp, previous_freq, previous_throttle = self._stats
                temp_seen, freq_seen, throttle_seen = self._last_success
                now = time.monotonic()
                if temperature is not None:
                    previous_temp = temperature
                    temp_seen = now
                if frequency is not None:
                    previous_freq = frequency
                    freq_seen = now
                if throttle is not None:
                    previous_throttle = throttle
                    throttle_seen = now
                self._stats = (
                    previous_temp,
                    previous_freq,
                    previous_throttle,
                )
                self._last_success = (temp_seen, freq_seen, throttle_seen)
            self._ready.set()

            if self._stop.wait(self.poll_interval):
                break

    def get_stats(self):
        with self._lock:
            temperature, frequency, throttle = self._stats
            temp_seen, freq_seen, throttle_seen = self._last_success
            now = time.monotonic()
            return (
                temperature
                if temp_seen is not None and now - temp_seen <= self.stale_after
                else None,
                frequency
                if freq_seen is not None and now - freq_seen <= self.stale_after
                else None,
                dict(throttle)
                if (
                    throttle is not None
                    and throttle_seen is not None
                    and now - throttle_seen <= self.stale_after
                )
                else None,
            )

    def wait_ready(self, timeout=1.0):
        if self.available:
            self._ready.wait(timeout)

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=1)

def counter_rates(previous, current):
    if previous is None:
        return 0.0, 0.0
    elapsed = current[0] - previous[0]
    if not math.isfinite(elapsed) or elapsed <= 0:
        return 0.0, 0.0
    # The caller has already saved the new baseline, including any reset.
    return (max(0, current[1] - previous[1]) / 1024 / elapsed,
            max(0, current[2] - previous[2]) / 1024 / elapsed)


def get_network_usage(state):
    try:
        net = psutil.net_io_counters(pernic=True)
        previous_interface = state.network_interface

        if state.interface_locked:
            if state.network_interface not in net:
                state.net_sample = None
                return 0.0, 0.0
            stats = net[state.network_interface]
        else:
            # Select interface once (avoid lo)
            if state.network_interface is None:
                candidates = [
                    (iface, stats.bytes_sent + stats.bytes_recv)
                    for iface, stats in net.items()
                    if iface != "lo" and (stats.bytes_sent > 0 or stats.bytes_recv > 0)
                ]
                if candidates:
                    state.network_interface = max(candidates, key=lambda x: x[1])[0]

            if not state.network_interface or state.network_interface not in net:
                candidates = [(iface, s.bytes_sent + s.bytes_recv) for iface, s in net.items() if iface != "lo"]
                if not candidates:
                    state.net_sample = None
                    return 0.0, 0.0

                state.network_interface = max(candidates, key=lambda x: x[1])[0]

            stats = net[state.network_interface]

        previous = state.net_sample if state.network_interface == previous_interface else None
        state.net_sample = (time.monotonic(), stats.bytes_sent, stats.bytes_recv)
        return counter_rates(previous, state.net_sample)
    except Exception:
        state.net_sample = None
        return 0.0, 0.0


def disk_counter_snapshot():
    """The raw counters from psutil's just-completed nowrap sample, if exposed."""
    try:
        # psutil compensates for resets before returning the aggregate. Use
        # the same read's raw cache so validity adds no device reads.
        raw = psutil._common.wrap_numbers.cache_info()[0]["psutil.disk_io_counters"]
        # A device read reset has no bearing on the write observation.
        writes = {device: counters[3] for device, counters in raw.items()}
        return writes if all(type(value) is int and value >= 0 for value in writes.values()) else None
    except (AttributeError, KeyError, IndexError, TypeError):
        return None


def get_disk_io(state):
    tracking = getattr(state, "alert_session", None) is not None
    if tracking:
        state.disk_write_verified = False
        previous_raw = state.disk_raw_sample
        state.disk_raw_sample = None
    try:
        stats = psutil.disk_io_counters()
        if not stats:
            state.disk_sample = None
            return 0.0, 0.0

        previous = state.disk_sample
        state.disk_sample = (time.monotonic(), stats.read_bytes, stats.write_bytes)
        rates = counter_rates(previous, state.disk_sample)
    except Exception:
        state.disk_sample = None
        return 0.0, 0.0

    if tracking:
        raw = disk_counter_snapshot()
        state.disk_raw_sample = raw
        if previous is not None and previous_raw and raw and raw.keys() == previous_raw.keys():
            elapsed = state.disk_sample[0] - previous[0]
            state.disk_write_verified = (
                math.isfinite(elapsed) and elapsed > 0
                and state.disk_sample[2] >= previous[2]
                and all(previous_raw[device] <= raw[device] for device in raw)
            )
    return rates


def get_system_load_average():
    try:
        return os.getloadavg()
    except Exception:
        return (0.0, 0.0, 0.0)

def colorize(text, color):
    return f"{COLORS[color]}{text}{RESET}"

def severity_color(value, warning, critical, inverse=False):
    if inverse:
        if value >= warning:
            return "green"
        if value >= critical:
            return "yellow"
        return "red"

    if value < warning:
        return "green"
    if value < critical:
        return "yellow"
    return "red"

def status_badge(value, warning, critical, inverse=False):
    if inverse:
        if value >= warning:
            return "OK", "green"
        if value >= critical:
            return "WARN", "yellow"
        return "CRIT", "red"

    if value < warning:
        return "OK", "green"
    if value < critical:
        return "WARN", "yellow"
    return "CRIT", "red"

def percent_bar(value, width=18, warning=60, critical=85, inverse=False):
    value = max(0, min(100, value))
    filled = int(round((value / 100) * width))
    bar = GLYPHS["bar_filled"] * filled + GLYPHS["bar_empty"] * (width - filled)
    color = severity_color(value, warning, critical, inverse=inverse)
    return colorize(bar, color)

def colored_core(value):
    blocks = GLYPHS["sparkline"]
    color = severity_color(value, CPU_THRESHOLD_LOW, CPU_THRESHOLD_MEDIUM)
    index = int((max(0, min(100, value)) / 100) * (len(blocks) - 1))
    return colorize(blocks[index], color)

def sparkline(values, width=24, fixed_min=None, fixed_max=None):
    if not values:
        return ""

    samples = values[-width:]
    blocks = GLYPHS["sparkline"]

    if fixed_min is not None and fixed_max is not None:
        low = fixed_min
        high = fixed_max
    else:
        low = min(samples)
        high = max(samples)

    if high == low:
        return colorize(blocks[0] * len(samples), "green")

    points = []
    for value in samples:
        index = int(((value - low) / (high - low)) * (len(blocks) - 1))
        points.append(blocks[index])

    avg = sum(samples) / len(samples)
    color = severity_color(avg, 80, 50, inverse=True)
    return colorize("".join(points), color)

def terminal_title_sequences(variation):
    # Save/restore both window and icon titles using the xterm title stack.
    # Unsupported terminal emulators can harmlessly ignore these sequences.
    title = "SystemPi"
    return f"\033[22;0t\033]0;{title}\007", "\033[23;0t"

def live_terminal_size():
    # The live frame must fit the output TTY even if LINES/COLUMNS are stale.
    try:
        size = os.get_terminal_size(sys.stdout.fileno())
        if size.columns > 0 and size.lines > 0:
            return size
    except (AttributeError, OSError, ValueError):
        pass
    return shutil.get_terminal_size((88, 24))


def terminal_line_fits(line, columns):
    plain = strip_ansi(line)
    if plain.isascii():
        return len(plain) <= columns and (not plain or plain.isprintable())

    # Match the existing one-cell box, bar and sparkline glyphs. Count wide
    # characters in other text and reject controls that could move the cursor.
    width = 0
    for char in plain:
        category = unicodedata.category(char)
        if category.startswith("C"):
            return False
        if category not in ("Mn", "Me"):
            width += 2 if unicodedata.east_asian_width(char) in ("W", "F") else 1
        if width > columns:
            return False
    return True


def terminal_too_small(size, variation, alerts, repo_monitor=None):
    columns, rows = size
    if columns <= 0 or rows <= 0:
        return []

    # Order the available space by active severity, then usability and detail.
    labels = {
        "undervoltage": "Undervoltage",
        "throttling": "Throttling",
        "high_temp": "High temperature",
        "high_disk": "Disk nearly full",
        "soft_temp_limit": "Soft temp limit",
        "frequency_capped": "Frequency capped",
        "high_cpu": "High CPU",
        "high_ram": "High RAM",
        "heavy_disk_write": "Heavy disk writes",
    }
    critical = {"undervoltage", "throttling", "high_temp", "high_disk"}
    names = [label for key, label in labels.items() if key in alerts]
    names.extend("Other alert" for key in alerts if key not in labels)
    warning_role = "red" if critical.intersection(alerts) else "yellow"

    def choose(*options):
        return next((option for option in options if len(option) <= columns), "!")

    title = choose("Terminal too small", "Too small", "Resize")
    if rows == 1:
        if names:
            count = len(names)
            top = names[0]
            omitted = f" +{count - 1}" if count > 1 else ""
            notice = choose(
                f"Terminal too small | {count} alerts: {top}{omitted} | q to quit",
                f"Resize | {count} alerts: {top}{omitted} | q quit",
                f"Resize | {count} alerts: {top}{omitted}",
                f"! {top}{omitted} | resize", f"! {count} alerts | resize",
                f"! {top}{omitted}", f"!{count}",
            )
            return [colorize(notice, warning_role)]
        return [colorize(choose("Terminal too small | Resize | q to quit",
                                "Resize | q to quit", title), "yellow")]

    if names and rows == 2:
        title = choose("Terminal too small | Resize | q to quit",
                       "Resize | q quit", title)
    lines = [colorize(title, "yellow")]
    shown = 0
    if names:
        count = len(names)
        # Fit as many warning names as possible in the summary. Keep an
        # explicit count and indicate any remaining names.
        summary = f"{count} alerts"
        warning = ""
        for limit in range(count, 0, -1):
            suffix = f" +{count - limit} more" if limit < count else ""
            text = summary + ": " + ", ".join(names[:limit]) + suffix
            if len(text) <= columns:
                warning = text
                shown = limit
                break
        if not warning:
            top = names[0]
            short = f"{top} +{count - 1}" if count > 1 else top
            warning = choose(f"{top} ({summary})", short, f"! {summary}", f"!{count}")
            shown = int(warning.startswith(top))
        lines.append(colorize(warning, warning_role))

    if len(lines) < rows:
        hint = choose("Resize terminal | q to quit", "Resize | q quit", "q to quit", "q")
        lines.append(colorize(hint, "dim"))
    if repo_monitor is not None and len(lines) < rows:
        repo = f"Repo {repo_monitor.get_status()}"
        if terminal_line_fits(repo, columns):
            lines.append(repo)
        elif columns >= len("Repo status omitted"):
            lines.append(colorize("Repo status omitted", "dim"))
    if variation != "minimal" and len(lines) < rows:
        suggestion = "Try --variation minimal"
        if len(suggestion) <= columns:
            lines.append(colorize(suggestion, "dim"))
    # Use spare rows for the warnings that did not fit in the summary.
    details = []
    for name in names[shown:]:
        if len(lines) + len(details) >= rows or len(name) > columns:
            break
        if details and len(details[-1]) + 2 + len(name) <= columns:
            details[-1] += ", " + name
        else:
            details.append(name)
    lines[2:2] = [colorize(line, warning_role) for line in details]
    return lines


class TerminalKeys:
    """Decode actions without treating bytes inside terminal reports as keys."""

    def __init__(self):
        self.mode = ""
        self.escape_at = 0.0
        self.sequence = b""
        self.remaining = 0

    def feed(self, data):
        for byte in data:
            if self.mode == "paste":
                self.sequence = (self.sequence + bytes([byte]))[-6:]
                if self.sequence == b"\x1b[201~":
                    self.mode = ""
                continue
            if self.mode == "string":
                if byte == 7 or (self.sequence == b"\x1b" and byte == 92):
                    self.mode = ""
                self.sequence = bytes([byte])
                continue
            if self.remaining:
                self.remaining -= 1
                continue
            if byte == 27:
                self.mode = "escape"
                self.escape_at = time.monotonic()
                continue
            if self.mode == "escape":
                self.mode = ""
                if byte in (91, 79):  # CSI / SS3
                    self.mode = "csi" if byte == 91 else "ss3"
                    self.sequence = b""
                    continue
                if byte in b"]PX^_":  # OSC and other control strings
                    self.mode = "string"
                    self.sequence = b""
                    continue
                if time.monotonic() - self.escape_at < 0.05:
                    continue  # Alt chord, rather than a separate action.
            if self.mode in ("csi", "ss3"):
                if self.mode == "csi" and not self.sequence and byte == 91:
                    self.sequence = b"["  # Linux console function keys.
                    continue
                if 64 <= byte <= 126:
                    mode, prefix = self.mode, self.sequence
                    self.mode = ""
                    if prefix in (b"", b"1") and byte in b"AB":
                        yield "up" if byte == 65 else "down"
                    elif mode == "csi" and prefix == b"" and byte == 77:
                        self.remaining = 3  # X10 mouse report payload.
                    elif mode == "csi" and prefix == b"200" and byte == 126:
                        self.mode, self.sequence = "paste", b""
                elif len(self.sequence) < 16:
                    self.sequence += bytes([byte])
                continue
            if byte >= 0x80:
                # Discard UTF-8 input without mistaking a continuation byte
                # for a standalone terminal introducer.
                self.remaining = (1 if 0xC2 <= byte <= 0xDF else
                                  2 if 0xE0 <= byte <= 0xEF else
                                  3 if 0xF0 <= byte <= 0xF4 else 0)
            elif byte in b"aAcCyYnNqQjk":
                yield chr(byte).lower()


class TerminalRenderer:
    def __init__(self, variation="balanced"):
        self.previous_lines = []
        self.variation = variation
        self.enabled = sys.stdout.isatty()
        self.input_enabled = sys.stdin.isatty()
        self.last_terminal_size = None
        self.original_stdin_attrs = None
        self.keys = TerminalKeys()
        self.alerts_shortcut = False
        self.title_sequences = terminal_title_sequences(variation)
        self.title_active = False

    def start(self):
        if not self.enabled:
            return
        if self.input_enabled:
            self.original_stdin_attrs = termios.tcgetattr(sys.stdin)
            tty.setcbreak(sys.stdin)
        # Alternate screen + hidden cursor keeps the shell scrollback stable and
        # avoids repainting over the user's prompt while the dashboard is live.
        sys.stdout.write("\033[?1049h\033[?25l\033[H\033[2J")
        sys.stdout.flush()
        if not self.title_active and os.environ.get("TERM") not in ("dumb", "linux"):
            try:
                sys.stdout.write(self.title_sequences[0])
                sys.stdout.flush()
                self.title_active = True
            except (OSError, UnicodeError):
                pass

    def render(self, frame, terminal_size=None, alerts=(), repo_monitor=None):
        if not self.enabled:
            print(frame, flush=True)
            return

        current_size = live_terminal_size()
        if terminal_size is not None and current_size != terminal_size:
            # Leave the just-resized terminal alone until the next frame.
            self.last_terminal_size = None
            return

        lines = frame.split("\n")
        if (len(lines) > current_size.lines
                or any(not terminal_line_fits(line, current_size.columns) for line in lines)):
            lines = terminal_too_small(current_size, self.variation, alerts, repo_monitor)
            hint = "a alerts | q quit"
            if self.alerts_shortcut and current_size.columns >= len(hint):
                for index, line in enumerate(lines):
                    if strip_ansi(line).lower() in ("resize terminal | q to quit", "resize | q quit",
                                                    "q to quit", "q"):
                        lines[index] = colorize(hint, "dim")
                        break
                else:
                    if len(lines) < current_size.lines:
                        lines.append(colorize(hint, "dim"))
        output = []

        if current_size != self.last_terminal_size:
            output.append("\033[H\033[2J")
            self.previous_lines = []
            self.last_terminal_size = current_size

        # Only redraw lines that changed. This keeps terminal writes small and
        # avoids the visible flash caused by clearing/repainting the full screen.
        for index, line in enumerate(lines):
            if index >= len(self.previous_lines) or line != self.previous_lines[index]:
                output.append(f"\033[{index + 1};1H\033[2K{line}")

        for index in range(len(lines), len(self.previous_lines)):
            output.append(f"\033[{index + 1};1H\033[2K")

        if output:
            sys.stdout.write("".join(output))
            sys.stdout.flush()

        self.previous_lines = lines

    def wait_for_next_frame(self, delay, on_key=None):
        if not self.input_enabled:
            time.sleep(delay)
            return True
        deadline = time.monotonic() + delay
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return True
            ready, _, _ = select.select([sys.stdin], [], [], remaining)
            if not ready:
                return True
            try:
                data = os.read(sys.stdin.fileno(), 256)
            except OSError:
                data = b""
            if not data:
                # A closed input descriptor remains readable after EOF.
                time.sleep(max(0, deadline - time.monotonic()))
                return True
            for key in self.keys.feed(data):
                if key == "q":
                    return False
                if self.enabled and on_key is not None:
                    on_key(key)

    def stop(self):
        if self.original_stdin_attrs is not None:
            termios.tcsetattr(sys.stdin, termios.TCSADRAIN, self.original_stdin_attrs)
            self.original_stdin_attrs = None
        if not self.enabled:
            return
        sys.stdout.write("\033[?25h\033[?1049l")
        sys.stdout.flush()
        if self.title_active:
            self.title_active = False
            try:
                sys.stdout.write(self.title_sequences[1])
                sys.stdout.flush()
            except (OSError, UnicodeError):
                pass

def cleanup_terminal(renderer=None):
    if renderer:
        renderer.stop()
    else:
        print("\033[?25h", end="", flush=True)      # restore cursor

def get_swap_usage():
    try:
        return psutil.swap_memory().percent
    except Exception:
        return 0.0

HAILO_TEMP_WARNING = 75
HAILO_TEMP_CRITICAL = 90

def calculate_system_health(cpu, temp, mem, disk, throttle, thermal_profile, hailo_temp=None):
    health = 100.0

    # CPU (continuous penalty)
    cpu_pressure = max(0, cpu - 5)
    health -= cpu_pressure * 0.4

    # Temperature (only above safe zone)
    if temp is not None:
        temp_excess = max(0, temp - thermal_profile["health_temp_start"])
        health -= temp_excess * thermal_profile["health_penalty"]

    # NPU temperature (Hailo-10H: warning 75°C, critical 90°C, max ~105°C)
    if hailo_temp is not None:
        hailo_excess = max(0, hailo_temp - HAILO_TEMP_WARNING)
        health -= hailo_excess * 1.0

    # Memory (continuous)
    ram_pressure = max(0, mem - 60)
    health -= ram_pressure * 0.5

    # Disk pressure (only penalize high usage)
    disk_pressure = max(0, disk - 80)
    health -= disk_pressure * 0.6

    # Throttling (hard penalty, still valid as event)
    if throttle and throttle.get("throttled"):
        health -= 35
    if throttle and throttle.get("undervoltage"):
        health -= 25

    return max(0, int(health))

def get_cpu_cores():
    try:
        return psutil.cpu_percent(interval=None, percpu=True)
    except Exception:
        return []

def health_explainability(cpu, temp, mem, disk, throttle, temp_warning,
                          *, health=100, hailo_temp=None, write_rate=0):
    reasons = []
    # Keep active critical power events visible before lower-priority reasons,
    # including in the two-reason Compact and Minimal displays.
    if throttle and throttle.get("throttled"):
        reasons.append("Active throttling")
    if throttle and throttle.get("undervoltage"):
        reasons.append("Undervoltage detected")
    if throttle and throttle.get("soft_temp_limit"):
        reasons.append("Soft temperature limit")
    if hailo_temp is not None and hailo_temp > HAILO_TEMP_WARNING:
        reasons.append(f"NPU temp {hailo_temp:.1f}C")
    if cpu > 80:
        reasons.append(f"CPU pressure {cpu:.1f}%")
    if temp is not None and temp > temp_warning:
        reasons.append(f"Temp high {temp:.1f}C")
    if mem > 80:
        reasons.append(f"RAM high {mem:.1f}%")
    if disk > 90:
        reasons.append(f"Disk near full {disk:.1f}%")
    if throttle and throttle.get("freq_capped"):
        reasons.append("Frequency capped")
    if not reasons and health < 80:
        reasons.append(f"Reduced health ({health}%)")
    if write_rate >= HEAVY_DISK_WRITE_KIB:
        reasons.append("Heavy disk writes")
    return reasons[:3]


def render_health_why_line(health_why_reasons, width):
    def color_reason(reason):
        reason_lower = reason.lower()
        if "undervoltage" in reason_lower or "throttling" in reason_lower:
            return colorize(reason, "red")
        if ("temp" in reason_lower or "cpu" in reason_lower
                or reason == "Frequency capped" or reason.startswith("Reduced health")):
            return colorize(reason, "yellow")
        if "ram" in reason_lower or "disk" in reason_lower:
            return colorize(reason, "magenta")
        return colorize(reason, "white")

    if health_why_reasons:
        colored_reasons = [color_reason(reason) for reason in health_why_reasons]
        bullets = colorize(GLYPHS["bullet"], "dim").join(colored_reasons)

        label = colorize(f"{'Health Why:':<14}", "bold_cyan")
        text = f"{label}{bullets}"

    else:
        label = colorize(f"{'Health Why:':<14}", "bold_cyan")
        text = f"{label}{colorize('All systems stable', 'green')}"

    return panel_line(truncate_display(text, width - 4), width)

def calculate_storage_health(disk_usage, write_rate):
    health = 100

    # Disk usage impact
    if disk_usage > 95:
        health -= 40
    elif disk_usage > 85:
        health -= 20

    # Write activity impact
    if write_rate > 1000:
        health -= 30
    elif write_rate > 500:
        health -= 15

    return max(0, health)

def doctor_status_color(value):
    value_lower = str(value).lower()

    if any(word in value_lower for word in ("critical", "active undervoltage", "active throttling")):
        return "red"

    if any(word in value_lower for word in ("warm", "struggling", "getting tight", "heavy", "pressure", "past")):
        return "yellow"

    if any(word in value_lower for word in ("stable", "low", "idle")):
        return "green"

    return "white"

def cooling_assessment(metrics):
    temperature = metrics.get("temperature")
    cpu_load = metrics.get("cpu_load", 0.0)

    if temperature is None:
        return "Pi temperature unavailable"
    temp_warning = metrics.get("temp_warning", TEMP_WARNING)
    temp_critical = metrics.get("temp_critical", TEMP_CRITICAL)

    if temperature >= temp_critical or (temperature >= temp_warning + 8 and cpu_load >= 85):
        return "Critical thermal pressure"
    if temperature >= temp_warning + 5 and cpu_load >= 70:
        return "Cooling struggling under load"
    if temperature >= temp_warning or cpu_load >= 70:
        return "Warm but manageable"
    return "Thermals stable"

def power_stability_assessment(metrics, state):
    throttle = metrics.get("throttle")
    if not throttle:
        return "Power telemetry unavailable"
    if throttle.get("undervoltage"):
        return "Active undervoltage detected"
    if throttle.get("throttled"):
        return "Active throttling detected"
    if throttle.get("soft_temp_limit"):
        return "Soft temperature limit active"
    if throttle.get("freq_capped"):
        return "Frequency cap active"
    if state.throttle_occurred_latch:
        return "Past power/throttle event detected"
    return "Power delivery stable"

def workload_profile(metrics):
    cpu_load = metrics.get("cpu_load", 0.0)
    mem_percent = metrics.get("mem_percent", 0.0)
    disk_read_per_sec = metrics.get("disk_read_per_sec", 0.0)
    disk_write_per_sec = metrics.get("disk_write_per_sec", 0.0)
    load_avg = metrics.get("load_avg") or [0.0]
    load_1m = load_avg[0] if load_avg else 0.0

    if disk_read_per_sec > 600 or disk_write_per_sec > 600:
        return "Heavy disk I/O workload"
    if mem_percent >= 85:
        return "Memory pressure workload"
    if cpu_load >= 80 or load_1m >= 3.0:
        return "Heavy CPU-bound workload"
    if cpu_load < 20 and mem_percent < 55 and disk_read_per_sec < 80 and disk_write_per_sec < 80:
        return "Mostly idle"
    return "Moderate mixed workload"

def storage_insight(metrics):
    disk_usage = metrics.get("disk_usage", 0.0)
    storage_health = metrics.get("storage_health", 100)
    disk_write_per_sec = metrics.get("disk_write_per_sec", 0.0)

    if disk_usage >= 95 or storage_health <= 50:
        return "Critical free-space pressure"
    if disk_write_per_sec > 700:
        return "Heavy write activity detected"
    if disk_usage >= 85 or storage_health <= 75:
        return "Storage getting tight"
    return "Storage pressure low"

def truncate_display(text, max_width):
    plain_width = len(strip_ansi(text))
    if plain_width <= max_width:
        return text
    if max_width <= 1:
        return ""
    return strip_ansi(text)[:max_width - 1] + GLYPHS["ellipsis"]

def strip_ansi(text):
    # This renderer only truncates simple fields; stripping all escape sequences keeps fallback safe.
    return re.sub(r"\033\[[0-9;]*m", "", text)

def panel_line(content, width):
    plain_width = len(strip_ansi(content))
    padding = max(0, width - 2 - plain_width)
    return f"{GLYPHS['vertical']} {content}{' ' * padding} {GLYPHS['vertical']}"

def divider(width):
    return GLYPHS["tee_left"] + GLYPHS["horizontal"] * width + GLYPHS["tee_right"]

def metric_row(label, value, unit="", bar=None, badge=None, color=None, width=72, bar_gap=3):
    label_text = f"{label:<14}"
    value_text = f"{value:>10}"
    if color:
        value_text = colorize(value_text, color)
    unit_text = f" {unit:<6}" if unit else "       "
    bar_text = f"{' ' * bar_gap}{bar}" if bar else ""
    badge_text = ""
    if badge:
        badge_label, badge_color = badge
        badge_text = f" {colorize(f' {badge_label} ', badge_color)}"
    content = f"{label_text}{value_text}{unit_text}{bar_text}{badge_text}"
    return panel_line(truncate_display(content, width - 4), width)

def section_title(title, width):
    return panel_line(truncate_display(colorize(title, "bold_cyan"), width - 4), width)

def format_frequency(frequency):
    if frequency is None:
        return "N/A", "", None
    mhz = frequency / 1_000_000
    return f"{mhz:.0f}", "MHz", "cyan"

def render_core_line(core_loads, width):
    if not core_loads:
        return panel_line("CPU Cores     N/A", width)

    core_parts = []
    for index, load in enumerate(core_loads, start=1):
        core_label = colorize(f"{index}:", "bold_cyan")
        core_parts.append(f"{core_label}{load:>4.0f}% {colored_core(load)}")

    content = f"CPU Cores{' ' * 11}" + "  ".join(core_parts)
    return panel_line(truncate_display(content, width - 4), width)

VARIATIONS = {
    "balanced": {
        "mode": "balanced",
        "compact": False,
        "show_cores": True,
        "show_io_details": True,
        "show_net_details": True,
        "show_uptime": True,
        "show_load_average": True,
        "show_swap": True,
        "show_power_details": True,
        "show_storage_health": True,
        "show_stability_avg": True,
        "health_trend_width": "normal",
        "bar_profile": "normal",
        "health_why_limit": 3,
    },
    "compact": {
        "mode": "compact",
        "compact": True,
        "show_cores": False,
        "show_io_details": False,
        "show_net_details": False,
        "show_uptime": True,
        "show_load_average": False,
        "show_swap": True,
        "show_power_details": "warning_only",
        "show_storage_health": True,
        "show_stability_avg": True,
        "health_trend_width": "short",
        "bar_profile": "short",
        "health_why_limit": 2,
    },
    "minimal": {
        "mode": "minimal",
        "compact": True,
        "show_cores": False,
        "show_io_details": False,
        "show_net_details": False,
        "show_uptime": True,
        "show_load_average": False,
        "show_swap": True,
        "show_power_details": "warning_only",
        "show_storage_health": False,
        "show_stability_avg": False,
        "health_trend_width": "off",
        "bar_profile": "short",
        "health_why_limit": 2,
    },
    "doctor": {
        "mode": "doctor",
        "compact": False,
        "show_cores": True,
        "show_io_details": True,
        "show_net_details": True,
        "show_uptime": True,
        "show_load_average": True,
        "show_swap": True,
        "show_power_details": True,
        "show_storage_health": True,
        "show_stability_avg": True,
        "health_trend_width": "normal",
        "bar_profile": "normal",
        "health_why_limit": 4,
    },
}


def resolve_view_config(args):
    view = VARIATIONS[args.variation].copy()
    if args.compact:
        view["compact"] = True
    return view

def health_why_with_limit(reasons, limit):
    if limit <= 0:
        return []
    return reasons[:limit]

def has_power_warning(throttle, latch):
    if not throttle:
        return False
    return (
        latch
        or throttle.get("throttled")
        or throttle.get("undervoltage")
        or throttle.get("freq_capped")
        or throttle.get("soft_temp_limit")
    )

def render_power_rows(lines, metrics, state, width, paired_bar_width=None):
    throttle = metrics["throttle"]
    if throttle is None:
        flags = [(label, "N/A", None) for label in
                 ("Throttled", "Freq Capped", "Occurred", "Undervoltage")]
    else:
        flags = [
            ("Throttled", throttle["throttled"], "red"),
            ("Freq Capped", throttle["freq_capped"], "yellow"),
            ("Occurred", state.throttle_occurred_latch, "red"),
            ("Undervoltage", throttle["undervoltage"], "red"),
        ]
        flags = [(label, "YES" if active else "NO", role if active else "green")
                 for label, active, role in flags]

    if paired_bar_width is not None:
        pairs = []
        # Standard meter starts at 34 and badge text at 36 + bar width.
        right_column = 34
        status_column = 36 + paired_bar_width
        for (label, value, role), (right_label, right_value, right_role) in (
                (flags[0], flags[1]), (flags[2], flags[3])):
            left_value = f"{value:>10}"
            if role:
                left_value = colorize(left_value, role)
            left = f"{label:<14}{left_value}"
            status = f"{right_value:<3}"
            if right_role:
                status = colorize(status, right_role)
            right = f"{right_label:<{status_column - right_column}}{status}"
            pairs.append(doctor_pair(left, right, right_column, width))
        if all(pairs):
            lines.extend(pairs)
            return

    for label, value, role in flags:
        lines.append(metric_row(label, value, color=role, width=width))


def choose_bar_width(width, compact, profile):
    if profile == "short":
        preferred = 19 if compact else 19
    elif profile == "long":
        preferred = 20 if compact else 32
    elif profile == "doctor_live":
        preferred = 16 if compact else 30
    else:
        preferred = 16 if compact else 28

    max_bar_width = max(4, width - (47 if profile == "short" else 46))
    return max(4, min(preferred, max_bar_width))

def choose_trend_width(width, mode):
    if mode == "off":
        return 0
    if mode == "short":
        preferred = 18
    elif mode == "long":
        preferred = 38
    else:
        preferred = 28

    max_trend_width = max(4, width - 38)
    return max(4, min(preferred, max_trend_width))

def render_top_panel(lines, width, metrics, refresh_interval):
    lines.append(GLYPHS["top_left"] + GLYPHS["horizontal"] * width + GLYPHS["top_right"])
    title = colorize(f"SYSTEMPI v{SYSTEMPI_VERSION} Dashboard", "bold_cyan")
    if metrics.get("_alerts_shortcut"):
        interface = metrics["network_interface"] or "N/A"
        hints = ("a = alerts | q = quit", "a alerts | q quit", "a/q")
        title_text = f"SYSTEMPI v{SYSTEMPI_VERSION} Dashboard"
        candidates = (
            f"{title_text}  Interface: {interface} | Refresh: {refresh_interval:g}s | {hints[0]}",
            f"{title_text}  {interface} | {refresh_interval:g}s | {hints[0]}",
            f"{title_text}  {hints[0]}",
            f"SYSTEMPI v{SYSTEMPI_VERSION}  {hints[1]}",
            hints[1], hints[2],
        )
        # Keep the existing symmetric one-cell border margin. The
        # subtitle/shortcuts use the remaining space, not a fixed gap.
        inner = width - 2
        header = next((line for line in candidates
                       if line.isascii() and terminal_line_fits(line, inner)), "")
        if header.startswith("SYSTEMPI"):
            label, _, detail = header.partition("  ")
            gap = " " * max(2, inner - len(label) - len(detail))
            header = colorize(label, "bold_cyan") + gap + colorize(detail, "dim")
        elif header:
            header = " " * max(0, inner - len(header)) + colorize(header, "dim")
        lines.append(panel_line(header, width))
    else:
        subtitle = f"Interface: {metrics['network_interface'] or 'N/A'} | Refresh: {refresh_interval:g}s | q = quit"
        header_inner_width = width - 2
        title_padding = max(1, header_inner_width - len(strip_ansi(title)) - len(subtitle))
        header = f"{title}{' ' * title_padding}{COLORS['dim']}{subtitle}{RESET}"
        lines.append(panel_line(truncate_display(header, header_inner_width), width))
    lines.append(divider(width))

def key_value_line(label, value, width, label_width=14):
    content = f"{label:<{label_width}}{value}"
    return panel_line(truncate_display(content, width - 4), width)

def compact_dual_metric_row(left_label, left_value, right_label, right_value, width):
    inner_width = max(20, width - 4)
    preferred_width = 43
    layout_width = min(inner_width, preferred_width)
    gap = 4 if layout_width >= preferred_width else 2
    if layout_width >= preferred_width:
        left_width = 16
        right_width = 23
    else:
        available = layout_width - gap
        left_width = available // 2
        right_width = available - left_width
    leading_space = max(0, (inner_width - layout_width) // 2)

    def format_column(label, value, column_width):
        content = truncate_display(f"{label}  {value}", column_width)
        padding = max(0, column_width - len(strip_ansi(content)))
        return f"{content}{' ' * padding}"

    left = format_column(left_label, left_value, left_width)
    right = format_column(right_label, right_value, right_width)
    content = f"{' ' * leading_space}{left}{' ' * gap}{right}"
    return panel_line(truncate_display(content, width - 4), width)


def compact_three_metric_row(metrics, width):
    inner_width = max(20, width - 4)
    gap = 0
    available = inner_width - 4
    base_width = available // 3
    column_widths = [base_width, base_width, inner_width - (base_width * 2)]
    columns = []

    for (label, value), column_width in zip(metrics, column_widths):
        content = truncate_display(f"{label}   {value}", column_width)
        padding = max(0, column_width - len(strip_ansi(content)))
        columns.append(f"{content}{' ' * padding}")

    return panel_line(f"{' ' * gap}".join(columns), width)


def compact_net_load_uptime_row(
    net_label,
    net_value,
    load_label,
    load_value,
    uptime_label,
    uptime_value,
    width,
):
    inner_width = max(20, width - 4)
    gap = 0
    available = inner_width - 4
    first_width = available // 3
    second_width = available // 3
    third_width = inner_width - first_width - second_width

    net_content = truncate_display(f"{net_label}   {net_value}", first_width)
    net_padding = max(0, first_width - len(strip_ansi(net_content)))
    load_content = truncate_display(
        f"{load_label}   {load_value}",
        second_width,
    )
    load_padding = max(0, second_width - len(strip_ansi(load_content)))
    uptime_content = truncate_display(
        f"{uptime_label}   {uptime_value}",
        third_width,
    )
    uptime_padding = max(0, third_width - len(strip_ansi(uptime_content)))
    content = (
        f"{net_content}{' ' * net_padding}{' ' * gap}"
        f"{load_content}{' ' * load_padding}{' ' * gap}"
        f"{uptime_content}{' ' * uptime_padding}"
    )
    return panel_line(truncate_display(content, width - 4), width)


def format_compact_uptime(uptime, width=None):
    if width is not None and width < 58:
        return "".join(str(uptime).split())
    return str(uptime)


def doctor_pair(left, right, right_column, width):
    """Join complete cells at a fixed column, or leave their rows stacked."""
    left_width = len(strip_ansi(left))
    if left_width + 2 > right_column or right_column + len(strip_ansi(right)) > width - 2:
        return None
    return panel_line(left + " " * (right_column - left_width) + right, width)


def render_hailo_rows(lines, metrics, width, bar_width, paired):
    nnc = metrics["hailo_nnc_util"]
    nnc_value = f"{nnc:.1f}"
    nnc_badge = status_badge(nnc, 70, 90)
    temperature = metrics["hailo_temp_c"]
    temp_value = f"{temperature:.1f}" if temperature is not None else None
    temp_unit = GLYPHS["temperature_unit"]
    temp_badge = (
        status_badge(temperature, HAILO_TEMP_WARNING, HAILO_TEMP_CRITICAL)
        if temperature is not None else None
    )
    used = metrics["hailo_ram_used_mb"]
    if used is not None:
        ram = f"{used} / {metrics['hailo_ram_total_mb']} MB"
        ram_percent = f"({metrics['hailo_ram_util']:.1f}%)"
    cpu_value = f"{metrics['hailo_cpu_util']:.1f}"

    load_pair = ram_pair = None
    if paired:
        # The shortened NNC meter leaves room for the shared right-hand
        # label and six-character value field. The temp badge lands at the
        # same text column as the standard meter badges.
        right_column = 43
        badge_column = 36 + bar_width
        if temp_badge and len(nnc_value) <= 10 and len(temp_value) <= 6:
            load = (f"{'NNC Load':<14}{colorize(f'{nnc_value:>10}', nnc_badge[1])} %  "
                    f"{percent_bar(nnc, 7, 70, 90)}  {colorize(nnc_badge[0], nnc_badge[1])}")
            temp = f"{'NPU Temp':<10}{colorize(f'{temp_value:>6}', temp_badge[1])} {temp_unit}"
            gap = badge_column - right_column - len(strip_ansi(temp))
            if gap >= 2:
                load_pair = doctor_pair(load, temp + " " * gap + colorize(*temp_badge),
                                        right_column, width)
        if used is not None and len(cpu_value) <= 6:
            memory = f"{'NPU RAM':<14}{colorize(ram, 'white')} {ram_percent}"
            cpu = f"{'NPU CPU':<10}{colorize(f'{cpu_value:>6}', 'white')} %"
            ram_pair = doctor_pair(memory, cpu, right_column, width)
        # An absent optional field keeps its original omission. If a
        # complete pair cannot fit, use the original section as a whole.
        if (temp_badge and load_pair is None) or (used is not None and ram_pair is None):
            load_pair = ram_pair = None

    if load_pair is not None:
        lines.append(load_pair)
    else:
        lines.append(metric_row("NNC Load", nnc_value, "%", bar=percent_bar(nnc, bar_width, 70, 90),
                                badge=nnc_badge, color=nnc_badge[1], width=width))
        if temp_badge:
            lines.append(metric_row("NPU Temp", temp_value, temp_unit, badge=temp_badge,
                                    color=temp_badge[1], width=width))
    if ram_pair is not None:
        lines.append(ram_pair)
    else:
        if used is not None:
            lines.append(metric_row("NPU RAM", ram, ram_percent, color="white", width=width))
        lines.append(metric_row("NPU CPU", cpu_value, "%", color="white", width=width))


def doctor_column_widths(width, left_ratio):
    # Resolve the Insight split once, including its divider and gutter.
    available = max(20, max(24, width - 4) - 5)
    left_width = int(available * max(0.45, min(0.72, left_ratio)))
    return left_width, available - left_width


# Exact assessment text maps to a theme role and, where useful, a short display value.
DOCTOR_INSIGHT_VALUES = {
    "Cooling": {
        "Thermals stable": ("green", ""),
        "Warm but manageable": ("yellow", ""),
        "Cooling struggling under load": ("yellow", "Cooling under strain"),
        "Critical thermal pressure": ("red", "Critical heat"),
        "Pi temperature unavailable": (None, "Temp unavailable"),
    },
    "Power": {
        "Power delivery stable": ("green", ""),
        "Frequency cap active": ("yellow", ""),
        "Past power/throttle event detected": ("yellow", "Past power/throttle"),
        "Active undervoltage detected": ("red", "Active undervoltage"),
        "Active throttling detected": ("red", "Active throttling"),
        "Soft temperature limit active": ("yellow", "Soft temp limit"),
        "Power telemetry unavailable": (None, "Power data N/A"),
    },
    "Storage": {
        "Storage pressure low": ("green", ""),
        "Storage getting tight": ("yellow", ""),
        "Heavy write activity detected": ("yellow", "Heavy write activity"),
        "Critical free-space pressure": ("red", "Crit. low free space"),
    },
    "Workload": {
        "Moderate mixed workload": (None, "Moderate mixed load"),
        "Heavy CPU-bound workload": (None, "Heavy CPU-bound load"),
        "Heavy disk I/O workload": (None, "Heavy disk I/O load"),
        "Memory pressure workload": (None, "Memory pressure"),
    },
    "System": {
        "Pi 3 Model B Plus [pi3]": (None, "Pi 3B+ [pi3]"),
        "Pi 3 Model A Plus [pi3]": (None, "Pi 3A+ [pi3]"),
    },
}


def doctor_dual_metric_row(left_label, left_value, right_label, right_value, width,
                           column_widths, keep_divider=False, live=False, alert_color=None):
    # Balanced two-column row for doctor mode: clean spacing first, then safe truncation.
    if not right_label and not right_value and not keep_divider:
        left_content = f"{left_label:<9} {left_value}"
        return panel_line(truncate_display(left_content, width - 4), width)
    separator = f" {colorize(GLYPHS['vertical'], 'dim')} "
    left_width, right_width = column_widths

    if live:
        def cell(label, value, cell_width):
            prefix = f"{label:<9} "
            space = cell_width - len(prefix)
            if space <= 0:
                return truncate_display(prefix + value, cell_width).ljust(cell_width)
            role, short = DOCTOR_INSIGHT_VALUES.get(label, {}).get(value, (None, ""))
            if label == "Alerts":
                role = alert_color
            if short and width + 2 >= 72 and len(value) > space:
                value = short
            visible = truncate_display(value, space)
            padding = " " * (space - len(visible))
            return prefix + (colorize(visible, role) if role and visible else visible) + padding

        content = cell(left_label, left_value, left_width) + separator + cell(right_label, right_value, right_width)
        return panel_line(truncate_display(content, width - 4), width)

    left_content = f"{left_label:<9} {left_value}"
    right_content = f"{right_label:<9} {right_value}"
    left = truncate_display(left_content, left_width)
    right = truncate_display(right_content, right_width)

    content = f"{left:<{left_width}}{separator}{right:<{right_width}}"
    return panel_line(truncate_display(content, width - 4), width)

def doctor_insight_status(alerts, repo_status, width, column_widths):
    critical = {"undervoltage", "throttling", "high_temp", "high_disk"}
    alert_color = "red" if critical.intersection(alerts) else "yellow" if alerts else "green"
    def alert_value(space):
        summary = ", ".join(alerts[:3]) if alerts else "none"
        if len(alerts) <= 3 and len(summary) <= space:
            return summary
        prefix = f"({len(alerts)}) "
        return prefix + summary[:max(0, space - len(prefix) - 1)] + GLYPHS["ellipsis"]

    left_width, right_width = column_widths
    label_width = len(f"{'Alerts':<9} ")
    min_alert_space = len("(9) undervoltage") + 1  # Include an ellipsis.
    min_repo_space = len("99 cached, 999h old")
    if (width + 2 >= 72 and len(repo_status) > right_width - label_width
            and repo_status.endswith(" old") and ", " in repo_status):
        # In a balanced pair, the cached count and age take priority over "old".
        repo_status = repo_status[:-4]
    # Base the split on space, not on whether an alert is currently active.
    # Allow a count, warning text and ellipsis in the left column, and keep
    # cached Repo status, including its age, intact in the right column.
    if left_width - label_width >= min_alert_space and (
        not repo_status or right_width - label_width >= max(min_repo_space, len(repo_status))
    ):
        return [doctor_dual_metric_row(
            "Alerts", alert_value(left_width - label_width),
            "Repo" if repo_status else "", repo_status, width,
            column_widths, keep_divider=True, live=True, alert_color=alert_color,
        )]

    inner = width - 2
    label = "Alerts "
    value = truncate_display(alert_value(inner - len(label)), inner - len(label))
    alert_line = label + colorize(value, alert_color) if value else label
    repo_line = f"Repo {repo_status}" if repo_status else ""
    if len(repo_line) > inner and repo_line.endswith(" old"):
        # A cached count and its age still fit when the suffix won't.
        repo_line = repo_line[:-4]
    return [panel_line(truncate_display(text, inner), width)
            for text in (alert_line, repo_line) if text]


def printable_process_name(name):
    # Printable ASCII has one cell per character on all supported glyph sets.
    return "".join(char if " " <= char <= "~" else "?" for char in name)


def process_name_for_display(name, width):
    return truncate_display(printable_process_name(name).strip() or "unknown", width)


def legacy_process_winner(name, percent):
    return f"{printable_process_name(name)} {percent:.1f}%"


def process_percent_text(value):
    if value >= 1_000_000 or value < 0.1:
        return f"{value:g}%"
    return f"{value:.1f}%"


def doctor_process_columns(state):
    if state._process_sample_at is None:
        return (((), "N/A"), ((), "N/A"))
    if state._process_sample_failed:
        age = max(0, int(time.monotonic() - state._process_sample_at))
        if age < 60:
            elapsed = f"{age}s"
        elif age < 3600:
            elapsed = f"{age // 60}m"
        else:
            elapsed = f"{age // 3600}h"
        status = f"STALE ({elapsed})"
        return tuple(
            ((), "N/A" if not rows and previous in ("N/A", "Warming up") else status)
            for rows, previous in state._process_rankings
        )
    return state._process_rankings


def doctor_process_fields(column):
    rows, _ = column
    values = [(name, str(pid), process_percent_text(value)) for name, pid, value in rows]
    pid_width = max([7] + [len(pid) for _, pid, _ in values])
    value_width = max([6] + [len(text) for _, _, text in values])
    return values, pid_width, value_width


def doctor_process_table(fields, status, label, cell_width, limit, compact_header):
    values, pid_width, value_width = fields
    percent_header = f"{label} %"
    name_width = cell_width - pid_width - value_width - 2
    if name_width < len("Process"):
        return None
    heading = f"TOP {label}"
    lines = [] if compact_header else [colorize(heading, "bold_cyan")]
    name_header = heading if compact_header else "Process"
    header = f"{name_header:<{name_width}} {'PID':>{pid_width}} {percent_header:>{value_width}}"
    lines.append(colorize(header, "bold_cyan" if compact_header else "dim"))
    for name, pid, text in values[:limit]:
        safe_name = process_name_for_display(name, name_width)
        lines.append(f"{safe_name:<{name_width}} {pid:>{pid_width}} {text:>{value_width}}")
    if not values:
        lines.append(truncate_display(status, cell_width))
    lines.extend([""] * (limit + (1 if compact_header else 2) - len(lines)))
    return lines


def doctor_process_fallback(columns, width):
    inner = width - 4
    lines = []
    for label, (rows, status) in zip(("CPU", "RAM"), columns):
        label = f"Top {label}" if inner >= 32 else label
        if rows:
            name, pid, value = rows[0]
            text = process_percent_text(value)
            prefix = f"{label} 1/{PROCESS_RANK_LIMIT} "
            suffix = f" {pid} {text}"
            name_width = inner - len(prefix) - len(suffix)
            if name_width < 2:
                content = prefix + text
            else:
                content = prefix + process_name_for_display(name, name_width) + suffix
        else:
            content = f"{label} {status}"
            if len(content) > inner and not status.startswith("STALE"):
                short_status = {
                    "No measured CPU load": "No measured",
                    "No measured RAM use": "No measured",
                }.get(status, status)
                content = f"{label} {short_status}"
        lines.append(panel_line(truncate_display(content, inner), width))
    return lines


def compact_process_summary(columns, inner, in_heading=False):
    headings = ("DOCTOR INSIGHT ", "INSIGHT ", "") if in_heading else ("",)
    cells = []
    for label, (rows, status) in zip(("CPU", "RAM"), columns):
        if rows:
            name, pid, value = rows[0]
            cells.append((label, name, str(pid), process_percent_text(value)))
        else:
            text = {"Warming up": "warm-up", "No measured CPU load": "unmeasured",
                    "No measured RAM use": "unmeasured"}.get(status, status)
            cells.append((label, None, "", text))

    names = [process_name_for_display(name, max(7, len(name))) if name is not None else ""
             for _, name, _, _ in cells]
    separator = f" {GLYPHS['vertical']} "
    prefix = f"1/{PROCESS_RANK_LIMIT} "

    def named_summary(name_widths, show_pids):
        parts = []
        for index, (label, name, pid, text) in enumerate(cells):
            if name is None:
                parts.append(f"{label} {text}")
            else:
                shown = truncate_display(names[index], name_widths[index])
                pid_text = f" {pid}" if show_pids[index] else ""
                parts.append(f"{label} {shown}{pid_text} {text}")
        return prefix + separator.join(parts)

    if any(names):
        full_widths = [len(name) for name in names]
        # Keep full names and paired measurements first. Then try dropping a
        # PID or clipping names, with a visible ellipsis, before a summary.
        pid_options = ((True, True), (True, False), (False, True), (False, False))
        for show_pids in pid_options:
            summary = named_summary(full_widths, show_pids)
            for heading in headings:
                if len(heading + summary) <= inner:
                    return heading + summary

        for show_pids in pid_options:
            name_widths = [min(2, length) for length in full_widths]
            summary = named_summary(name_widths, show_pids)
            spare = inner - len(summary)
            if spare < 0:
                continue
            while spare and name_widths != full_widths:
                for index, length in enumerate(full_widths):
                    if spare and name_widths[index] < length:
                        name_widths[index] += 1
                        spare -= 1
            return named_summary(name_widths, show_pids)

    # These are statuses or leader percentages without names. Leave off the
    # ranked-row count so this cannot be mistaken for a list of processes.
    if cells[0][3] == cells[1][3] and cells[0][3].startswith("STALE"):
        summary = f"CPU/RAM {cells[0][3]}"
        if len(summary) <= inner:
            return summary
    for compact in (False, True):
        parts = []
        for label, _, _, text in cells:
            if compact:
                if text.startswith("STALE ("):
                    text = "STALE " + text[7:-1]
                elif text == "unmeasured":
                    text = "unmeas."
            parts.append(f"{label}{':' if compact else ' '}{text}")
        summary = " ".join(parts)
        for heading in headings:
            if len(heading + summary) <= inner:
                return heading + summary
    return "CPU/RAM details off"


def render_doctor_processes(columns, width, rows_available, insight_left_width):
    inner = width - 4
    if inner < 24:
        return None
    separator = f" {colorize(GLYPHS['vertical'], 'dim')} "
    side_by_side = width + 2 >= 72

    # Reserve the slots, divider, heading and caption before reading the
    # rankings. A short or unavailable sample must not move the footer.
    rows_per_list = (rows_available - 3) // (1 if side_by_side else 2)
    compact_header = rows_per_list < PROCESS_RANK_LIMIT + 2
    limit = min(PROCESS_RANK_LIMIT, rows_per_list - (1 if compact_header else 2))
    if limit < 1:
        return None
    cpu_fields, ram_fields = map(doctor_process_fields, columns)
    left_width = right_width = inner
    if side_by_side:
        available = inner - 3
        left_width = available // 2
        right_width = available - left_width
        cpu_min = sum(cpu_fields[1:]) + len("Process") + 2
        ram_min = sum(ram_fields[1:]) + len("Process") + 2
        if left_width >= cpu_min and right_width >= ram_min:
            # Retain the original layout when sharing the split would lose
            # a header or measured field. The process table uses the gutter.
            insight_right_width = available - insight_left_width
            if insight_left_width >= cpu_min and insight_right_width >= ram_min:
                left_width, right_width = insight_left_width, insight_right_width
    cpu = doctor_process_table(cpu_fields, columns[0][1], "CPU", left_width, limit, compact_header)
    ram = doctor_process_table(ram_fields, columns[1][1], "RAM", right_width, limit, compact_header)
    if cpu is None or ram is None:
        return None
    if side_by_side:
        body = [
            left + " " * (left_width - len(strip_ansi(left))) + separator + right
            for left, right in zip(cpu, ram)
        ]
    else:
        body = cpu + ram
    return [
        divider(width),
        section_title("TOP PROCESSES", width),
        *(panel_line(row, width) for row in body),
        doctor_process_caption(width, limit),
    ]


def doctor_process_caption(width, limit=PROCESS_RANK_LIMIT):
    inner = width - 4
    caption = f"Sample: {PROCESS_CHECK_INTERVAL}s | CPU 100% = one core"
    if limit < PROCESS_RANK_LIMIT:
        caption = f"Up to {limit}/{PROCESS_RANK_LIMIT} each | " + caption
    if len(caption) > inner:
        caption = f"{PROCESS_CHECK_INTERVAL}s | CPU 100%=1 core"
        if limit < PROCESS_RANK_LIMIT:
            caption = f"{limit}/{PROCESS_RANK_LIMIT} each | CPU 100%=1 core"
        if len(caption) > inner:
            caption = f"{limit}/{PROCESS_RANK_LIMIT} | 100%=1 CPU core"
    return panel_line(colorize(truncate_display(caption, inner), "dim"), width)


def detect_pi_model():
    model_path = Path("/proc/device-tree/model")
    try:
        if model_path.exists():
            return model_path.read_text(errors="ignore").strip("\x00").strip()
    except Exception:
        pass
    return "Unknown"


def format_pi_model_display(model):
    display = re.sub(r"^Raspberry\s+", "", model or "Unknown", flags=re.IGNORECASE)
    return re.sub(r"\s+Rev(?:ision)?\s+.*$", "", display, flags=re.IGNORECASE)



def thermal_profile_for_model(model):
    model_lower = (model or "").lower()

    if "raspberry pi 5" in model_lower:
        return "pi5", PI_THERMAL_PROFILES["pi5"]
    if "raspberry pi 400" in model_lower:
        return "pi400", PI_THERMAL_PROFILES["pi400"]
    if "raspberry pi 4" in model_lower:
        return "pi4", PI_THERMAL_PROFILES["pi4"]
    if "raspberry pi 3" in model_lower:
        return "pi3", PI_THERMAL_PROFILES["pi3"]
    if "raspberry pi zero 2" in model_lower:
        return "zero2", PI_THERMAL_PROFILES["zero2"]

    return "default", PI_THERMAL_PROFILES["default"]

def evaluate_alerts(metrics):
    alerts = []
    if metrics["cpu_load"] >= 90:
        alerts.append("high_cpu")
    if metrics["mem_percent"] >= 90:
        alerts.append("high_ram")
    if metrics["disk_usage"] >= 95:
        alerts.append("high_disk")
    if metrics["temperature"] is not None and metrics["temperature"] >= metrics.get("temp_critical", TEMP_CRITICAL):
        alerts.append("high_temp")
    if metrics["disk_write_per_sec"] >= HEAVY_DISK_WRITE_KIB:
        alerts.append("heavy_disk_write")
    throttle = metrics["throttle"] or {}
    if throttle.get("undervoltage"):
        alerts.append("undervoltage")
    if throttle.get("throttled"):
        alerts.append("throttling")
    if throttle.get("freq_capped"):
        alerts.append("frequency_capped")
    if throttle.get("soft_temp_limit"):
        alerts.append("soft_temp_limit")
    return alerts

# Critical conditions lead the display, in the same severity groups as Doctor.
ALERT_CONDITIONS = {
    "undervoltage": ("Undervoltage", "red"),
    "throttling": ("CPU throttling", "red"),
    "high_temp": ("High CPU temperature", "red"),
    "high_disk": ("Root disk nearly full", "red"),
    "soft_temp_limit": ("Soft temperature limit", "yellow"),
    "frequency_capped": ("CPU frequency capped", "yellow"),
    "high_cpu": ("High CPU load", "yellow"),
    "high_ram": ("High RAM use", "yellow"),
    "heavy_disk_write": ("Heavy disk writes", "yellow"),
}


class AlertSession:
    def __init__(self):
        self.started = time.monotonic()
        self.sampled_at = self.started
        self.active = {}
        self.completed = deque(maxlen=100)
        self.unknown = set(ALERT_CONDITIONS)
        self.visible = False
        self.confirm_clear = False
        self.offset = 0
        self.scroll_anchor = None
        self.scroll_delta = 0

    def update(self, metrics, disk_write_verified):
        now = self.sampled_at = time.monotonic()
        ended = None
        throttle = metrics.get("throttle") or {}
        readings = {}
        for alert, key, text in (
            ("undervoltage", "undervoltage", "Detected"),
            ("throttling", "throttled", "Active"),
            ("soft_temp_limit", "soft_temp_limit", "Active"),
            ("frequency_capped", "freq_capped", "Active"),
        ):
            if type(throttle.get(key)) is bool:
                readings[alert] = text
        cores = metrics.get("core_loads")
        for alert, key, unit, precision, valid in (
            ("high_cpu", "cpu_load", "%", 1, cores and all(valid_process_percent(v, 100) for v in cores)),
            ("high_ram", "mem_percent", "%", 1, True),
            ("high_disk", "disk_usage", "%", 1, True),
            ("high_temp", "temperature", GLYPHS["temperature_unit"], 1, True),
            ("heavy_disk_write", "disk_write_per_sec", " KiB/s", 2, disk_write_verified),
        ):
            value = metrics.get(key)
            if alert == "high_temp":
                try:
                    measured = type(value) in (int, float) and math.isfinite(value)
                except OverflowError:
                    measured = False
            else:
                measured = valid_process_percent(value, 100 if unit == "%" else math.inf)
            if valid and measured:
                text = f"{value:.{precision}f}{unit}"
                readings[alert] = text if len(text) <= 20 else f"{value:.4g}{unit}"

        # The legacy predicates and watch log keep their original semantics.
        observed = set(metrics["active_alerts"])
        self.unknown = ALERT_CONDITIONS.keys() - readings.keys()
        for alert in ALERT_CONDITIONS:
            incident = self.active.get(alert)
            if alert in self.unknown:
                if incident is not None:
                    incident["gap"] = True
            elif alert in observed:
                if incident is None:
                    incident = self.active[alert] = {"first": now, "gap": False}
                incident.update(reading=readings[alert])
            elif incident is not None:
                if ended is None:
                    ended = datetime.now().astimezone()
                self.completed.appendleft((ended, alert, now - incident["first"], incident["gap"]))
                del self.active[alert]

    def handle_key(self, key):
        if key == "a":
            self.visible = not self.visible
            self.confirm_clear = False
        elif not self.visible:
            return False
        elif self.confirm_clear and key in ("y", "n"):
            if key == "y":
                self.completed.clear()
                if self.scroll_anchor and self.scroll_anchor[0][0] == "history":
                    self.scroll_anchor = None
            self.confirm_clear = False
        elif key == "c" and self.completed and not self.confirm_clear:
            self.confirm_clear = True
        elif key in ("up", "down", "j", "k"):
            self.scroll_delta += 1 if key in ("down", "j") else -1
        else:
            return False
        return True


def alert_elapsed(seconds):
    seconds = max(0, int(seconds))
    hours, seconds = divmod(seconds, 3600)
    minutes, seconds = divmod(seconds, 60)
    return f"{hours}h{minutes:02d}m" if hours else f"{minutes}m{seconds:02d}s"


def render_alerts(session, view, size):
    columns, height = size
    cap = {"minimal": 74, "compact": 76}.get(view["mode"], 86)
    width = min(columns - 2, cap)
    inner = width - 2
    if columns < 10 or height <= 0:
        if columns <= 0 or height <= 0:
            return ""
        signal = "!" if session.active or session.unknown else "a/q"
        if session.confirm_clear:
            signal = "Clear y/n" if columns >= 9 else "y/n"
        return colorize(signal[:columns], "yellow")

    bordered = inner >= 14 and height >= 3
    if bordered:
        lines = [GLYPHS["top_left"] + GLYPHS["horizontal"] * width + GLYPHS["top_right"]]
        bottom = GLYPHS["bottom_left"] + GLYPHS["horizontal"] * width + GLYPHS["bottom_right"]
    else:
        lines, bottom, inner = [], "", columns

    content = []
    anchors = []

    def mark(anchor):
        anchors.append((len(content), anchor))

    def wrapped(text, role=None, recovered=False):
        for line in textwrap.wrap(text, inner):
            if recovered:
                line = line.replace("Recovered", colorize("Recovered", "green"), 1)
            content.append(colorize(line, role) if role else line)

    def title(text):
        wrapped(text, "bold_cyan")

    def table(values, widths, role=None, recovered=False):
        if all(len(value) <= cols for value, cols in zip(values, widths)):
            cells = []
            for i, (value, cols) in enumerate(zip(values, widths)):
                cell_role = role if i == 0 else "green" if recovered and i == 2 else None
                cell = colorize(value, cell_role) if cell_role else value
                cells.append(cell + " " * (cols - len(value)))
            content.append("  ".join(cells))
        else:
            wrapped(" | ".join(values), role, recovered)

    unverified = len(session.active.keys() & session.unknown)
    verified = len(session.active) - unverified
    tab = f"DASHBOARD / ALERTS ({verified})"
    elapsed = alert_elapsed(session.sampled_at - session.started)
    navigation = ("a = dashboard | q = quit" if inner >= 24 else "a back | q quit")
    if inner < len(navigation):
        navigation = "a back | q"
    prompt = "Clear history? y/n" if session.confirm_clear else (
        "Up/Down | j/k scroll | c = clear" if inner >= 32 else "j/k | c clear")
    if session.confirm_clear and inner < len(prompt):
        prompt = "Clear? y/n"
    heading = f"SYSTEMPI v{SYSTEMPI_VERSION} Alerts"
    if len(heading) > inner:
        heading = "SYSTEMPI Alerts" if inner >= 15 else "Alerts"

    # A roomy Alerts viewport follows the dashboard's visual rhythm:
    # left-aligned labels, right-aligned shortcuts, one-cell side margins
    # and breathing room. Width controls pairing; height controls spacing.
    paired_header = bordered and inner >= 70 and height >= 10
    roomy = paired_header and height >= 18

    def two_sides(left, right):
        gap = inner - len(strip_ansi(left)) - len(strip_ansi(right))
        return left + " " * max(1, gap) + right

    chrome = [colorize(heading, "bold_cyan"), navigation]
    mark(("summary",))
    if paired_header:
        chrome = [
            two_sides(colorize(heading, "bold_cyan"), colorize(navigation, "dim")),
        ]
        if height >= 14:
            chrome.append("")
        chrome.extend([
            two_sides(tab, colorize(prompt, "yellow" if session.confirm_clear else "dim")),
            colorize(f"Session {elapsed}", "dim"),
        ])
        if roomy:
            chrome.append("")
    elif bordered and height >= 7:
        state_line = tab if len(tab) <= inner else f"ALERTS ({verified})"
        uncertainty = f" | {unverified} last-active" if unverified else (
            " | unverified" if session.unknown else "")
        if len(state_line + uncertainty) <= inner:
            state_line += uncertainty
        elif session.unknown and len(state_line) + 2 <= inner:
            state_line += " ?"
        chrome.append(state_line)
        chrome.append(prompt)
        session_time = f"Session {elapsed}"
        if height >= 8 and len(session_time) <= inner:
            chrome.append(session_time)
        else:
            wrapped(session_time)
    else:
        short = "a/q j/k c" if inner < 14 else "a/q | j/k | c"
        chrome = [colorize(short, "bold_cyan")] if height > len(lines) * 2 + 1 else []
        if not chrome:
            wrapped(short, "dim")
        wrapped(f"Alerts ({verified}) | Session {elapsed}", "bold_cyan")
        if session.confirm_clear:
            if chrome:
                chrome[0] = colorize("Clear? y/n", "yellow")
            elif bordered:
                return "\n".join(lines + [panel_line("Clear? y/n", width), bottom])
            else:
                return colorize("Clear? y/n", "yellow")

    if session.unknown:
        wrapped(f"{len(session.unknown)} readings unverified"
                + (f" | {unverified} last-active" if unverified else ""), "yellow")
    title("ACTIVE ALERTS")
    if not session.active:
        wrapped("No active alerts" if not session.unknown else "No verified active alerts",
                "green" if not session.unknown else "yellow")
    if any(i["gap"] for i in session.active.values()) or any(r[3] for r in session.completed):
        wrapped("* Span includes unverified time", "dim")

    wide = inner >= 70
    reading_width = min(20, inner - 52)
    active_columns = (9, 23, reading_width, 14)
    if wide and session.active:
        table(("Severity", "Condition", "Reading", "Active elapsed"), active_columns, "dim")
    for alert, (name, role) in ALERT_CONDITIONS.items():
        incident = session.active.get(alert)
        if incident is None:
            continue
        mark(("active", alert))
        severity = "Critical" if role == "red" else "Warning"
        age = alert_elapsed(session.sampled_at - incident["first"])
        reading = incident["reading"]
        last_active = alert in session.unknown
        if last_active:
            severity = ("Last crit" if role == "red" else "Last warn") if wide else severity + " (last)"
        gap = incident["gap"]
        if wide:
            table((severity, name, reading, age + (" *" if gap else "")), active_columns, role)
        else:
            wrapped(f"{severity} | {name}", role)
            wrapped(f"{reading} | {age}" + (" *" if gap else ""))
        if last_active:
            wrapped("Unverified | " + name, "yellow")

    mark(("heading",))
    if bordered:
        content.append(colorize(GLYPHS["horizontal"] * inner, "dim"))
    if paired_header:
        content.append(two_sides(colorize("RECENT HISTORY", "bold_cyan"),
                                 colorize("This session | newest first", "dim")))
        if roomy:
            content.append("")
    else:
        title("RECENT HISTORY")
        wrapped("This session | newest first", "dim")
    if not session.completed:
        wrapped("No completed incidents")
    elif wide:
        table(("Time", "Event", "Status", "Duration"), (8, 24, 12, 14), "dim")
    for incident in session.completed:
        ended, alert, duration, gap = incident
        mark(("history", incident))
        fields = (ended.strftime("%H:%M:%S"), ALERT_CONDITIONS[alert][0], "Recovered",
                  alert_elapsed(duration) + (" *" if gap else ""))
        if wide:
            table(fields, (8, 24, 12, 14), recovered=True)
        else:
            wrapped(f"{fields[0]} | {fields[1]}")
            wrapped(f"{fields[2]} | {fields[3]}", recovered=True)

    available = height - len(chrome) - (2 if bordered else 0)
    if available >= 2:
        available -= 1
        show_range = True
    else:
        show_range = False
    offset = session.offset
    if session.scroll_anchor is not None:
        anchor, delta = session.scroll_anchor
        for index, (start, key) in enumerate(anchors):
            if key == anchor:
                end = anchors[index + 1][0] if index + 1 < len(anchors) else len(content)
                offset = min(start + delta, end - 1)
                break
    offset += session.scroll_delta
    session.scroll_delta = 0
    session.offset = min(max(0, offset), max(0, len(content) - available))
    start, key = next((start, key) for start, key in reversed(anchors) if start <= session.offset)
    session.scroll_anchor = (key, session.offset - start)
    page = content[session.offset:session.offset + available]
    body = chrome + page
    if show_range:
        body.extend([""] * (available - len(page)))
        position = f"{session.offset + 1}-{session.offset + len(page)}/{len(content)}"
        body.append(colorize(truncate_display(position + " | j/k scroll", inner), "dim"))
    if not bordered:
        return "\n".join(body)
    lines.extend(panel_line(text, width) for text in body)
    lines.append(bottom)
    return "\n".join(lines)


def log_alert_events(state, active_alerts):
    now = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    new_alerts = [a for a in active_alerts if a not in state.active_alerts]
    for alert in new_alerts:
        state.session_alert_counts[alert] = state.session_alert_counts.get(alert, 0) + 1
    if not new_alerts:
        return
    try:
        state.event_log_path.parent.mkdir(parents=True, exist_ok=True)
        with state.event_log_path.open("a", encoding="utf-8") as fh:
            for alert in new_alerts:
                fh.write(f"{now} {alert}\n")
    except Exception:
        pass

def prepare_event_log(state):
    try:
        state.event_log_path.parent.mkdir(parents=True, exist_ok=True)
        state.event_log_path.touch(exist_ok=True)
    except Exception:
        pass

def render_minimal_dashboard(lines, metrics, state, width, bar_width, effective_view):
    minimal_bar = max(6, min(bar_width, 19))
    lines.append(section_title("MINIMAL ESSENTIALS", width))

    cpu_badge = status_badge(metrics["cpu_load"], CPU_THRESHOLD_LOW, CPU_THRESHOLD_MEDIUM)
    mem_badge = status_badge(metrics["mem_percent"], 70, 90)

    lines.append(metric_row("CPU Load", f"{metrics['cpu_load']:.1f}", "%", bar=percent_bar(metrics["cpu_load"], minimal_bar, CPU_THRESHOLD_LOW, CPU_THRESHOLD_MEDIUM), badge=cpu_badge, color=cpu_badge[1], width=width, bar_gap=6))

    if metrics["temperature"] is None:
        lines.append(metric_row("CPU Temp", "N/A", width=width))
    else:
        temp_badge = status_badge(metrics["temperature"], metrics["temp_warning"], metrics["temp_critical"])
        lines.append(metric_row("CPU Temp", f"{metrics['temperature']:.1f}", GLYPHS["temperature_unit"], bar=" " * minimal_bar, badge=temp_badge, color=temp_badge[1], width=width, bar_gap=6))
    disk_badge = status_badge(metrics["disk_usage"], 80, 95)
    swap_badge = status_badge(metrics["swap_percent"], 40, 75)

    lines.append(metric_row("RAM Usage", f"{metrics['mem_percent']:.1f}", "%", bar=percent_bar(metrics["mem_percent"], minimal_bar, 70, 90), badge=mem_badge, color=mem_badge[1], width=width, bar_gap=6))
    lines.append(metric_row("Swap Usage", f"{metrics['swap_percent']:.1f}", "%", bar=percent_bar(metrics["swap_percent"], minimal_bar, 40, 75), badge=swap_badge, color=swap_badge[1], width=width, bar_gap=6))
    lines.append(metric_row("Disk Usage", f"{metrics['disk_usage']:.1f}", "%", bar=percent_bar(metrics["disk_usage"], minimal_bar, 80, 95), badge=disk_badge, color=disk_badge[1], width=width, bar_gap=6))
    lines.append(metric_row("Net Total", f"{metrics['network_sent_per_sec'] + metrics['network_recv_per_sec']:.2f}", "KiB/s", color="white", width=width))
    lines.append(key_value_line("Uptime", colorize(metrics["uptime"], "white"), width, label_width=20))

    lines.append(divider(width))
    lines.append(section_title("MINIMAL HEALTH", width))

    if effective_view["show_power_details"] == "warning_only" and has_power_warning(metrics["throttle"], state.throttle_occurred_latch):
        render_power_rows(lines, metrics, state, width)

    health_badge = status_badge(metrics["system_health"], 80, 50, inverse=True)
    lines.append(metric_row("System Health", f"{metrics['system_health']}", "%", bar=percent_bar(metrics["system_health"], bar_width, 80, 50, inverse=True), badge=health_badge, color=health_badge[1], width=width, bar_gap=6))
    lines.append(render_health_why_line(health_why_with_limit(metrics["health_why"], effective_view.get("health_why_limit", 2)), width))
    lines.append(key_value_line(colorize("Profile ", "dim"), colorize("Minimal monitoring", "dim"), width))

def render_compact_dashboard(lines, metrics, state, width, bar_width):
    cpu_color = severity_color(metrics["cpu_load"], CPU_THRESHOLD_LOW, CPU_THRESHOLD_MEDIUM)
    temp_value = "N/A" if metrics["temperature"] is None else f"{metrics['temperature']:.0f}C"
    temp_color = "white" if metrics["temperature"] is None else severity_color(metrics["temperature"], metrics["temp_warning"], metrics["temp_critical"])
    mem_color = severity_color(metrics["mem_percent"], 70, 90)
    disk_color = severity_color(metrics["disk_usage"], 80, 95)
    net_total = metrics["network_sent_per_sec"] + metrics["network_recv_per_sec"]
    health_color = severity_color(metrics["system_health"], 80, 50, inverse=True)
    cpu_pct = f"{metrics['cpu_load']:.0f}%"
    ram_pct = f"{metrics['mem_percent']:.0f}%"
    disk_pct = f"{metrics['disk_usage']:.0f}%"
    health_pct = f"{metrics['system_health']}%"
    swap_color = severity_color(metrics["swap_percent"], 40, 75)
    swap_pct = f"{metrics['swap_percent']:.0f}%"
    uptime_short = format_compact_uptime(metrics["uptime"], width)
    uptime_label = "UP" if width < 58 else "UPTIME"
    lines.append(section_title("COMPACT SNAPSHOT", width))
    if width >= 58:
        lines.append(compact_three_metric_row([
            (colorize("CPU", "bold_cyan"), colorize(cpu_pct, cpu_color)),
            (colorize("TEMP", "bold_cyan"), colorize(temp_value, temp_color)),
            (colorize("HEALTH", "bold_cyan"), colorize(health_pct, health_color)),
        ], width))
        lines.append(compact_three_metric_row([
            (colorize("RAM", "bold_cyan"), colorize(ram_pct, mem_color)),
            (colorize("SWAP", "bold_cyan"), colorize(swap_pct, swap_color)),
            (colorize("DISK  ", "bold_cyan"), colorize(disk_pct, disk_color)),
        ], width))
        lines.append(compact_net_load_uptime_row(
            colorize("NET", "bold_cyan"),
            colorize(f"{net_total:.0f}k", "white"),
            colorize("LOAD", "bold_cyan"),
            colorize(f"{metrics['load_avg'][0]:.2f}", "white"),
            colorize(uptime_label, "bold_cyan"),
            colorize(uptime_short, "white"),
            width,
        ))
    else:
        lines.append(compact_dual_metric_row(colorize("CPU", "bold_cyan"), colorize(cpu_pct, cpu_color), colorize("TEMP", "bold_cyan"), colorize(temp_value, temp_color), width))
        lines.append(compact_dual_metric_row(colorize("RAM", "bold_cyan"), colorize(ram_pct, mem_color), colorize("SWAP", "bold_cyan"), colorize(swap_pct, swap_color), width))
        lines.append(compact_dual_metric_row(colorize("DISK", "bold_cyan"), colorize(disk_pct, disk_color), colorize("NET", "bold_cyan"), colorize(f"{net_total:.0f}k", "white"), width))
        lines.append(compact_dual_metric_row(colorize("HEALTH", "bold_cyan"), colorize(health_pct, health_color), colorize(uptime_label, "bold_cyan"), colorize(uptime_short, "white"), width))
    lines.append(divider(width))

    compact_bar = max(6, min(bar_width, 19))
    lines.append(section_title("COMPACT SYSTEM", width))
    lines.append(metric_row("CPU Load", f"{metrics['cpu_load']:.1f}", "%", bar=percent_bar(metrics["cpu_load"], compact_bar, CPU_THRESHOLD_LOW, CPU_THRESHOLD_MEDIUM), color=cpu_color, width=width, bar_gap=6))
    lines.append(metric_row("RAM Usage", f"{metrics['mem_percent']:.1f}", "%", bar=percent_bar(metrics["mem_percent"], compact_bar, 70, 90), color=mem_color, width=width, bar_gap=6))
    lines.append(metric_row("Disk Usage", f"{metrics['disk_usage']:.1f}", "%", bar=percent_bar(metrics["disk_usage"], compact_bar, 80, 95), color=disk_color, width=width, bar_gap=6))
    lines.append(metric_row("Net Total", f"{net_total:.2f}", "KiB/s", color="white", width=width))
    lines.append(divider(width))
    lines.append(section_title("COMPACT HEALTH", width))
    if has_power_warning(metrics["throttle"], state.throttle_occurred_latch):
        render_power_rows(lines, metrics, state, width)
    trend = sparkline(
        list(state.health_history),
        width=max(8, min(12, width - 24)),
        fixed_min=0,
        fixed_max=100,
    )
    lines.append(key_value_line("Trend", trend, width, label_width=18))
    lines.append(metric_row("System Health", f"{metrics['system_health']}", "%", bar=percent_bar(metrics["system_health"], compact_bar, 80, 50, inverse=True), color=health_color, width=width, bar_gap=6))
    lines.append(render_health_why_line(health_why_with_limit(metrics["health_why"], 2), width))
    lines.append(key_value_line(colorize("Profile ", "dim"), colorize("Compact monitoring", "dim"), width))

def balanced_rate(value):
    """Keep live Balanced rate fields at ten numeric cells, with explicit units."""
    if not valid_process_percent(value):
        return "N/A", ""
    units = ("KiB/s", "MiB/s", "GiB/s", "TiB/s", "PiB/s", "EiB/s")
    for unit in units:
        text = f"{value:.2f}"
        if len(text) <= 10:
            return text, unit
        if unit != units[-1]:
            value /= 1024
    return f"{value:.2e}", units[-1]


def render_balanced_processes(lines, state, width, bar_width):
    lines.append(divider(width))
    lines.append(section_title("TOP PROCESSES", width))
    cpu, ram = state._balanced_leaders

    def cell(label, reading, columns, stacked=False):
        name, value = reading
        if state._balanced_sample_failed and value not in ("N/A", "Warming up"):
            name, value = None, "STALE"
        prefix = f"{label:<4}"
        styled_prefix = colorize(label, "bold_cyan") + " " * (len(prefix) - len(label))
        if name is None:
            return styled_prefix + value

        value_width = 8 if label == "CPU" else 11
        name_width = columns - len(prefix) - 1 - value_width
        if len(value) > value_width or name_width < 2:
            if not stacked:
                return None
            numeric = styled_prefix + colorize(value, "green")
            if len(strip_ansi(numeric)) + len(" (name omitted)") <= width - 2:
                return numeric + " (name omitted)"
            return numeric
        safe = process_name_for_display(name, name_width)
        reading_text = colorize(f"{value:>{value_width}}", "green")
        return f"{styled_prefix}{reading_text} {safe:<{name_width}}"

    if bar_width >= 24:
        left = cell("CPU", cpu, 29)
        right = cell("RAM", ram, bar_width)
        if left is not None and right is not None:
            pair = doctor_pair(left, right, 34, width)
            if pair is not None:
                lines.append(pair)
                return

    for label, reading in (("CPU", cpu), ("RAM", ram)):
        content = cell(label, reading, min(32, width - 2), stacked=True)
        if len(strip_ansi(content)) > width - 2:
            content = f"{label} Resize" if width >= 12 else label
        lines.append(panel_line(truncate_display(content, width - 2), width))


def render_dashboard(metrics, state, view, refresh_interval, terminal_size=None):
    balanced_live = view.get("mode") == "balanced" and getattr(state, "_balanced_live", False)
    if terminal_size is None:
        live = balanced_live or (view.get("mode") == "doctor" and state._doctor_processes)
        terminal_size = live_terminal_size() if live else shutil.get_terminal_size((88, 24))
    terminal_width, terminal_height = terminal_size
    compact = view["compact"] or terminal_width < 72
    if view.get("mode") == "minimal":
        max_width = 74
    elif view.get("mode") == "compact":
        max_width = 76
    else:
        max_width = 86
    width = min(max(2, terminal_width - 2), max_width)
    bar_profile = "long" if balanced_live else view.get("bar_profile", "normal")
    if view.get("mode") == "doctor" and state._doctor_processes:
        bar_profile = "doctor_live"
    bar_width = choose_bar_width(width, compact, bar_profile)
    effective_view = view.copy()
    pair_doctor_rows = (
        view.get("mode") == "doctor" and state._doctor_processes and terminal_width >= 72
    )

    if width < 72:
        effective_view["show_cores"] = False
    if width < 64:
        effective_view["show_io_details"] = False
        effective_view["show_net_details"] = False

    lines = []
    render_top_panel(lines, width, metrics, refresh_interval)
    if view.get("mode") == "minimal":
        render_minimal_dashboard(lines, metrics, state, width, bar_width, effective_view)
        lines.append(GLYPHS["bottom_left"] + GLYPHS["horizontal"] * width + GLYPHS["bottom_right"])
        return "\n".join(lines)
    if view.get("mode") == "compact":
        render_compact_dashboard(lines, metrics, state, width, bar_width)
        lines.append(GLYPHS["bottom_left"] + GLYPHS["horizontal"] * width + GLYPHS["bottom_right"])
        return "\n".join(lines)

    lines.append(section_title("CPU / THERMAL", width))
    cpu_badge = status_badge(metrics["cpu_load"], CPU_THRESHOLD_LOW, CPU_THRESHOLD_MEDIUM)
    lines.append(metric_row(
        "CPU Load",
        f"{metrics['cpu_load']:.1f}",
        "%",
        bar=percent_bar(metrics["cpu_load"], bar_width, CPU_THRESHOLD_LOW, CPU_THRESHOLD_MEDIUM),
        badge=cpu_badge,
        color=cpu_badge[1],
        width=width,
    ))
    if effective_view["show_cores"]:
        lines.append(render_core_line(metrics["core_loads"], width))

    if metrics["temperature"] is None:
        lines.append(metric_row("CPU Temp", "N/A", width=width))
    else:
        temp_badge = status_badge(metrics["temperature"], metrics["temp_warning"], metrics["temp_critical"])
        lines.append(metric_row(
            "CPU Temp",
            f"{metrics['temperature']:.1f}",
            GLYPHS["temperature_unit"],
            bar=" " * bar_width if balanced_live and terminal_width >= 72 else None,
            badge=temp_badge,
            color=temp_badge[1],
            width=width,
        ))
    if view.get("mode") == "doctor":
        cpu_trend = sparkline(list(state.history["cpu"]), width=max(8, min(16, width - 24)))
        ram_trend = sparkline(list(state.history["ram"]), width=max(8, min(16, width - 24)))
        lines.append(key_value_line("CPU Trend", cpu_trend, width))
        lines.append(key_value_line("RAM Trend", ram_trend, width))

    freq_value, freq_unit, freq_color = format_frequency(metrics["frequency"])
    lines.append(metric_row("ARM Freq", freq_value, freq_unit, color=freq_color, width=width))
    if effective_view["show_uptime"]:
        lines.append(metric_row("Uptime", metrics["uptime"], width=width))
    if effective_view["show_load_average"]:
        lines.append(metric_row(
            "Load Avg",
            f"{metrics['load_avg'][0]:.2f} / {metrics['load_avg'][1]:.2f} / {metrics['load_avg'][2]:.2f}",
            "1/5/15",
            color="white",
            width=width,
        ))

    lines.append(divider(width))
    mem_title = "MEMORY / STORAGE" if view.get("mode") != "compact" else "COMPACT MEMORY / STORAGE"
    lines.append(section_title(mem_title, width))
    mem_badge = status_badge(metrics["mem_percent"], 70, 90)
    lines.append(metric_row(
        "RAM Usage",
        f"{metrics['mem_percent']:.1f}",
        "%",
        bar=percent_bar(metrics["mem_percent"], bar_width, 70, 90),
        badge=mem_badge,
        color=mem_badge[1],
        width=width,
    ))
    if effective_view["show_swap"]:
        swap_badge = status_badge(metrics["swap_percent"], 40, 75)
        lines.append(metric_row(
            "Swap Usage",
            f"{metrics['swap_percent']:.1f}",
            "%",
            bar=percent_bar(metrics["swap_percent"], bar_width, 40, 75),
            badge=swap_badge,
            color=swap_badge[1],
            width=width,
        ))
    disk_badge = status_badge(metrics["disk_usage"], 80, 95)
    lines.append(metric_row(
        "Disk Usage",
        f"{metrics['disk_usage']:.1f}",
        "%",
        bar=percent_bar(metrics["disk_usage"], bar_width, 80, 95),
        badge=disk_badge,
        color=disk_badge[1],
        width=width,
    ))
    if balanced_live or (view.get("mode") == "doctor" and state._doctor_processes):
        free = state._balanced_disk_free
        free_value, unit = "N/A", ""
        if free is not None:
            gib = free / 1024**3
            free_value = f"{gib:.1f}" if gib < 1_000_000 else f"{gib:.4g}"
            unit = "GiB"
        if 21 + max(10, len(free_value)) <= width - 4:
            lines.append(metric_row("Disk Free", free_value, unit,
                                    color=disk_badge[1] if free is not None else None, width=width))
        else:
            free_text = f"{free_value} {unit}".rstrip()
            if len(free_text) + 10 > width - 4:
                free_text = "Resize"
            lines.append(key_value_line("Disk Free", free_text, width, label_width=10))
    def rate_row(label, value, color):
        text, unit = balanced_rate(value) if balanced_live else (f"{value:.2f}", "KiB/s")
        return metric_row(label, text, unit, color=color, width=width)

    if effective_view["show_io_details"]:
        lines.append(rate_row("Disk Read", metrics["disk_read_per_sec"], "magenta"))
        lines.append(rate_row("Disk Write", metrics["disk_write_per_sec"], "magenta"))

    lines.append(divider(width))
    net_title = "NETWORK" if view.get("mode") != "compact" else "COMPACT NETWORK"
    lines.append(section_title(net_title, width))
    if effective_view["show_net_details"]:
        lines.append(rate_row("Sent", metrics["network_sent_per_sec"], "white"))
        lines.append(rate_row("Received", metrics["network_recv_per_sec"], "white"))
    total_rate = metrics["network_sent_per_sec"] + metrics["network_recv_per_sec"]
    net_total, net_unit = balanced_rate(total_rate) if balanced_live else (f"{total_rate:.2f}", "KiB/s")
    if view.get("mode") == "doctor" or balanced_live:
        trend_width = (bar_width if balanced_live
                       else max(8, min(16, width - 24)))
        net_trend = sparkline(list(state.history["net"]), width=trend_width)
        network_pair = None
        if pair_doctor_rows or (balanced_live and terminal_width >= 72):
            total = f"{'Net Total':<14}{colorize(f'{net_total:>10}', 'white')} {net_unit}".rstrip()
            right = net_trend if balanced_live else f"{'Net Trend':<14}{net_trend}"
            network_pair = doctor_pair(total, right, 34, width)
        if network_pair is not None:
            lines.append(network_pair)
        else:
            lines.append(metric_row("Net Total", net_total, net_unit, color="white", width=width))
            lines.append(key_value_line("Net Trend", net_trend, width))
    else:
        lines.append(metric_row("Net Total", net_total, net_unit, color="white", width=width))

    if metrics["hailo_available"]:
        lines.append(divider(width))
        lines.append(section_title("NPU / AI HAT", width))
        render_hailo_rows(lines, metrics, width, bar_width, pair_doctor_rows)

    if balanced_live:
        render_balanced_processes(lines, state, width, bar_width)
    lines.append(divider(width))
    lines.append(section_title("POWER / HEALTH", width))
    if effective_view["show_power_details"] is True:
        pair_power = pair_doctor_rows or (balanced_live and terminal_width >= 72)
        render_power_rows(lines, metrics, state, width, bar_width if pair_power else None)
    elif effective_view["show_power_details"] == "warning_only" and has_power_warning(metrics["throttle"], state.throttle_occurred_latch):
        render_power_rows(lines, metrics, state, width)

    if effective_view.get("health_trend_width", "normal") != "off":
        trend = sparkline(
            list(state.history["health"]),
            width=bar_width,
            fixed_min=0,
            fixed_max=100,
        )
        lines.append(metric_row("Health Trend", "", bar=trend, width=width))
    if metrics["temperature"] is not None and view.get("mode") in ("balanced", "doctor"):
        temp_trend = sparkline(list(state.history["temp"]), width=max(8, min(16, width - 24)))
        lines.append(key_value_line("Temp Trend", temp_trend, width))
    health_badge = status_badge(metrics["system_health"], 80, 50, inverse=True)
    lines.append(metric_row(
        "System Health",
        f"{metrics['system_health']}",
        "%",
        bar=percent_bar(metrics["system_health"], bar_width, 80, 50, inverse=True),
        badge=health_badge,
        color=health_badge[1],
        width=width,
    ))
    if effective_view["show_storage_health"]:
        storage_badge = status_badge(metrics["storage_health"], 80, 50, inverse=True)
        lines.append(metric_row(
            "Storage Health",
            f"{metrics['storage_health']}",
            "%",
            bar=percent_bar(metrics["storage_health"], bar_width, 80, 50, inverse=True),
            badge=storage_badge,
            color=storage_badge[1],
            width=width,
        ))
    stability_badge = status_badge(metrics["system_stability"], 80, 50, inverse=True)
    lines.append(render_health_why_line(health_why_with_limit(metrics["health_why"], effective_view.get("health_why_limit", 3)), width))
    if effective_view["show_stability_avg"]:
        lines.append(metric_row(
            "Stability Avg",
            f"{metrics['system_stability']:.1f}",
            "%",
            bar=percent_bar(metrics["system_stability"], bar_width, 80, 50, inverse=True),
            badge=stability_badge,
            color=stability_badge[1],
            width=width,
        ))
    if view.get("mode") == "doctor":
        if not metrics.get("_cached_redraw"):
            refresh_package_update_status(state)
        metrics["updates_status"] = state.updates_status
        metrics["update_count"] = state.update_count
        lines.append(divider(width))
        active_alerts = metrics.get("active_alerts", [])
        alert_text = ", ".join(active_alerts[:3]) if active_alerts else "none"

        repo_label = ""
        repo_status = ""
        if state.repo_check_monitor:
            repo_label = "Repo"
            repo_status = state.repo_check_monitor.get_status()

        heading_index = len(lines)
        lines.append(section_title("DOCTOR INSIGHT", width))
        doctor_pairs = [
            ("Cooling", metrics["cooling_status"], "Power", metrics["power_stability"]),
            ("Workload", metrics["workload_profile"], "Storage", metrics["storage_insight"]),
            ("System", f"{format_pi_model_display(metrics['pi_model'])} [{metrics['thermal_profile_name']}]", "Arch", metrics["architecture"]),
            ("RAM", f"{metrics['total_ram_gb']:.1f} GiB", "Updates", metrics["updates_status"]),
        ]
        if not state._doctor_processes and state.repo_check_monitor:
            doctor_pairs.extend([
                ("Top CPU", metrics["top_cpu_process"], repo_label, repo_status),
                ("Top RAM", metrics["top_mem_process"], "Alerts", alert_text),
            ])
        elif not state._doctor_processes:
            doctor_pairs.extend([
                ("Top CPU", metrics["top_cpu_process"], "Alerts", alert_text),
                ("Top RAM", metrics["top_mem_process"], "", ""),
            ])
        if state._doctor_processes and terminal_width >= 72:
            column_widths = doctor_column_widths(width, 0.5)
        else:
            two_column_pairs = [pair for pair in doctor_pairs if pair[2] or pair[3]]
            left_lengths = [len(f"{label:<9} {value}") for label, value, _, _ in two_column_pairs]
            right_lengths = [len(f"{label:<9} {value}") for _, _, label, value in two_column_pairs]
            max_left = max(left_lengths) if left_lengths else 20
            max_right = max(right_lengths) if right_lengths else 20
            column_width = max(20, max(24, width - 4) - 5)
            left_width = column_width // 2
            right_width = column_width - left_width
            if max_left > left_width and max_right < right_width:
                left_width += min(max_left - left_width, right_width - max_right)
            elif max_right > right_width and max_left < left_width:
                left_width -= min(max_right - right_width, left_width - max_left)
            column_widths = doctor_column_widths(width, left_width / column_width)
        for left_label, left_value, right_label, right_value in doctor_pairs:
            lines.append(doctor_dual_metric_row(
                left_label, left_value, right_label, right_value, width,
                column_widths, live=state._doctor_processes,
            ))
        if state._doctor_processes:
            lines.extend(doctor_insight_status(active_alerts, repo_status, width, column_widths))
            columns = doctor_process_columns(state)
            # Reserve the bottom border and keep the original seven-line
            # Insight budget when the pre-existing frame cannot fit.
            available = terminal_height - len(lines) - 1
            process_lines = render_doctor_processes(columns, width, available, column_widths[0])
            fallback_room = max(available, heading_index + 7 - len(lines))
            if process_lines is not None:
                lines[heading_index - 1:heading_index - 1] = process_lines
            elif fallback_room >= 2:
                lines.extend(doctor_process_fallback(columns, width))
                if available >= 3 and width >= 26:
                    lines.append(doctor_process_caption(width, limit=1))
            elif fallback_room == 1:
                summary = compact_process_summary(columns, width - 2)
                lines.append(panel_line(truncate_display(summary, width - 2), width))
            else:
                # Both status lines are needed. Put the compact process
                # summary in the heading without growing the frame.
                inner = width - 2
                summary = compact_process_summary(columns, inner, in_heading=True)
                lines[heading_index] = panel_line(
                    colorize(truncate_display(summary, inner), "bold_cyan"), width
                )
    lines.append(GLYPHS["bottom_left"] + GLYPHS["horizontal"] * width + GLYPHS["bottom_right"])

    return "\n".join(lines)

def format_uptime(seconds):
    days = int(seconds // 86400)
    hours = int((seconds % 86400) // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    if days > 0:
        return f"{days}d {hours}h {minutes}m {secs}s"
    return f"{hours}h {minutes}m {secs}s"

def valid_process_percent(value, maximum=math.inf):
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    try:
        return math.isfinite(value) and 0 <= value <= maximum
    except OverflowError:
        return False


def sample_doctor_processes(state, processes):
    warmup = state._process_sample_at is None
    cpu_rows, ram_rows = [], []
    cpu_seen = ram_seen = False
    cpu_winner = ram_winner = None

    def keep_rank(heap, value, pid, name):
        entry = (value, -pid, name)
        if len(heap) < PROCESS_RANK_LIMIT:
            heapq.heappush(heap, entry)
        elif entry > heap[0]:
            heapq.heapreplace(heap, entry)

    for proc in processes:
        try:
            info = proc.info
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
        name = info.get("name")
        if not isinstance(name, str) or not name:
            name = "unknown"
        cpu, ram = info.get("cpu_percent"), info.get("memory_percent")
        if valid_process_percent(cpu):
            cpu_seen = True
            if cpu > 0:
                if cpu_winner is None or cpu > cpu_winner[0]:
                    cpu_winner = (cpu, name)
                if not warmup:
                    keep_rank(cpu_rows, cpu, proc.pid, name)
        ram_valid = valid_process_percent(ram, 100)
        if ram_valid:
            ram_seen = True
            if ram > 0:
                keep_rank(ram_rows, ram, proc.pid, name)
        # Keep the shared legacy winner formatting and first-winner tie order.
        legacy_ram = ram if ram_valid else 0.0
        if ram_winner is None or legacy_ram > ram_winner[0]:
            ram_winner = (legacy_ram, name)

    def snapshot(heap):
        return tuple((name, -pid, value) for value, pid, name in sorted(heap, reverse=True))

    # Commit only once the iterator has completed. An interrupted walk leaves
    # the previous complete sample and its age intact.
    cpu_status = "Warming up" if warmup else "No measured CPU load"
    if not cpu_seen:
        cpu_status = "N/A"
    state._process_rankings = (
        (snapshot(cpu_rows), cpu_status),
        (snapshot(ram_rows), "No measured RAM use" if ram_seen else "N/A"),
    )
    state._process_sample_at = time.monotonic()
    state._process_sample_failed = False
    if ram_winner:
        state.last_top_mem_process = legacy_process_winner(ram_winner[1], ram_winner[0])
    state.last_top_cpu_process = (
        legacy_process_winner(cpu_winner[1], cpu_winner[0]) if cpu_winner else "N/A"
    )


def refresh_doctor_processes(state):
    now = time.monotonic()
    last_attempt = state._process_attempt_at
    if last_attempt is not None and now - last_attempt < PROCESS_CHECK_INTERVAL:
        return
    state._process_attempt_at = now
    try:
        sample_doctor_processes(state, psutil.process_iter(["name", "memory_percent", "cpu_percent"]))
    except Exception:
        state._process_sample_failed = True


def collect_metrics(state, boot_time, core_loads=None):
    temperature, frequency, throttle = state.pi_monitor.get_stats()
    pi_model = state.pi_model
    thermal_profile_name, thermal_profile = thermal_profile_for_model(pi_model)
    mem_percent = psutil.virtual_memory().percent
    if core_loads is None:
        core_loads = psutil.cpu_percent(interval=None, percpu=True)

    if core_loads:
        cpu_load = sum(core_loads) / len(core_loads)
    else:
        cpu_load = 0.0
    root_disk = psutil.disk_usage('/')  # Monitor root disk usage
    disk_usage = root_disk.percent
    balanced_live = getattr(state, "_balanced_live", False)
    if balanced_live or state._doctor_processes:
        free = getattr(root_disk, "free", None)
        state._balanced_disk_free = free if valid_process_percent(free) else None
    disk_read_per_sec, disk_write_per_sec = get_disk_io(state)
    network_sent_per_sec, network_recv_per_sec = get_network_usage(state)
    system_load_avg = get_system_load_average()
    swap_percent = get_swap_usage()

    hailo_snap = state.hailo_monitor.get_stats()
    hailo_temp = hailo_snap["temp_c"] if hailo_snap else None
    system_health = calculate_system_health(
        cpu_load,
        temperature,
        mem_percent,
        disk_usage,
        throttle,
        thermal_profile,
        hailo_temp=hailo_temp,
    )

    state.health_history.append(system_health)
    state.health_total += system_health
    state.health_sample_count += 1

    system_stability = state.health_total / state.health_sample_count
    storage_health = calculate_storage_health(
        disk_usage,
        disk_write_per_sec
    )

    if throttle and (
        throttle.get("throttled")
        or throttle.get("undervoltage")
        or throttle.get("freq_capped")
        or throttle.get("soft_temp_limit")
        or throttle.get("undervoltage_occurred")
        or throttle.get("freq_capped_occurred")
        or throttle.get("throttling_occurred")
        or throttle.get("soft_temp_limit_occurred")
    ):
        state.throttle_occurred_latch = True

    net_total = network_sent_per_sec + network_recv_per_sec
    state.history["cpu"].append(cpu_load)
    state.history["ram"].append(mem_percent)
    state.history["net"].append(net_total)
    state.history["health"].append(system_health)
    if temperature is not None:
        state.history["temp"].append(temperature)

    top_cpu_process = state.last_top_cpu_process
    top_mem_process = state.last_top_mem_process
    now = time.time()
    if state._doctor_processes:
        refresh_doctor_processes(state)
        top_cpu_process = state.last_top_cpu_process
        top_mem_process = state.last_top_mem_process
    elif now - state.last_process_check >= PROCESS_CHECK_INTERVAL:
        try:
            mem_procs = []
            cpu_procs = []
            attributes = ["name", "memory_percent", "cpu_percent"]
            if balanced_live:
                # psutil shares the RSS read with memory_percent within
                # process_iter's existing oneshot context.
                attributes.append("memory_info")
                cpu_measured = False
                cpu_leader = ram_leader = None
            for proc in psutil.process_iter(attributes):
                info = proc.info
                name = info.get("name") or "unknown"
                mem = info.get("memory_percent") or 0.0
                cpu = info.get("cpu_percent")
                if balanced_live:
                    if not isinstance(name, str):
                        name = "unknown"
                    if not valid_process_percent(mem, 100):
                        mem = 0.0
                    if valid_process_percent(cpu):
                        cpu_measured = True
                        if cpu > 0 and (cpu_leader is None or cpu > cpu_leader[1]):
                            cpu_leader = (name, cpu)
                    else:
                        cpu = None
                    rss = getattr(info.get("memory_info"), "rss", None)
                    if valid_process_percent(rss) and (ram_leader is None or rss > ram_leader[1]):
                        ram_leader = (name, rss)
                mem_procs.append((name, mem))
                if cpu and cpu > 0:
                    cpu_procs.append((name, cpu))
            mem_winner = (legacy_process_winner(*max(mem_procs, key=lambda x: x[1]))
                          if mem_procs else top_mem_process)
            cpu_winner = (legacy_process_winner(*max(cpu_procs, key=lambda x: x[1]))
                          if cpu_procs else "N/A")
            top_mem_process, top_cpu_process = mem_winner, cpu_winner
            if balanced_live:
                if not cpu_measured:
                    cpu_result = (None, "N/A")
                elif not state._balanced_cpu_primed:
                    cpu_result = (None, "Warming up")
                elif cpu_leader is None:
                    cpu_result = (None, "No measured load")
                else:
                    cpu_result = (cpu_leader[0], process_percent_text(cpu_leader[1]))
                ram_result = (None, "N/A")
                if ram_leader is not None:
                    mib = ram_leader[1] / 1024**2
                    value = f"{mib:.1f}" if mib == 0 or 0.1 <= mib < 1_000_000 else f"{mib:.4g}"
                    ram_result = (ram_leader[0], f"{value} MiB")
                state._balanced_leaders = (cpu_result, ram_result)
                state._balanced_cpu_primed |= cpu_measured
                state._balanced_sample_failed = False
        except Exception:
            if balanced_live:
                state._balanced_sample_failed = True
        state.last_top_cpu_process = top_cpu_process
        state.last_top_mem_process = top_mem_process
        state.last_process_check = now

    metrics = {
        "temperature": temperature,
        "frequency": frequency,
        "throttle": throttle,
        "mem_percent": mem_percent,
        "core_loads": core_loads,
        "cpu_load": cpu_load,
        "disk_usage": disk_usage,
        "disk_read_per_sec": disk_read_per_sec,
        "disk_write_per_sec": disk_write_per_sec,
        "network_sent_per_sec": network_sent_per_sec,
        "network_recv_per_sec": network_recv_per_sec,
        "network_interface": state.network_interface,
        "load_avg": system_load_avg,
        "swap_percent": swap_percent,
        "system_health": system_health,
        "system_stability": system_stability,
        "storage_health": storage_health,
        "uptime": format_uptime(time.time() - boot_time),
        "health_why": health_explainability(
            cpu_load, temperature, mem_percent, disk_usage, throttle, thermal_profile["warning"],
            health=system_health, hailo_temp=hailo_temp, write_rate=disk_write_per_sec,
        ),
        "pi_model": pi_model,
        "thermal_profile_name": thermal_profile_name,
        "temp_warning": thermal_profile["warning"],
        "temp_critical": thermal_profile["critical"],
        "architecture": platform.machine(),
        "total_ram_gb": psutil.virtual_memory().total / (1024**3),
        "top_cpu_process": top_cpu_process,
        "top_mem_process": top_mem_process,
        "updates_status": state.updates_status,
        "update_count": state.update_count,
    }

    hailo = hailo_snap
    metrics["hailo_available"]    = hailo is not None
    metrics["hailo_nnc_util"]     = hailo["nnc_util"]     if hailo else None
    metrics["hailo_cpu_util"]     = hailo["cpu_util"]     if hailo else None
    metrics["hailo_ram_util"]     = hailo["ram_util"]     if hailo else None
    metrics["hailo_ram_used_mb"]  = hailo["ram_used_mb"]  if hailo else None
    metrics["hailo_ram_total_mb"] = hailo["ram_total_mb"] if hailo else None
    metrics["hailo_temp_c"]       = hailo["temp_c"]       if hailo else None
    metrics["hailo_voltage_mv"]   = hailo["voltage_mv"]   if hailo else None

    metrics["cooling_status"] = cooling_assessment(metrics)
    metrics["power_stability"] = power_stability_assessment(metrics, state)
    metrics["workload_profile"] = workload_profile(metrics)
    metrics["storage_insight"] = storage_insight(metrics)
    return metrics

def snapshot_to_text(metrics):
    plain = [
        "SystemPi Snapshot Report",
        "=======================",
    ]
    for key in sorted(metrics.keys()):
        plain.append(f"{key}: {metrics[key]}")
    return "\n".join(plain)

def export_snapshot(metrics, export_format, output_path):
    if export_format == "json":
        payload = json.dumps(metrics, indent=2, sort_keys=True, default=str)
    else:
        payload = snapshot_to_text(metrics)
    with open(output_path, "w", encoding="utf-8") as fh:
        fh.write(payload + "\n")

def parse_args():
    parser = argparse.ArgumentParser(description="systempi realtime dashboard")
    parser.add_argument(
        "--version",
        action="version",
        version=f"systempi {SYSTEMPI_VERSION}",
        help="show the installed SystemPi version and exit",
    )
    parser.add_argument("--compact", action="store_true", help="smaller layout for narrow terminals")
    parser.add_argument("--theme", choices=sorted(THEMES.keys()), default="default", help="color theme")
    parser.add_argument("--refresh", type=float, default=1.0, help="refresh interval in seconds (example: 0.5)")
    parser.add_argument("--interface", help="network interface to monitor (example: eth0, wlan0)")
    parser.add_argument("--no-color", action="store_true", help="disable ANSI colors")
    parser.add_argument(
        "--glyphs",
        choices=("auto", "unicode", "ascii"),
        default="auto",
        help="dashboard glyph set (auto selects a terminal-compatible set)",
    )
    parser.add_argument("--once", action="store_true", help="render one snapshot and exit")
    parser.add_argument("--export", choices=["text", "json"], help="export once snapshot to file")
    parser.add_argument("--output", help="export output path for --once")
    parser.add_argument(
        "--repo-check",
        action="store_true",
        help="doctor mode only: check configured repositories using a private user cache",
    )
    parser.add_argument("--watch", action="store_true", help="enable background alert event logging")
    parser.add_argument("--history", action="store_true", help="print recent alert event history and exit")
    parser.add_argument(
        "--variation",
        "--variant",
        "--var",
        choices=sorted(VARIATIONS.keys()),
        default="balanced",
        help=(
            "dashboard layout variation: balanced (full default dashboard), "
            "compact (same style, smaller terminal friendly), "
            "minimal (clean essential-only mode), doctor (diagnostic-focused mode)"
        ),
    )
    args = parser.parse_args()
    if not math.isfinite(args.refresh) or args.refresh <= 0:
        parser.error("--refresh must be a finite value greater than 0")
    if args.export and not args.once:
        parser.error("--export requires --once")
    if args.export and not args.output:
        parser.error("--output is required when using --export")
    if args.repo_check and args.variation != "doctor":
        parser.error("--repo-check requires --variation doctor")
    if args.repo_check and args.once:
        parser.error("--repo-check cannot be used with --once")
    return args

def main():
    args = parse_args()

    configure_glyphs(args.glyphs)

    if args.no_color:
        disable_colors()
    else:
        apply_theme(args.theme)

    view = resolve_view_config(args)
    if args.history:
        event_log_path = default_log_path()
        if event_log_path.exists():
            lines = event_log_path.read_text(encoding="utf-8").splitlines()[-40:]
            print("\n".join(lines) if lines else "No event history yet.")
        else:
            print("No event history yet.")
        return

    if args.interface:
        interfaces = psutil.net_io_counters(pernic=True)
        if args.interface not in interfaces:
            available = ", ".join(sorted(interfaces.keys())) or "none"
            print(
                f"error: interface '{args.interface}' not found. Available interfaces: {available}",
                file=sys.stderr,
            )
            sys.exit(2)

    boot_time = psutil.boot_time()
    state = SystemState(interface=args.interface, refresh_interval=args.refresh, repo_check=args.repo_check)
    if args.watch:
        prepare_event_log(state)

    renderer = TerminalRenderer(view["mode"])
    state._doctor_processes = view["mode"] == "doctor" and not args.once and renderer.enabled
    state._balanced_live = view["mode"] == "balanced" and not args.once and renderer.enabled

    interactive = not args.once and renderer.enabled and renderer.input_enabled
    session = state.alert_session = AlertSession() if interactive else None
    if session is not None:
        renderer.alerts_shortcut = True

    def show_current(size, cached_frame=None):
        if session.visible:
            frame = render_alerts(session, view, size)
        elif cached_frame is not None:
            frame = cached_frame
        else:
            cached = dict(metrics, _alerts_shortcut=True, _cached_redraw=True)
            frame = render_dashboard(cached, state, view, args.refresh, terminal_size=size)
        renderer.render(frame, size, metrics["active_alerts"], state.repo_check_monitor)

    def handle_key(key):
        if key != "a" and not session.visible:
            return
        size = live_terminal_size()
        if key in ("c", "y") and size[0] < 3:
            return  # A confirmation needs enough room to show y/n.
        if session.handle_key(key):
            show_current(size, dashboard_frame if size == terminal_size else None)

    state.pi_monitor.wait_ready()
    state.hailo_monitor.wait_ready()
    first_core_loads = psutil.cpu_percent(interval=0.1, percpu=True)

    try:
        if not args.once:
            renderer.start()
        while True:
            metrics = collect_metrics(state, boot_time, first_core_loads)
            first_core_loads = None
            metrics["active_alerts"] = evaluate_alerts(metrics)
            if args.watch:
                log_alert_events(state, metrics["active_alerts"])
            state.active_alerts = metrics["active_alerts"]
            terminal_size = live_terminal_size() if renderer.enabled and not args.once else None
            if session is not None:
                session.update(metrics, state.disk_write_verified)
            if session is not None and session.visible:
                if view["mode"] == "doctor":
                    refresh_package_update_status(state)
                dashboard_frame = None
            else:
                dashboard_frame = render_dashboard(
                    dict(metrics, _alerts_shortcut=True) if session else metrics,
                    state,
                    view=view,
                    refresh_interval=args.refresh,
                    terminal_size=terminal_size,
                )

            if args.once:
                print(dashboard_frame)
                if args.export:
                    export_snapshot(metrics, args.export, args.output)
            elif session is not None:
                show_current(terminal_size, dashboard_frame)
            else:
                renderer.render(dashboard_frame, terminal_size, metrics["active_alerts"], state.repo_check_monitor)

            if args.once:
                break

            if session is not None:
                keep_running = renderer.wait_for_next_frame(args.refresh, handle_key)
            else:
                keep_running = renderer.wait_for_next_frame(args.refresh)
            if not keep_running:
                break

    finally:
        if not args.once:
            cleanup_terminal(renderer)
        if state.repo_check_monitor:
            state.repo_check_monitor.stop()
        state.pi_monitor.stop()
        state.hailo_monitor.stop()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
