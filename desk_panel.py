#!/usr/bin/env python3
"""Desk Panel: a read-only desk panel for an old iPad (Safari 12) that shows Claude Code status and Mac stats.

The helper runs on the Mac:

* Claude Code posts session events to ``/hook/<event>`` through ``type: "http"`` hooks. Those requests are accepted
  only from loopback, only with the hook secret header and only as JSON, and they change nothing but the session list.
* The iPad loads the page and polls ``/api/data`` with the panel key in the ``X-Panel-Key`` header. Requests are
  accepted only from loopback, the Mac's own Ethernet or Wi-Fi subnets, or IPv6 link-local addresses.
* Claude usage comes from ``~/.claude/state/claude-usage.json``, which the user's status line script writes from the
  ``rate_limits`` data Claude Code hands it. This program never reads Claude credentials.

Standard library only, and no subprocesses: this Mac slows down when many short-lived processes spawn, so Mac stats
come from in-process calls into libSystem (``ctypes``). One exception, off by default: with ``github_due`` on, one
``gh search issues`` runs every 10 minutes while the iPad is watching (at most 6 an hour), because GitHub needs the
user's ``gh`` sign-in and reading it any other way would also spawn a process.
"""

from __future__ import annotations

import ctypes
import hmac
import ipaddress
import json
import os
import re
import secrets
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
from datetime import date, datetime, timedelta
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

VERSION = "0.2.0"
HERE = Path(__file__).resolve().parent
WEB_DIR = HERE / "web"
CONFIG_DIR = Path(os.environ.get("DESK_PANEL_CONFIG_DIR", str(Path.home() / ".config" / "desk-panel")))
USAGE_DIR = Path(os.environ.get("DESK_PANEL_USAGE_DIR", str(Path.home() / ".claude" / "state")))
USAGE_WINDOWS = ("five_hour", "seven_day")   # files claude-usage-<window>.json, one per window

STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/panel.js": ("panel.js", "text/javascript; charset=utf-8"),
    "/panel.css": ("panel.css", "text/css; charset=utf-8"),
    "/design.js": ("design.js", "text/javascript; charset=utf-8"),     # Design control, loaded only with ?design=1
    "/design.css": ("design.css", "text/css; charset=utf-8"),
    "/apple-touch-icon.png": ("apple-touch-icon.png", "image/png"),        # home-screen icon
    "/apple-touch-icon-precomposed.png": ("apple-touch-icon.png", "image/png"),
    "/favicon.ico": ("apple-touch-icon.png", "image/png"),
}
# Offline copy for the iPad (HTML5 Application Cache, which iOS 12 Safari keeps for home-screen apps over plain http,
# where service workers need https): with it the app opens even while the Mac is off and retries, instead of a white
# screen that only a force-quit clears (2026-12-03 and 2026-12-07). The page itself (/) is cached as the master entry;
# /api/data is never cached (NETWORK: *). The version line changes with web_version(), which makes the iPad refetch.
APPCACHE_PATH = "/panel.appcache"
APPCACHE_FILES = ("panel.css", "panel.js", "apple-touch-icon.png")
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data:; "
       "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")

HOOK_EVENTS = {"start", "prompt", "tool", "notify", "stop", "stopfail", "end"}
HOOK_MAX_BODY = 16 * 1024 * 1024   # PostToolUse bodies carry tool output; drained, never parsed whole
HOOK_SCAN_BYTES = 64 * 1024        # the fields we need sit at the start of the JSON
ACTIVE_WINDOW_S = 30               # stats and weather are sampled only while the iPad polled this recently
WEATHER_EVERY_S = 15 * 60
AIR_EVERY_S = 30 * 60              # Google Air Quality: at most 48 calls a day, shared quota 300/day with the phone widget
AIR_URL = "https://airquality.googleapis.com/v1/currentConditions:lookup"
CLOCKIFY_EVERY_S = 3600 // 10      # Clockify: 10 GETs an hour (Rajesh Namase, 2026-12-02; 20/h left scripts sharing the key refused for hours); Free workspaces may be capped
CLOCKIFY_BACKOFF_MAX_S = 30 * 60   # at 30 requests an hour (clockify.me/help, read 2026-12-02), so a 429 waits, doubling
CLOCKIFY_API = "https://api.clockify.me/api/v1"
DUE_EVERY_S = 10 * 60              # GitHub due list: one gh search every 10 minutes while the iPad watches
DUE_DAYS_AHEAD = 7                 # same window as the daily pending reminder
DUE_RE = re.compile(r"\s*\(due ([0-9]{4}-[0-9]{2}-[0-9]{2})\)\s*$")
GH_CANDIDATES = ("/opt/homebrew/bin/gh", "/usr/local/bin/gh", "/usr/bin/gh")

DEFAULT_CONFIG = {
    "port": 8790,
    "latitude": None,
    "longitude": None,
    "place": "",
    "night_start_hour": 22,
    "night_end_hour": 7,
    "clock_24h": False,
    "usage_accounts": [],            # Claude accounts whose usage to show (config folder name without the dot); [] = all found
    "account_labels": {},
    "clockify_goals": [],            # e.g. [{"label": "Work", "hours": 100, "projects": ["Project A", "Project B"]}]            # e.g. {"claude-techlila": "TechLila"}; default "Main" for claude, else the folder suffix
    "clockify_api_key": "",          # Clockify > Profile settings > API; read fresh each minute, no restart needed
    "clockify_paused_until": "",     # local time, e.g. "2026-12-03T22:30": no Clockify calls until then, so another script
                                     # sharing the key gets the hourly cap; the cached figures stay on screen
    "aqi_key_file": "~/.config/google-airquality-api-key",   # the S23 widget's key; sent as a header, never logged
    "github_due": False,             # list your open GitHub issues whose title ends "(due YYYY-MM-DD)", due within a week
    "gh_path": "",                   # path to the gh CLI; "" = look in the usual Homebrew places
    "trusted_ips": [],               # LAN addresses answered without the panel key, e.g. ["192.168.1.20"] for the iPad;
                                     # any other device still needs the key (and a moved device just asks for it once)
}


def is_loopback(host: str) -> bool:
    """True for 127.0.0.0/8, ::1 and IPv4-mapped loopback (the dual-stack socket reports ::ffff:127.0.0.1)."""
    try:
        ip = ipaddress.ip_address(host.split("%")[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_loopback


def log(message: str) -> None:
    """One line to stderr (launchd sends it to the log file). Never request paths, headers or bodies."""
    print(time.strftime("%Y-%m-%d %H:%M:%S"), message, file=sys.stderr, flush=True)


# ---- configuration ---------------------------------------------------------------------------------------------

def load_config(config_dir: Path = CONFIG_DIR) -> dict:
    """Read config.json, creating it (mode 600) with fresh secrets on first run."""
    config_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = config_dir / "config.json"
    cfg: dict = {}
    if path.exists():
        cfg = json.loads(path.read_text(encoding="utf-8"))
    changed = False
    for key, value in DEFAULT_CONFIG.items():
        if key not in cfg:
            cfg[key] = value
            changed = True
    if not cfg.get("panel_key"):
        cfg["panel_key"] = secrets.token_hex(8)        # typed once on the iPad
        changed = True
    if not cfg.get("hook_secret"):
        cfg["hook_secret"] = secrets.token_hex(24)     # pasted into ~/.claude/settings.json
        changed = True
    if changed:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(cfg, fh, indent=2)
            fh.write("\n")
    return cfg


# ---- Claude Code sessions --------------------------------------------------------------------------------------

_FIELD_RE = {name: re.compile(r'"%s"\s*:\s*"((?:[^"\\]|\\.){0,600})"' % name) for name in
             ("session_id", "cwd", "notification_type", "session_title", "error", "tool_name")}


def scan_fields(head: bytes) -> dict:
    """Pull the few string fields we use from the start of a hook body without parsing the whole JSON."""
    text = head.decode("utf-8", "replace")
    out = {}
    for name, rx in _FIELD_RE.items():
        m = rx.search(text)
        if m:
            try:
                out[name] = json.loads('"%s"' % m.group(1))
            except ValueError:
                pass
    return out


# ---- Claude accounts and the live session registry -------------------------------------------------------------

SESSION_FILE_RE = re.compile(r"^[0-9]{1,10}[.]json$")   # <pid>.json only; the <pid>.<hash>.key files are never opened
REGISTRY_EVERY_S = 3


def claude_accounts(home: Path) -> list[tuple[str, Path]]:
    """(account id, config folder) for ~/.claude and every ~/.claude-* folder; the id drops the leading dot."""
    found = []
    for folder in [home / ".claude"] + sorted(home.glob(".claude-*")):
        if folder.is_dir():
            found.append((folder.name[1:], folder))
    return found


def account_label(account: str, labels: dict) -> str:
    label = labels.get(account) if isinstance(labels, dict) else None
    if isinstance(label, str) and label.strip():
        return label.strip()[:24]
    if account == "claude":
        return "Main"
    return account.replace("claude-", "", 1).replace("-", " ").title()[:24]


def pid_alive(pid: int) -> bool:
    """A signal-0 probe: a system call, not a subprocess."""
    try:
        os.kill(pid, 0)
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def read_session_registry(accounts: list[tuple[str, Path]]) -> dict[str, dict] | None:
    """Open interactive sessions from each account's sessions/<pid>.json, which Claude Code keeps while a session runs.
    Only the name, status and times are read. None when no account has a readable registry (hooks alone then)."""
    out: dict[str, dict] = {}
    seen: set[Path] = set()
    readable = False
    for account, folder in accounts:
        reg = folder / "sessions"
        try:
            real = reg.resolve(strict=True)
            names = os.listdir(reg)
        except OSError:
            continue
        if real in seen:            # a symlinked registry belongs to the account listed first
            continue
        seen.add(real)
        readable = True
        for name in names:
            if not SESSION_FILE_RE.match(name):
                continue
            try:
                with open(reg / name, "rb") as fh:
                    raw = json.loads(fh.read(64 * 1024))
            except (OSError, ValueError):
                continue
            if not isinstance(raw, dict) or raw.get("kind") != "interactive":
                continue
            pid, sid = raw.get("pid"), raw.get("sessionId")
            if not isinstance(pid, int) or pid <= 0 or not isinstance(sid, str) or not sid or len(sid) > 100:
                continue
            if sid in out or not pid_alive(pid):
                continue
            started, updated = _num(raw.get("startedAt")), _num(raw.get("statusUpdatedAt") or raw.get("updatedAt"))
            out[sid] = {"account": account, "name": str(raw.get("name") or "")[:80],
                        "named": raw.get("nameSource") == "user", "status": str(raw.get("status") or "")[:20],
                        "started": started / 1000 if started else None, "updated": updated / 1000 if updated else None}
    return out if readable else None


def short_tool(name: str) -> str:
    """Hook tool names for a row: Bash, Edit, Read stay; mcp__claude-in-chrome__computer becomes "Claude In Chrome"."""
    name = re.sub(r"[^A-Za-z0-9_.:-]", "", name or "")[:80]
    if name.startswith("mcp__"):
        server = name[5:].split("__", 1)[0]
        for prefix in ("plugin_", "claude_ai_"):
            if server.startswith(prefix):
                server = server[len(prefix):]
        server = server.split("_", 1)[-1] if server.count("_") and server.startswith(("github_", "slack_")) else server
        name = re.sub(r"[-_]+", " ", server).strip().title()
    return name[:20]


class Sessions:
    """Session states from hook events, kept in memory. With a registry, every open session is listed even before
    its first hook since a helper restart, and a hook-only row (closed terminal) goes once it is quiet."""

    UNKNOWN_AFTER_S = 15 * 60   # working or waiting with no event for this long shows as "unknown"
    DROP_AFTER_S = 12 * 3600
    MAX_SESSIONS = 40

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._sessions: dict[str, dict] = {}

    @staticmethod
    def _state_for(event: str, fields: dict) -> tuple[str, str] | None:
        if event == "start":
            return "ready", ""
        if event in ("prompt", "tool"):
            return "working", ""
        if event == "notify":
            kind = fields.get("notification_type", "")
            if kind == "permission_prompt":
                return "waiting", "needs permission"
            if kind == "idle_prompt":
                return "waiting", "waiting for you"
            return None
        if event == "stop":
            return "done", ""
        if event == "stopfail":
            return "error", fields.get("error", "")[:40]
        return None

    def event(self, event: str, fields: dict, now: float) -> None:
        sid = fields.get("session_id", "")
        if not sid or len(sid) > 100:
            return
        with self._lock:
            if event == "end":
                self._sessions.pop(sid, None)
                return
            new = self._state_for(event, fields)
            if new is None:
                return
            entry = self._sessions.get(sid) or {"started": now, "state": "", "since": now, "title": ""}
            if fields.get("cwd"):
                entry["cwd"] = fields["cwd"][:500]
            if fields.get("session_title"):
                entry["title"] = fields["session_title"][:80]
            if event == "tool":
                entry["tool"] = short_tool(fields.get("tool_name", ""))
            elif event == "prompt":
                entry["tool"] = ""
            # a finished tool keeps "working" and only refreshes the heartbeat; after "waiting" it means the
            # permission prompt was answered, so the state below flips back to working
            if event == "tool" and entry["state"] == "working":
                entry["last"] = now
                self._sessions[sid] = entry
                return
            if entry["state"] != new[0]:
                entry["since"] = now
            entry["state"], entry["detail"], entry["last"] = new[0], new[1], now
            self._sessions[sid] = entry
            if len(self._sessions) > self.MAX_SESSIONS:
                oldest = min(self._sessions, key=lambda k: self._sessions[k]["last"])
                self._sessions.pop(oldest, None)

    def snapshot(self, now: float, registry: dict[str, dict] | None = None) -> list[dict]:
        order = {"waiting": 0, "working": 1, "error": 2, "unknown": 3, "done": 4, "ready": 5}
        rows = []
        reg_all = registry or {}
        with self._lock:
            for sid in [k for k, v in self._sessions.items() if now - v["last"] > self.DROP_AFTER_S]:
                self._sessions.pop(sid, None)
            for sid in list(self._sessions) + [k for k in reg_all if k not in self._sessions]:
                s, reg = self._sessions.get(sid), reg_all.get(sid)
                if s is None:       # open, but no hook since the helper started
                    seen = int(reg["updated"] or reg["started"] or now)
                    rows.append({"id": sid[:8], "label": reg["name"] or sid[:8], "account": reg["account"],
                                 "state": "ready" if reg["status"] == "idle" else "unknown", "detail": "",
                                 "since": int(reg["started"] or seen), "last": seen})
                    continue
                if registry is not None and reg is None and now - s["last"] > self.UNKNOWN_AFTER_S:
                    continue        # not in any registry and quiet: its terminal has closed
                state = s["state"]
                if state in ("working", "waiting") and now - s["last"] > self.UNKNOWN_AFTER_S:
                    state = "unknown"
                cwd = s.get("cwd", "")
                parts = [p for p in cwd.split("/") if p]
                fallback = s.get("title") or (parts[-1] if parts else sid[:8])
                label = reg["name"] if reg and reg["name"] and (reg["named"] or not s.get("title")) else fallback
                rows.append({
                    "id": sid[:8],
                    "tool": s.get("tool", "") if state == "working" else "",
                    "label": label,
                    "account": reg["account"] if reg else "",
                    "state": state,
                    "detail": s.get("detail", "") if state == s["state"] else "",
                    "since": int(s["since"]),
                    "last": int(s["last"]),
                })
        rows.sort(key=lambda r: (order.get(r["state"], 9), -r["last"]))
        return rows


# ---- Claude usage (written by the status line script) -----------------------------------------------------------

def read_usage(usage_dir: Path, now: float, account: str = "claude") -> dict | None:
    """One file per account and window (claude-usage-<account>-<window>.json, written by the status line script),
    each dropped once its reset time has passed. The account is the Claude config folder name without its dot
    ("claude" for ~/.claude), so a second account sharing the state folder never mixes in.

    observed_at is the newest of the windows read. None when no window file is readable.
    """
    out: dict = {"observed_at": None}
    found = False
    for window in USAGE_WINDOWS:
        try:
            raw = json.loads((usage_dir / ("claude-usage-%s-%s.json" % (account, window))).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(raw, dict):
            continue
        found = True
        pct, reset, seen = raw.get("pct"), raw.get("resets_at"), raw.get("observed_at")
        if isinstance(seen, (int, float)) and (out["observed_at"] is None or seen > out["observed_at"]):
            out["observed_at"] = int(seen)
        if isinstance(pct, (int, float)) and isinstance(reset, (int, float)) and reset > now:
            out[window] = {"pct": max(0, min(100, pct)), "resets_at": int(reset)}
    return out if found else None


# ---- Mac stats through libSystem (no subprocesses) --------------------------------------------------------------

class VMStatistics64(ctypes.Structure):
    """struct vm_statistics64 from <mach/vm_statistics.h> (38 natural_t)."""
    _fields_ = [
        ("free_count", ctypes.c_uint32), ("active_count", ctypes.c_uint32),
        ("inactive_count", ctypes.c_uint32), ("wire_count", ctypes.c_uint32),
        ("zero_fill_count", ctypes.c_uint64), ("reactivations", ctypes.c_uint64),
        ("pageins", ctypes.c_uint64), ("pageouts", ctypes.c_uint64), ("faults", ctypes.c_uint64),
        ("cow_faults", ctypes.c_uint64), ("lookups", ctypes.c_uint64), ("hits", ctypes.c_uint64),
        ("purges", ctypes.c_uint64), ("purgeable_count", ctypes.c_uint32),
        ("speculative_count", ctypes.c_uint32), ("decompressions", ctypes.c_uint64),
        ("compressions", ctypes.c_uint64), ("swapins", ctypes.c_uint64), ("swapouts", ctypes.c_uint64),
        ("compressor_page_count", ctypes.c_uint32), ("throttled_count", ctypes.c_uint32),
        ("external_page_count", ctypes.c_uint32), ("internal_page_count", ctypes.c_uint32),
        ("total_uncompressed_pages_in_compressor", ctypes.c_uint64),
    ]


class SockAddr(ctypes.Structure):
    _fields_ = [("sa_len", ctypes.c_uint8), ("sa_family", ctypes.c_uint8), ("sa_data", ctypes.c_uint8 * 14)]


class IfAddrs(ctypes.Structure):
    pass


IfAddrs._fields_ = [
    ("ifa_next", ctypes.POINTER(IfAddrs)), ("ifa_name", ctypes.c_char_p), ("ifa_flags", ctypes.c_uint),
    ("ifa_addr", ctypes.POINTER(SockAddr)), ("ifa_netmask", ctypes.POINTER(SockAddr)),
    ("ifa_dstaddr", ctypes.POINTER(SockAddr)), ("ifa_data", ctypes.c_void_p),
]

HOST_CPU_LOAD_INFO, HOST_VM_INFO64 = 3, 4
CTL_NET, PF_ROUTE, NET_RT_IFLIST2, RTM_IFINFO2 = 4, 17, 6, 0x12
IFF_UP, IFF_LOOPBACK = 0x1, 0x8


class MacStats:
    """CPU, memory, network and disk readings. Any reading that fails is reported as None."""

    def __init__(self) -> None:
        self.ok = sys.platform == "darwin"
        self._prev_cpu: tuple | None = None
        self._prev_net: tuple | None = None
        if not self.ok:
            return
        lib = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True)
        self._lib = lib
        lib.mach_host_self.restype = ctypes.c_uint
        lib.host_statistics.argtypes = [ctypes.c_uint, ctypes.c_int, ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint)]
        lib.host_statistics64.argtypes = [ctypes.c_uint, ctypes.c_int, ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint)]
        lib.sysctlbyname.argtypes = [ctypes.c_char_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_size_t),
                                     ctypes.c_void_p, ctypes.c_size_t]
        lib.sysctl.argtypes = [ctypes.POINTER(ctypes.c_int), ctypes.c_uint, ctypes.c_void_p,
                               ctypes.POINTER(ctypes.c_size_t), ctypes.c_void_p, ctypes.c_size_t]
        self._host = lib.mach_host_self()
        self.page_size = os.sysconf("SC_PAGE_SIZE")
        size = ctypes.c_uint64(0)
        length = ctypes.c_size_t(ctypes.sizeof(size))
        self.mem_total = size.value if lib.sysctlbyname(b"hw.memsize", ctypes.byref(size), ctypes.byref(length),
                                                         None, 0) == 0 else None

    def cpu_percent(self) -> float | None:
        ticks = (ctypes.c_uint32 * 4)()   # user, system, idle, nice
        count = ctypes.c_uint(4)
        if self._lib.host_statistics(self._host, HOST_CPU_LOAD_INFO, ticks, ctypes.byref(count)) != 0:
            return None
        cur = tuple(ticks)
        prev, self._prev_cpu = self._prev_cpu, cur
        if prev is None:
            return None
        delta = [(c - p) & 0xFFFFFFFF for c, p in zip(cur, prev)]
        total = sum(delta)
        return round(100.0 * (delta[0] + delta[1] + delta[3]) / total, 1) if total else None

    def memory_used(self) -> int | None:
        """Activity Monitor's "Memory Used": app memory + wired + compressed."""
        vm = VMStatistics64()
        count = ctypes.c_uint(ctypes.sizeof(vm) // 4)
        if self._lib.host_statistics64(self._host, HOST_VM_INFO64, ctypes.byref(vm), ctypes.byref(count)) != 0:
            return None
        pages = (vm.internal_page_count - vm.purgeable_count) + vm.wire_count + vm.compressor_page_count
        return pages * self.page_size

    def _sysctl_int(self, name: bytes) -> int | None:
        value = ctypes.c_int32(0)
        length = ctypes.c_size_t(ctypes.sizeof(value))
        if self._lib.sysctlbyname(name, ctypes.byref(value), ctypes.byref(length), None, 0) != 0:
            return None
        return int(value.value)

    def memory_pressure(self) -> tuple[int, int] | tuple[None, None]:
        """Activity Monitor's memory pressure: percent in use as the kernel's memorystatus sees it, and its level
        (1 normal, 2 warning, 4 critical), which is what colors the graph. Used GB alone always looks nearly full,
        because macOS fills spare RAM with cache."""
        free_pct = self._sysctl_int(b"kern.memorystatus_level")
        level = self._sysctl_int(b"kern.memorystatus_vm_pressure_level")
        if free_pct is None or not 0 <= free_pct <= 100:
            return None, None
        return 100 - free_pct, level if level in (1, 2, 4) else 1

    def interface_bytes(self) -> tuple[int, int] | None:
        """Received and sent bytes summed over the en* interfaces (64-bit counters from NET_RT_IFLIST2)."""
        mib = (ctypes.c_int * 6)(CTL_NET, PF_ROUTE, 0, 0, NET_RT_IFLIST2, 0)
        need = ctypes.c_size_t(0)
        if self._lib.sysctl(mib, 6, None, ctypes.byref(need), None, 0) != 0 or not need.value:
            return None
        buf = ctypes.create_string_buffer(need.value + 4096)
        need = ctypes.c_size_t(len(buf))
        if self._lib.sysctl(mib, 6, buf, ctypes.byref(need), None, 0) != 0:
            return None
        names = dict(socket.if_nameindex())
        data, offset, rx, tx = buf.raw[:need.value], 0, 0, 0
        while offset + 112 <= len(data):
            msglen = int.from_bytes(data[offset:offset + 2], "little")
            if msglen == 0:
                break
            if data[offset + 3] == RTM_IFINFO2:
                index = int.from_bytes(data[offset + 12:offset + 14], "little")
                if names.get(index, "").startswith("en"):
                    rx += int.from_bytes(data[offset + 96:offset + 104], "little")
                    tx += int.from_bytes(data[offset + 104:offset + 112], "little")
            offset += msglen
        return rx, tx

    def network_rate(self, now: float) -> tuple[int, int] | tuple[None, None]:
        cur = self.interface_bytes()
        if cur is None:
            return None, None
        prev, self._prev_net = self._prev_net, (now, cur[0], cur[1])
        if prev is None or now <= prev[0]:
            return None, None
        span = now - prev[0]
        return max(0, int((cur[0] - prev[1]) / span)), max(0, int((cur[1] - prev[2]) / span))

    @staticmethod
    def disk() -> tuple[int, int] | tuple[None, None]:
        path = "/System/Volumes/Data" if os.path.isdir("/System/Volumes/Data") else "/"
        try:
            st = os.statvfs(path)
        except OSError:
            return None, None
        return st.f_bavail * st.f_frsize, st.f_blocks * st.f_frsize

    def sample(self, now: float) -> dict:
        if not self.ok:
            return {}
        out: dict = {}
        for key, fn in (("cpu", self.cpu_percent), ("mem_used", self.memory_used)):
            try:
                out[key] = fn()
            except Exception as exc:  # one failed reading must not stop the others
                log(f"stats {key}: {exc!r}")
                out[key] = None
        try:
            out["net_rx_bps"], out["net_tx_bps"] = self.network_rate(now)
        except Exception as exc:
            log(f"stats net: {exc!r}")
            out["net_rx_bps"] = out["net_tx_bps"] = None
        try:
            out["mem_pressure"], out["mem_pressure_level"] = self.memory_pressure()
        except Exception as exc:
            log(f"stats pressure: {exc!r}")
            out["mem_pressure"] = out["mem_pressure_level"] = None
        out["disk_free"], out["disk_total"] = self.disk()
        out["mem_total"] = self.mem_total
        out["load"] = round(os.getloadavg()[0], 2)
        return out


def local_networks() -> list:
    """IPv4 networks of the Mac's own en* interfaces (Ethernet, Wi-Fi), read with getifaddrs."""
    if sys.platform != "darwin":
        return []
    lib = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
    head = ctypes.POINTER(IfAddrs)()
    if lib.getifaddrs(ctypes.byref(head)) != 0:
        return []
    nets = []
    try:
        node = head
        while node:
            ifa = node.contents
            name = (ifa.ifa_name or b"").decode("ascii", "replace")
            if (name.startswith("en") and ifa.ifa_flags & IFF_UP and not ifa.ifa_flags & IFF_LOOPBACK
                    and ifa.ifa_addr and ifa.ifa_netmask and ifa.ifa_addr.contents.sa_family == socket.AF_INET):
                addr = bytes(ifa.ifa_addr.contents.sa_data[2:6])
                mask = bytes(ifa.ifa_netmask.contents.sa_data[2:6])
                nets.append(ipaddress.IPv4Network((socket.inet_ntoa(addr), socket.inet_ntoa(mask)), strict=False))
            node = ifa.ifa_next
    finally:
        lib.freeifaddrs(head)
    return nets


# ---- weather ------------------------------------------------------------------------------------------------------

WEATHER_URL = ("https://api.open-meteo.com/v1/forecast?latitude=%.2f&longitude=%.2f"
               "&current=temperature_2m,apparent_temperature,weather_code,is_day,relative_humidity_2m,uv_index"
               "&daily=temperature_2m_max,temperature_2m_min,sunrise,sunset,uv_index_max,precipitation_probability_max"
               "&hourly=precipitation_probability&forecast_hours=12&timezone=auto&forecast_days=2&timeformat=unixtime")


def _num(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def parse_weather(raw: dict, fetched_at: int) -> dict:
    """Open-Meteo forecast (unix times) to the panel's shape. `days` holds today and tomorrow, each starting at local
    midnight, so the page can pick sunrise or sunset and today's or tomorrow's high and low as the clock moves."""
    cur, daily = raw.get("current") or {}, raw.get("daily") or {}

    def col(name, i):
        values = daily.get(name) or []
        return _num(values[i]) if i < len(values) else None

    days = []
    for i in range(len(daily.get("time") or [])):
        start = col("time", i)
        if start is None:
            continue
        days.append({"start": int(start), "max": col("temperature_2m_max", i), "min": col("temperature_2m_min", i),
                     "sunrise": col("sunrise", i), "sunset": col("sunset", i), "uv_max": col("uv_index_max", i),
                     "rain": col("precipitation_probability_max", i)})
    today = days[0] if days else {}
    hourly = raw.get("hourly") or {}
    times, chances = hourly.get("time") or [], hourly.get("precipitation_probability") or []
    rain_hours = [{"t": int(t), "p": _num(p)} for t, p in zip(times, chances) if _num(t) is not None][:12]
    return {
        "rain_hours": rain_hours,
        "temp": _num(cur.get("temperature_2m")),
        "feels": _num(cur.get("apparent_temperature")),
        "code": cur.get("weather_code"),
        "is_day": cur.get("is_day"),
        "humidity": _num(cur.get("relative_humidity_2m")),
        "uv": _num(cur.get("uv_index")),
        "max": today.get("max"),
        "min": today.get("min"),
        "days": days,
        "fetched_at": fetched_at,
    }


def fetch_weather(lat: float, lon: float) -> dict | None:
    req = urllib.request.Request(WEATHER_URL % (lat, lon), headers={"User-Agent": "desk-panel/" + VERSION})
    with urllib.request.urlopen(req, timeout=8) as resp:
        raw = json.loads(resp.read(256 * 1024))
    return parse_weather(raw, int(time.time()))


# ---- air quality --------------------------------------------------------------------------------------------------

NAQI_BANDS = ((50, "Good"), (100, "Satisfactory"), (200, "Moderate"), (300, "Poor"), (400, "Very poor"))


def naqi_level(aqi: int) -> tuple[int, str]:
    """India's National AQI (CPCB) bands: level 1 (Good) to 6 (Severe)."""
    for level, (top, name) in enumerate(NAQI_BANDS, start=1):
        if aqi <= top:
            return level, name
    return 6, "Severe"


def parse_air(raw: dict, now: float) -> dict | None:
    """Prefer the local Indian index (ind_cpcb, what Google's Android weather card shows here); else Universal AQI."""
    indexes = {i.get("code"): i for i in raw.get("indexes", []) if isinstance(i, dict) and isinstance(i.get("aqi"), int)}
    pick = indexes.get("ind_cpcb") or indexes.get("uaqi")
    if not pick:
        return None
    aqi = pick["aqi"]
    if pick.get("code") == "ind_cpcb":
        level, category = naqi_level(aqi)
        scale = "NAQI"
    else:  # Universal AQI runs the other way: 100 is clean air
        level = 1 if aqi >= 80 else 2 if aqi >= 60 else 3 if aqi >= 40 else 4 if aqi >= 20 else 5
        category = str(pick.get("category", "")).replace(" air quality", "").strip().capitalize()
        scale = "UAQI"
    names = {p.get("code"): p.get("displayName") for p in raw.get("pollutants", []) if isinstance(p, dict)}
    dominant = pick.get("dominantPollutant") or ""
    return {"aqi": aqi, "scale": scale, "level": level, "category": category,
            "pollutant": names.get(dominant) or dominant.upper(), "fetched_at": int(now)}


def fetch_air(lat: float, lon: float, key: str) -> dict | None:
    body = json.dumps({"location": {"latitude": round(lat, 2), "longitude": round(lon, 2)},
                       "extraComputations": ["LOCAL_AQI"], "languageCode": "en"}).encode()
    req = urllib.request.Request(AIR_URL, data=body, method="POST", headers={
        "Content-Type": "application/json", "X-Goog-Api-Key": key, "User-Agent": "desk-panel/" + VERSION})
    with urllib.request.urlopen(req, timeout=8) as resp:
        return parse_air(json.loads(resp.read(256 * 1024)), time.time())


def read_air_key(path: str) -> str:
    try:
        return Path(path).expanduser().read_text().strip()
    except OSError:
        return ""


# ---- Clockify -------------------------------------------------------------------------------------------------------

def parse_iso(text: str | None) -> float | None:
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def local_midnights(now: float) -> tuple[float, float]:
    """Epoch seconds of the first of this month and of today, both at local midnight on the Mac."""
    t = time.localtime(now)
    month = time.mktime((t.tm_year, t.tm_mon, 1, 0, 0, 0, 0, 0, -1))
    day = time.mktime((t.tm_year, t.tm_mon, t.tm_mday, 0, 0, 0, 0, 0, -1))
    return month, day


def summarize_entries(entries: list, now: float, month_start: float, day_start: float) -> dict:
    """Seconds logged this month and today (a running entry counts up to now), plus the running entry."""
    month_s = today_s = 0.0
    running = None
    by_project: dict[str, float] = {}
    by_project_today: dict[str, float] = {}
    for e in entries:
        if not isinstance(e, dict):
            continue
        interval = e.get("timeInterval") or {}
        start = parse_iso(interval.get("start"))
        if start is None:
            continue
        end = parse_iso(interval.get("end"))
        if end is None:
            project = e.get("project") if isinstance(e.get("project"), dict) else {}
            running = {"description": str(e.get("description") or "")[:200], "start": int(start),
                       "project": str(project.get("name") or "")[:120], "color": str(project.get("color") or "")[:9]}
            end = now
        in_month = max(0.0, end - max(start, month_start))
        month_s += in_month
        today_s += max(0.0, end - max(start, day_start))
        project = e.get("project") if isinstance(e.get("project"), dict) else {}
        pname = str(project.get("name") or "").strip().lower()
        if pname:
            by_project[pname] = by_project.get(pname, 0.0) + in_month
            by_project_today[pname] = by_project_today.get(pname, 0.0) + max(0.0, end - max(start, day_start))
    return {"month_s": int(month_s), "today_s": int(today_s), "running": running,
            "by_project": {k: int(v) for k, v in by_project.items()},
            "by_project_today": {k: int(v) for k, v in by_project_today.items()}}


def clockify_goals(summary: dict | None, goals: list) -> list[dict]:
    """Monthly hour goals from the local config, e.g. [{"label": "Work", "hours": 100, "projects": ["A", "B"]}]:
    the month's seconds on those projects, and whether the running entry counts toward it. An optional
    "working_days" (e.g. 22) makes the page pace the goal by weekdays instead of evenly over the calendar month."""
    if not summary or not isinstance(goals, list):
        return []
    by_project = summary.get("by_project") or {}
    by_today = summary.get("by_project_today") or {}
    running = (summary.get("running") or {}).get("project", "").strip().lower()
    out = []
    for goal in goals[:3]:
        if not isinstance(goal, dict) or not isinstance(goal.get("projects"), list):
            continue
        names = {str(n).strip().lower() for n in goal["projects"] if str(n).strip()}
        hours = _num(goal.get("hours"))
        if not names or not hours or hours <= 0:
            continue
        entry = {"label": str(goal.get("label") or "Goal")[:16], "hours": hours,
                 "month_s": sum(v for k, v in by_project.items() if k in names),
                 "today_s": sum(v for k, v in by_today.items() if k in names),
                 "running": bool(running) and running in names}
        days = _num(goal.get("working_days"))
        if days and 1 <= days <= 31:
            entry["working_days"] = int(days)   # pace by weekdays: hours / working_days per Mon-Fri day
        out.append(entry)
    return out


def clockify_get(path: str, key: str):
    req = urllib.request.Request(CLOCKIFY_API + path, headers={"X-Api-Key": key, "User-Agent": "desk-panel/" + VERSION})
    with urllib.request.urlopen(req, timeout=10) as resp:
        return json.loads(resp.read(8 * 1024 * 1024))


class Clockify:
    def __init__(self) -> None:
        self.user: tuple[str, str, str] | None = None   # (key it belongs to, user id, workspace id)

    def fetch(self, key: str, now: float) -> dict:
        if not self.user or self.user[0] != key:
            me = clockify_get("/user", key)
            self.user = (key, str(me["id"]), str(me.get("activeWorkspace") or me.get("defaultWorkspace")))
        _, uid, ws = self.user
        month_start, day_start = local_midnights(now)
        start = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(month_start))
        entries: list = []
        for page in range(1, 6):   # 5,000 entries a month is far past any real month
            query = urllib.parse.urlencode({"start": start, "page-size": 1000, "page": page, "hydrated": "true"})
            batch = clockify_get(f"/workspaces/{urllib.parse.quote(ws)}/user/{urllib.parse.quote(uid)}/time-entries?{query}", key)
            entries.extend(batch if isinstance(batch, list) else [])
            if not isinstance(batch, list) or len(batch) < 1000:
                break
        out = summarize_entries(entries, now, month_start, day_start)
        out["fetched_at"] = int(now)
        return out


def save_clockify_cache(path: Path, summary: dict) -> None:
    """The last good Clockify summary, so a helper restart shows it ("Updated 12 min ago") instead of an empty
    tile until the next fetch works (a restart plus one HTTP 429 blanked the tile on 2026-12-02). Mode 600: entry
    descriptions are private."""
    try:
        tmp = path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(summary, fh)
        os.replace(tmp, path)
    except OSError as exc:
        log(f"clockify cache: {exc!r}")


def load_clockify_cache(path: Path, now: float) -> dict | None:
    """The saved summary if it belongs to this month; from an earlier day its today figures are zeroed, since
    they belong to that day. The page shows its age and stops counting once it is old."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    fetched = _num(data.get("fetched_at")) if isinstance(data, dict) else None
    if not fetched or fetched > now:
        return None
    month_now, day_now = local_midnights(now)
    month_then, day_then = local_midnights(fetched)
    if month_then != month_now:
        return None
    if day_then != day_now:
        data["today_s"], data["by_project_today"] = 0, {}
    return data


def clockify_paused(value: str, now: float) -> bool:
    """True while a "clockify_paused_until" local time is in the future. Unreadable means not paused: a typo must
    never stop the panel for good."""
    try:
        return bool(value) and datetime.fromisoformat(value).timestamp() > now
    except ValueError:
        return False


def read_config_value(name: str, config_dir: Path | None = None) -> str:
    try:
        return str(json.loads(((config_dir or CONFIG_DIR) / "config.json").read_text(encoding="utf-8")).get(name) or "").strip()
    except (OSError, ValueError):
        return ""


def web_version() -> int:
    """Newest mtime of the served page files: the page reloads itself when this changes (an always-on home-screen
    web app never reloads on its own)."""
    newest = 0.0
    for name in {entry[0] for entry in STATIC_FILES.values()}:
        try:
            newest = max(newest, (WEB_DIR / name).stat().st_mtime)
        except OSError:
            pass
    return int(newest)


def host_is_direct(host_header: str) -> bool:
    """True when the request names the Mac by IP literal, localhost or a .local name. A DNS-rebinding page always
    sends its own domain here, so keyless (trusted_ips) access is refused for it."""
    host = str(host_header or "").strip().lower()
    if host.startswith("["):                       # [v6]:port
        host = host[1:host.find("]")] if "]" in host else ""
    elif host.count(":") == 1:                     # name:port or v4:port
        host = host.rsplit(":", 1)[0]
    if not host:
        return False
    if host == "localhost" or host.endswith(".local"):
        return True
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


PYTHON_WATCH_S = 60


def python_files_gone(stdlib_dir: str) -> bool:
    """True when the folder this Python loads its standard library from has disappeared, as when Homebrew upgrades
    Python and deletes the old version under a running process (2026-12-11: 3.15.2 -> 3.15.3 at 10:40, the panel
    failed on its next lazy import of traceback and stopped answering)."""
    return not os.path.isfile(os.path.join(stdlib_dir, "os.py"))


def appcache_manifest(version: int) -> str:
    return "CACHE MANIFEST\n# Desk Panel page version %d\n\nCACHE:\n%s\n\nNETWORK:\n*\n" % (
        version, "\n".join(APPCACHE_FILES))


# ---- application state ------------------------------------------------------------------------------------------

def parse_due_issues(items, today: date, days_ahead: int = DUE_DAYS_AHEAD) -> list[dict]:
    """Open issues whose title ends "(due YYYY-MM-DD)" and fall due within ``days_ahead`` days (overdue included),
    soonest first. Titles are shown as text only: control characters dropped, 120 characters at most."""
    out = []
    last = today + timedelta(days=days_ahead)
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "")
        m = DUE_RE.search(title)
        if not m:
            continue
        try:
            due = date.fromisoformat(m.group(1))
        except ValueError:
            continue
        if due > last:
            continue
        repo = item.get("repository") or {}
        name = str(repo.get("nameWithOwner") or repo.get("name") or "") if isinstance(repo, dict) else ""
        clean = re.sub(r"[\x00-\x1f\x7f]", " ", title[:m.start()]).strip()[:120]
        out.append({"title": clean, "repo": name.split("/")[-1], "number": item.get("number"), "due": due.isoformat()})
    out.sort(key=lambda r: (r["due"], r["repo"], r["number"] or 0))
    return out


def due_with_days(rows: list[dict], today: date) -> list[dict]:
    """Days until due, worked out at serve time so the list stays right across midnight between fetches."""
    return [dict(r, days=(date.fromisoformat(r["due"]) - today).days) for r in rows]


def find_gh(configured: str) -> str:
    for path in ([configured] if configured else []) + list(GH_CANDIDATES):
        if path and os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    return ""


def fetch_due(gh: str, today: date) -> list[dict]:
    """One `gh search issues` (the daily pending reminder's query): open issues the signed-in user wrote."""
    env = dict(os.environ, GH_PROMPT_DISABLED="1", NO_COLOR="1",
               PATH=os.pathsep.join([os.path.dirname(gh), os.environ.get("PATH", "/usr/bin:/bin")]))
    done = subprocess.run([gh, "search", "issues", "--author=@me", "--state=open", "--limit", "300",
                           "--json", "repository,number,title"],
                          capture_output=True, text=True, timeout=45, env=env, stdin=subprocess.DEVNULL, check=False)
    if done.returncode != 0:
        raise RuntimeError(f"gh exited {done.returncode}")
    return parse_due_issues(json.loads(done.stdout or "[]"), today)


class App:
    def __init__(self, cfg: dict, usage_dir: Path = USAGE_DIR, stats: MacStats | None = None,
                 home: Path | None = None, clockify_cache: Path | None = None) -> None:
        self.home = home or Path.home()
        self.cfg = cfg
        self.usage_dir = usage_dir
        self.sessions = Sessions()
        self._registry: dict[str, dict] | None = None
        self._registry_at = 0.0
        self.stats = stats if stats is not None else MacStats()
        self.latest_stats: dict = {}
        self.weather: dict | None = None
        self.weather_error = ""
        self.air: dict | None = None
        self.clockify_cache = clockify_cache if clockify_cache is not None else (
            CONFIG_DIR if home is None else self.home / ".config" / "desk-panel") / "clockify-cache.json"
        self.clockify: dict | None = load_clockify_cache(self.clockify_cache, time.time())
        self.clockify_state = "loading"  # loading (not asked yet) | off (no key) | ok | rejected | error
        self._clockify = Clockify()
        self.due: list[dict] | None = None
        self.due_state = "off"          # off (github_due false or no gh) | loading | ok | error
        self.last_seen = 0.0
        self.stop = threading.Event()
        self._nets: list = []
        self._nets_at = 0.0

    def active(self, now: float) -> bool:
        return now - self.last_seen < ACTIVE_WINDOW_S

    def client_allowed(self, host: str, now: float) -> bool:
        try:
            ip = ipaddress.ip_address(host.split("%")[0])
        except ValueError:
            return False
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        if ip.is_loopback:
            return True
        if isinstance(ip, ipaddress.IPv6Address):
            return ip.is_link_local
        if now - self._nets_at > 60:
            self._nets, self._nets_at = local_networks(), now
        return any(ip in net for net in self._nets)

    def trusted_ip(self, host: str) -> bool:
        """True for a LAN IPv4 sender listed in trusted_ips (checked only for keyless requests, after
        client_allowed). Loopback never counts: the Mac itself still uses the key."""
        try:
            ip = ipaddress.ip_address(host.split("%")[0])
        except ValueError:
            return False
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        if not isinstance(ip, ipaddress.IPv4Address) or ip.is_loopback:
            return False
        return str(ip) in {str(a).strip() for a in (self.cfg.get("trusted_ips") or []) if isinstance(a, str)}

    def registry(self, now: float) -> dict[str, dict] | None:
        if now - self._registry_at > REGISTRY_EVERY_S:
            self._registry, self._registry_at = read_session_registry(claude_accounts(self.home)), now
        return self._registry

    def session_rows(self, now: float) -> list[dict]:
        labels = self.cfg.get("account_labels") or {}
        rows = self.sessions.snapshot(now, self.registry(now))
        for row in rows:
            row["account_label"] = account_label(row["account"], labels) if row["account"] else ""
        return rows

    def usage(self, now: float) -> list[dict]:
        """One entry per account with a usage file, main account first."""
        wanted = [str(a) for a in (self.cfg.get("usage_accounts") or []) if isinstance(a, str)]
        ids = wanted or [account for account, _ in claude_accounts(self.home)] or ["claude"]
        out = []
        for account in ids:
            found = read_usage(self.usage_dir, now, account)
            if found:
                found.update(account=account, label=account_label(account, self.cfg.get("account_labels") or {}))
                out.append(found)
        return out

    def data(self, now: float) -> dict:
        return {
            "version": VERSION,
            "web_version": web_version(),
            "now": int(now),
            "usage": self.usage(now),
            "sessions": self.session_rows(now),
            "stats": self.latest_stats,
            "weather": self.weather,
            "air": self.air,
            "weather_error": self.weather_error,
            "clockify": {k: v for k, v in self.clockify.items() if not k.startswith("by_project")} if self.clockify else None,
            "clockify_goals": clockify_goals(self.clockify, self.cfg.get("clockify_goals") or []),
            "clockify_state": self.clockify_state,
            "due": due_with_days(due, date.fromtimestamp(now)) if (due := self.due) is not None else None,   # read once: due_loop may swap it
            "due_state": self.due_state,
            "weather_configured": self.cfg.get("latitude") is not None and self.cfg.get("longitude") is not None,
            "place": self.cfg.get("place", ""),
            "night": [self.cfg.get("night_start_hour", 22), self.cfg.get("night_end_hour", 7)],
            "clock_24h": bool(self.cfg.get("clock_24h")),
        }

    def stats_loop(self) -> None:
        while not self.stop.wait(2):
            now = time.time()
            if self.active(now):
                self.latest_stats = self.stats.sample(now)

    def weather_loop(self) -> None:
        next_at = 0.0
        while not self.stop.wait(5):
            now = time.time()
            lat, lon = self.cfg.get("latitude"), self.cfg.get("longitude")
            if lat is None or lon is None or not self.active(now) or now < next_at:
                continue
            try:
                self.weather, self.weather_error = fetch_weather(float(lat), float(lon)), ""
                next_at = now + WEATHER_EVERY_S
            except Exception as exc:
                self.weather_error = type(exc).__name__
                log(f"weather: {exc!r}")
                next_at = now + 120

    def clockify_loop(self) -> None:
        next_at, backoff = 0.0, CLOCKIFY_EVERY_S
        while not self.stop.wait(5):
            now = time.time()
            if not self.active(now) or now < next_at:
                continue
            next_at = now + CLOCKIFY_EVERY_S
            if clockify_paused(read_config_value("clockify_paused_until"), now):
                continue                      # paused: keep the cached summary, make no call
            key = read_config_value("clockify_api_key")
            if not key:
                self.clockify, self.clockify_state = None, "off"
                self.clockify_cache.unlink(missing_ok=True)
                continue
            try:
                self.clockify, self.clockify_state = self._clockify.fetch(key, now), "ok"
                save_clockify_cache(self.clockify_cache, self.clockify)
                backoff = CLOCKIFY_EVERY_S
            except urllib.error.HTTPError as exc:   # code only: the request object carries the key header
                self.clockify_state = "rejected" if exc.code in (401, 403) else "error"
                if exc.code in (401, 403):
                    self.clockify = None      # never keep showing a running timer from a key that no longer works
                    self.clockify_cache.unlink(missing_ok=True)
                    self._clockify.user = None
                if exc.code == 429:           # rate limited: wait what Clockify asks, else double, never hammer
                    try:
                        retry = float((exc.headers or {}).get("Retry-After") or 0)
                    except ValueError:        # an HTTP date instead of seconds: fall back to doubling
                        retry = 0.0
                    backoff = min(CLOCKIFY_BACKOFF_MAX_S, max(backoff * 2, retry))
                    next_at = now + backoff
                log(f"clockify: HTTP {exc.code}")
            except Exception as exc:
                self.clockify_state = "error"
                log(f"clockify: {type(exc).__name__}")

    def due_loop(self) -> None:
        next_at = 0.0
        while not self.stop.wait(5):
            now = time.time()
            if not self.cfg.get("github_due"):
                self.due, self.due_state = None, "off"
                continue
            if not self.active(now) or now < next_at:
                continue
            next_at = now + DUE_EVERY_S
            gh = find_gh(str(self.cfg.get("gh_path") or ""))
            if not gh:
                self.due, self.due_state = None, "off"
                continue
            if self.due is None:
                self.due_state = "loading"
            try:
                self.due, self.due_state = fetch_due(gh, date.fromtimestamp(now)), "ok"
            except Exception as exc:   # keep the last good list on screen; the page marks it as old
                self.due_state = "error"
                log(f"github due: {type(exc).__name__}: {str(exc)[:120]}")

    def python_watch_loop(self, stdlib_dir: str) -> None:
        # exit cleanly once our Python is gone; launchd (KeepAlive) starts us again on the new one within seconds
        while not self.stop.wait(PYTHON_WATCH_S):
            if python_files_gone(stdlib_dir):
                log("python: its files were removed (upgraded underneath us); exiting so launchd restarts on the new one")
                os._exit(0)   # no clean shutdown: that path may import modules that no longer exist

    def air_loop(self) -> None:
        next_at = 0.0
        while not self.stop.wait(5):
            now = time.time()
            lat, lon = self.cfg.get("latitude"), self.cfg.get("longitude")
            if lat is None or lon is None or not self.active(now) or now < next_at:
                continue
            key = read_air_key(str(self.cfg.get("aqi_key_file") or ""))
            if not key:
                next_at = now + AIR_EVERY_S
                continue
            try:
                self.air = fetch_air(float(lat), float(lon), key)
                next_at = now + AIR_EVERY_S
            except urllib.error.HTTPError as exc:   # code only: the request object carries the key header
                log(f"air quality: HTTP {exc.code}")
                next_at = now + AIR_EVERY_S
            except Exception as exc:
                log(f"air quality: {type(exc).__name__}")
                next_at = now + 300


# ---- HTTP ---------------------------------------------------------------------------------------------------------

class Handler(BaseHTTPRequestHandler):
    server_version = "DeskPanel/" + VERSION
    sys_version = ""
    timeout = 5   # seconds per socket read or write: a stalled client cannot hold a worker

    @property
    def app(self) -> App:
        return self.server.app  # type: ignore[attr-defined]

    def log_message(self, format, *args):  # noqa: A002 - silence per-request access logs
        return

    def _send(self, code: int, body: bytes = b"", ctype: str = "text/plain; charset=utf-8", extra=None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if body and self.command != "HEAD":
            self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        now = time.time()
        if not self.app.client_allowed(self.client_address[0], now):
            return self._send(403, b"forbidden")
        path = self.path.split("?", 1)[0]
        if path == APPCACHE_PATH:   # always answered: a 404 here would make the iPad delete its offline copy
            return self._send(200, appcache_manifest(web_version()).encode(), "text/cache-manifest; charset=utf-8",
                              {"Cache-Control": "no-cache"})
        if path in STATIC_FILES:
            name, ctype = STATIC_FILES[path]
            try:
                body = (WEB_DIR / name).read_bytes()
            except OSError:
                return self._send(500, b"missing file")
            return self._send(200, body, ctype, {"Content-Security-Policy": CSP, "Cache-Control": "no-cache"})
        if path == "/api/data":
            key = self.headers.get("X-Panel-Key", "")
            if (not hmac.compare_digest(key.encode(), str(self.app.cfg["panel_key"]).encode())
                    and not (self.app.trusted_ip(self.client_address[0])
                             and host_is_direct(self.headers.get("Host", "")))):   # no keyless DNS rebinding
                return self._send(401, b'{"error":"key"}', "application/json")
            self.app.last_seen = now
            body = json.dumps(self.app.data(now), separators=(",", ":")).encode()
            return self._send(200, body, "application/json", {"Cache-Control": "no-store"})
        if path == "/healthz" and is_loopback(self.client_address[0]):
            return self._send(200, b"ok")
        return self._send(404, b"not found")

    def do_HEAD(self) -> None:  # noqa: N802
        self.do_GET()

    def do_POST(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        event = path[len("/hook/"):] if path.startswith("/hook/") else ""
        if not is_loopback(self.client_address[0]):
            return self._send(403, b"forbidden")
        if event not in HOOK_EVENTS:
            return self._send(404, b"not found")
        secret = self.headers.get("X-Desk-Hook", "")
        if not hmac.compare_digest(secret.encode(), str(self.app.cfg["hook_secret"]).encode()):
            return self._send(401, b"")
        # browsers can only send JSON with a CORS preflight, which this server never answers
        if not self.headers.get("Content-Type", "").lower().startswith("application/json") or self.headers.get("Origin"):
            return self._send(415, b"")
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return self._send(400, b"")
        if length < 0 or length > HOOK_MAX_BODY:
            return self._send(413, b"")
        head = self.rfile.read(min(length, HOOK_SCAN_BYTES))
        remaining = length - len(head)
        while remaining > 0:
            chunk = self.rfile.read(min(remaining, 1 << 20))
            if not chunk:
                break
            remaining -= len(chunk)
        self.app.sessions.event(event, scan_fields(head), time.time())
        return self._send(200, b"")


class Server(ThreadingHTTPServer):
    """Dual-stack listener with a cap on concurrent workers."""

    address_family = socket.AF_INET6
    daemon_threads = True
    request_queue_size = 64
    allow_reuse_address = True

    def __init__(self, address, handler, app: App, max_workers: int = 32) -> None:
        self.app = app
        self._slots = threading.BoundedSemaphore(max_workers)
        super().__init__(address, handler)

    def server_bind(self) -> None:
        self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
        super().server_bind()

    def handle_error(self, request, client_address) -> None:
        # the iPad drops connections when it sleeps or the app closes: not an error (49 tracebacks on 2026-12-06)
        if isinstance(sys.exc_info()[1], (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, TimeoutError)):
            return
        super().handle_error(request, client_address)

    def process_request(self, request, client_address) -> None:
        if not self._slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self._slots.release()
            raise

    def process_request_thread(self, request, client_address) -> None:
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._slots.release()


def main(argv: list[str]) -> int:
    cfg = load_config()
    if "--show-secrets" in argv:
        print("panel key:", cfg["panel_key"])
        print("hook secret:", cfg["hook_secret"])
        return 0
    app = App(cfg)
    server = Server(("::", int(cfg["port"])), Handler, app)
    for target in (app.stats_loop, app.weather_loop, app.air_loop, app.clockify_loop, app.due_loop):
        threading.Thread(target=target, daemon=True).start()
    threading.Thread(target=app.python_watch_loop, args=(os.path.dirname(os.__file__),), daemon=True).start()
    nets = ", ".join(str(n) for n in local_networks()) or "none found"
    log(f"Desk Panel {VERSION} on port {cfg['port']}; LAN subnets: {nets}")
    try:
        server.serve_forever(poll_interval=1)
    except KeyboardInterrupt:
        pass
    finally:
        app.stop.set()
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
