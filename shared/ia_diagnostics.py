"""
Indie Atelier Shared Diagnostics & Maximal Logging Module (Python Desktop)
Used by SingNote PC, Tiradia PC, and EasyStrings PC.
"""

from __future__ import annotations

import faulthandler
import hashlib
import json
import logging
import os
import platform
import re
import subprocess
import sys
import threading
import time
import traceback
import uuid
import zipfile
from collections import deque
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

SESSION_ID = uuid.uuid4().hex[:8]
MAX_LOGS_DEFAULT = True  # Indefinite test phase: maximal logging ON by default

_LOCK = threading.RLock()
_INITIALIZED = False
_APP_NAME = "IndieAtelierApp"
_APP_VERSION = "1.0.0"
_APP_BUILD = "1"
_APP_EDITION = "standard"
_LOG_DIR: Path | None = None
_RING: deque[str] = deque(maxlen=2000)
_MAX_LOGS_ENABLED = MAX_LOGS_DEFAULT
_FAULT_FP = None
_CONSOLE_FP = None
_PLATFORM_HEADER: dict[str, Any] = {}
_SENSITIVE_VALUES: list[str] = []

try:
    _HOME_STR = str(Path.home())
    _USER_STR = Path.home().name
    _HOST_STR = platform.node() or ""
except Exception:
    _HOME_STR, _USER_STR, _HOST_STR = "", "", ""

_SECRET_PATTERNS = [
    (re.compile(r"AIza[0-9A-Za-z_\-]{35}"), "<GEMINI_KEY>"),
    (re.compile(r"([?&](?:key|api_key|token|secret|password|auth)=)[^&\s\"']+", re.IGNORECASE), r"\1<REDACTED>"),
    (re.compile(r"(Bearer\s+)[A-Za-z0-9._\-+/=]+", re.IGNORECASE), r"\1<REDACTED>"),
    (re.compile(r"(DeepL-Auth-Key\s+)[A-Za-z0-9._\-:]+", re.IGNORECASE), r"\1<REDACTED>"),
    (re.compile(r"\br8_[A-Za-z0-9_]{10,}"), "<REPLICATE_TOKEN>"),
    (re.compile(r"\bsn_owner_[A-Za-z0-9_]{8,}"), "<SN_OWNER_KEY>"),
    (re.compile(r'("(?:cloud_key|api_key|geminiApiKey|cloudTtsApiKey|token|secret|password)"\s*:\s*")[^"]*"', re.IGNORECASE), r'\1<REDACTED>"'),
]


def redact_text(text: str) -> str:
    if not text:
        return ""
    s = str(text)
    for pat, repl in _SECRET_PATTERNS:
        s = pat.sub(repl, s)
    if _HOME_STR and len(_HOME_STR) > 3:
        s = s.replace(_HOME_STR, "~")
        s = s.replace(_HOME_STR.replace("\\", "/"), "~")
    if _USER_STR and len(_USER_STR) > 1:
        s = re.sub(rf"([\\/])Users([\\/]){re.escape(_USER_STR)}(?=[\\/]|$)", r"\1Users\2<user>", s, flags=re.IGNORECASE)
        s = re.sub(rf"/home/{re.escape(_USER_STR)}(?=/|$)", "/home/<user>", s)
    if _HOST_STR and len(_HOST_STR) > 2:
        s = s.replace(_HOST_STR, "<host>")
    for sv in _SENSITIVE_VALUES:
        if sv and len(sv) >= 6:
            s = s.replace(sv, "<REDACTED>")
    return s


def sanitize_settings(obj: Any) -> Any:
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            kl = str(k).lower()
            if any(tok in kl for tok in ("key", "token", "secret", "password", "auth")):
                out[k] = "<REDACTED>" if v else ""
            else:
                out[k] = sanitize_settings(v)
        return out
    if isinstance(obj, list):
        return [sanitize_settings(x) for x in obj]
    if isinstance(obj, str):
        return redact_text(obj)
    return obj


def short_hash(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8", errors="ignore")).hexdigest()[:8]


class _RedactingFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        dt = datetime.fromtimestamp(record.created).astimezone()
        ts = dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{int(record.msecs):03d}" + dt.strftime("%z")
        if len(ts) >= 28 and ts[-5] in ("+", "-"):
            ts = ts[:-2] + ":" + ts[-2:]
        lvl = record.levelname[0] if record.levelname else "I"
        tag = (getattr(record, "ia_tag", None) or record.name.split(".")[-1] or "APP")[:10].upper().ljust(8)
        msg = record.getMessage()
        if record.exc_info:
            msg = msg + "\n" + self.formatException(record.exc_info)
        line = f"{ts} {lvl} [{SESSION_ID}] {tag} {redact_text(msg)}"
        return line


class _RingHandler(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        try:
            line = self.format(record)
            with _LOCK:
                _RING.append(line)
        except Exception:
            pass


class _TeeStream:
    def __init__(self, orig, log_fp, logger_fn=None):
        self._orig = orig
        self._fp = log_fp
        self._logger_fn = logger_fn

    def write(self, data: str) -> int:
        if not data:
            return 0
        if self._orig is not None:
            try:
                self._orig.write(data)
            except Exception:
                pass
        if self._fp is not None:
            try:
                self._fp.write(redact_text(data))
                self._fp.flush()
            except Exception:
                pass
        return len(data)

    def flush(self) -> None:
        for t in (self._orig, self._fp):
            if t is not None:
                try:
                    t.flush()
                except Exception:
                    pass

    def isatty(self) -> bool:
        return False


def _run_cmd_quiet(cmd: list[str], timeout: float = 2.5) -> str:
    try:
        kwargs: dict[str, Any] = {
            "text": True,
            "timeout": timeout,
            "stderr": subprocess.DEVNULL,
        }
        if sys.platform == "win32":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        return subprocess.check_output(cmd, **kwargs).strip()
    except Exception:
        return ""


def collect_platform_header(data_dir: Path | None = None) -> dict[str, Any]:
    hdr: dict[str, Any] = {
        "app": _APP_NAME,
        "version": _APP_VERSION,
        "build": _APP_BUILD,
        "edition": _APP_EDITION,
        "session_id": SESSION_ID,
        "platform": sys.platform,
        "os": platform.platform(),
        "arch": platform.machine(),
        "python": platform.python_version(),
        "frozen": bool(getattr(sys, "frozen", False)),
        "exe": redact_text(sys.executable),
        "cores": os.cpu_count() or 0,
        "max_logs": _MAX_LOGS_ENABLED,
    }
    try:
        import locale as _loc
        hdr["locale"] = _loc.getlocale()[0] or os.environ.get("LANG", "")
    except Exception:
        pass
    if data_dir is not None:
        try:
            st = os.statvfs(str(data_dir)) if hasattr(os, "statvfs") else None
            if st is not None:
                hdr["data_free_gb"] = round((st.f_bavail * st.f_frsize) / (1024 ** 3), 2)
            elif sys.platform == "win32":
                import shutil as _sh
                hdr["data_free_gb"] = round(_sh.disk_usage(str(data_dir)).free / (1024 ** 3), 2)
        except Exception:
            pass

    if sys.platform == "win32":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion") as k:
                hdr["win_build"] = winreg.QueryValueEx(k, "CurrentBuild")[0]
                try:
                    hdr["win_display_version"] = winreg.QueryValueEx(k, "DisplayVersion")[0]
                except Exception:
                    pass
        except Exception:
            pass
        try:
            import winreg
            for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
                for sub in (
                    r"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}",
                    r"SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}",
                ):
                    try:
                        with winreg.OpenKey(hive, sub) as k:
                            hdr["webview2"] = winreg.QueryValueEx(k, "pv")[0]
                            break
                    except Exception:
                        pass
                if "webview2" in hdr:
                    break
        except Exception:
            pass
        try:
            import ctypes
            dpi = ctypes.windll.user32.GetDpiForSystem()
            hdr["dpi"] = int(dpi)
            hdr["scale"] = round(dpi / 96.0, 2)
        except Exception:
            pass
        ps = _run_cmd_quiet([
            "powershell", "-NoProfile", "-Command",
            "Get-CimInstance Win32_VideoController | Select-Object -First 2 Name,DriverVersion | ConvertTo-Json -Compress",
        ], timeout=3.5)
        if ps:
            hdr["gpu_info"] = ps[:240]
        home_s = str(Path.home())
        hdr["non_ascii_home"] = any(ord(c) > 127 for c in home_s)
        hdr["onedrive_in_path"] = "onedrive" in (str(data_dir or "") + home_s).lower()

    elif sys.platform == "darwin":
        hdr["sw_vers"] = _run_cmd_quiet(["sw_vers"]).replace("\n", " ")
        raw_ros = _run_cmd_quiet(["sysctl", "-n", "sysctl.proc_translated"])
        hdr["rosetta"] = "1" if raw_ros == "1" else "0"
        exe_s = str(sys.executable)
        hdr["app_translocation"] = "/AppTranslocation/" in exe_s
        app_bundle = exe_s.split(".app/")[0] + ".app" if ".app/" in exe_s else ""
        if app_bundle:
            q = _run_cmd_quiet(["xattr", "-p", "com.apple.quarantine", app_bundle])
            hdr["quarantine"] = bool(q)
            sp = _run_cmd_quiet(["spctl", "--assess", "--type", "execute", app_bundle])
            hdr["gatekeeper_note"] = sp[:100] if sp else "ok_or_unsigned"

    else:
        try:
            os_rel = Path("/etc/os-release")
            if os_rel.exists():
                for line in os_rel.read_text(encoding="utf-8", errors="ignore").splitlines():
                    if line.startswith("PRETTY_NAME="):
                        hdr["distro"] = line.split("=", 1)[1].strip().strip('"')
                        break
        except Exception:
            pass
        hdr["session_type"] = os.environ.get("XDG_SESSION_TYPE", "")
        hdr["desktop"] = os.environ.get("XDG_CURRENT_DESKTOP", "")
        hdr["glibc"] = " ".join(platform.libc_ver())
        hdr["webkit_dmabuf_disabled"] = os.environ.get("WEBKIT_DISABLE_DMABUF_RENDERER", "")
        pactl = _run_cmd_quiet(["pactl", "info"], timeout=1.5)
        if pactl:
            for ln in pactl.splitlines():
                if ln.startswith("Server Name:"):
                    hdr["audio_server"] = ln.split(":", 1)[1].strip()
                    break

    return hdr


def init_logging(
    app_name: str,
    version: str,
    build: str,
    log_dir: Path,
    data_dir: Path | None = None,
    edition: str = "standard",
    max_logs: bool | None = None,
) -> logging.Logger:
    global _INITIALIZED, _APP_NAME, _APP_VERSION, _APP_BUILD, _APP_EDITION
    global _LOG_DIR, _MAX_LOGS_ENABLED, _FAULT_FP, _CONSOLE_FP, _PLATFORM_HEADER

    with _LOCK:
        _APP_NAME = app_name
        _APP_VERSION = str(version)
        _APP_BUILD = str(build)
        _APP_EDITION = edition
        _LOG_DIR = Path(log_dir)
        _LOG_DIR.mkdir(parents=True, exist_ok=True)
        (_LOG_DIR / "crashes").mkdir(parents=True, exist_ok=True)

        env_v = os.environ.get(f"{app_name.upper()}_VERBOSE") or os.environ.get("IA_VERBOSE")
        if max_logs is not None:
            _MAX_LOGS_ENABLED = bool(max_logs)
        elif env_v is not None:
            _MAX_LOGS_ENABLED = env_v.strip().lower() not in ("0", "false", "no", "off")
        else:
            _MAX_LOGS_ENABLED = MAX_LOGS_DEFAULT

        root = logging.getLogger()
        root.setLevel(logging.DEBUG if _MAX_LOGS_ENABLED else logging.INFO)
        fmt = _RedactingFormatter()

        if not _INITIALIZED:
            # 1. Main app.log (INFO+): 2 MB x 5
            app_h = RotatingFileHandler(
                _LOG_DIR / "app.log",
                maxBytes=2 * 1024 * 1024,
                backupCount=5,
                encoding="utf-8",
            )
            app_h.setLevel(logging.INFO)
            app_h.setFormatter(fmt)
            root.addHandler(app_h)

            # 2. Verbose log (DEBUG+): 5 MB x 3
            if _MAX_LOGS_ENABLED:
                v_h = RotatingFileHandler(
                    _LOG_DIR / "verbose.log",
                    maxBytes=5 * 1024 * 1024,
                    backupCount=3,
                    encoding="utf-8",
                )
                v_h.setLevel(logging.DEBUG)
                v_h.setFormatter(fmt)
                root.addHandler(v_h)

            # 3. Ring buffer
            ring_h = _RingHandler()
            ring_h.setLevel(logging.DEBUG if _MAX_LOGS_ENABLED else logging.INFO)
            ring_h.setFormatter(fmt)
            root.addHandler(ring_h)

            # 4. Console stdout if available
            if sys.stdout is not None:
                ch = logging.StreamHandler(sys.stdout)
                ch.setLevel(logging.INFO)
                ch.setFormatter(fmt)
                root.addHandler(ch)

            # 5. Dedicated faulthandler file (never shares app.log handle -> fixes Windows rotation)
            try:
                _FAULT_FP = open(_LOG_DIR / f"faulthandler_{SESSION_ID}.log", "w", encoding="utf-8")
                faulthandler.enable(file=_FAULT_FP, all_threads=True)
            except Exception:
                pass

            # 6. Capture stdout/stderr when frozen or on all platforms
            try:
                _CONSOLE_FP = open(_LOG_DIR / "console.log", "a", encoding="utf-8", errors="replace")
                sys.stdout = _TeeStream(sys.stdout, _CONSOLE_FP)  # type: ignore[assignment]
                sys.stderr = _TeeStream(sys.stderr, _CONSOLE_FP)  # type: ignore[assignment]
            except Exception:
                pass

            logging.captureWarnings(True)
            _install_crash_hooks()
            _INITIALIZED = True

        _PLATFORM_HEADER = collect_platform_header(data_dir=data_dir)
    log = logging.getLogger(app_name.lower())
    log.info("=== %s v%s (build %s) session=%s max_logs=%s ===", _APP_NAME, _APP_VERSION, _APP_BUILD, SESSION_ID, _MAX_LOGS_ENABLED)
    log.info("Startup header: %s", json.dumps(_PLATFORM_HEADER, ensure_ascii=False))
    return log


def _install_crash_hooks() -> None:
    orig_sys = sys.excepthook
    orig_thr = threading.excepthook

    def _write_crash(kind: str, exc_type, exc_value, exc_tb) -> None:
        if _LOG_DIR is None:
            return
        try:
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            cpath = _LOG_DIR / "crashes" / f"crash_{ts}_{SESSION_ID}.log"
            tb_txt = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
            payload = (
                f"=== {_APP_NAME} v{_APP_VERSION} (build {_APP_BUILD}) {kind} ===\n"
                f"Session: {SESSION_ID}\n"
                f"Header: {json.dumps(_PLATFORM_HEADER, ensure_ascii=False)}\n\n"
                f"{redact_text(tb_txt)}\n\n"
                f"=== Last 150 log lines ===\n"
                + "\n".join(get_recent_lines(150))
            )
            cpath.write_text(payload, encoding="utf-8")
            logging.getLogger(_APP_NAME.lower()).critical("%s saved to %s", kind, cpath.name)
        except Exception:
            pass

    def _sys_hook(et, ev, tb):
        _write_crash("UncaughtException", et, ev, tb)
        if orig_sys:
            orig_sys(et, ev, tb)

    def _thr_hook(args):
        _write_crash(f"ThreadException({args.thread.name if args.thread else '?'})", args.exc_type, args.exc_value, args.exc_traceback)
        if orig_thr:
            orig_thr(args)

    sys.excepthook = _sys_hook
    threading.excepthook = _thr_hook


def domain_event(event_name: str, level: int = logging.INFO, **fields: Any) -> None:
    parts = []
    for k, v in fields.items():
        if v is None:
            continue
        if isinstance(v, float):
            parts.append(f"{k}={v:.3f}")
        else:
            parts.append(f"{k}={v}")
    msg = f"[{event_name}] " + " ".join(parts)
    logging.getLogger(_APP_NAME.lower()).log(level, msg, extra={"ia_tag": event_name.split(".")[0]})


def get_recent_lines(limit: int = 500) -> list[str]:
    with _LOCK:
        items = list(_RING)
    return items[-limit:] if limit > 0 else items


def start_memory_monitor(interval_sec: float = 60.0) -> None:
    if not _MAX_LOGS_ENABLED:
        return

    def _loop():
        log = logging.getLogger(_APP_NAME.lower())
        while True:
            time.sleep(interval_sec)
            try:
                rss_mb = 0.0
                if sys.platform == "win32":
                    import ctypes
                    import ctypes.wintypes
                    class PMC(ctypes.Structure):
                        _fields_ = [
                            ("cb", ctypes.wintypes.DWORD),
                            ("PageFaultCount", ctypes.wintypes.DWORD),
                            ("PeakWorkingSetSize", ctypes.c_size_t),
                            ("WorkingSetSize", ctypes.c_size_t),
                            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                            ("QuotaPagedPoolUsage", ctypes.c_size_t),
                            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                            ("PagefileUsage", ctypes.c_size_t),
                            ("PeakPagefileUsage", ctypes.c_size_t),
                        ]
                    pmc = PMC()
                    pmc.cb = ctypes.sizeof(PMC)
                    h = ctypes.windll.kernel32.GetCurrentProcess()
                    if ctypes.windll.psapi.GetProcessMemoryInfo(h, ctypes.byref(pmc), pmc.cb):
                        rss_mb = pmc.WorkingSetSize / (1024 * 1024)
                else:
                    import resource
                    ru = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
                    rss_mb = ru / (1024 * 1024) if sys.platform == "darwin" else ru / 1024.0
                log.debug("Memory snapshot: rss=%.1f MB", rss_mb)
            except Exception:
                pass

    threading.Thread(target=_loop, daemon=True, name="ia-mem-mon").start()


def export_diagnostics_zip(
    out_dir: Path | None = None,
    extra_info: dict[str, Any] | None = None,
    settings_dict: dict[str, Any] | None = None,
) -> Path:
    target_dir = Path(out_dir) if out_dir else ((_LOG_DIR / "diagnostics") if _LOG_DIR else Path.cwd())
    target_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    zip_path = target_dir / f"{_APP_NAME}_diag_{ts}_{SESSION_ID}.zip"

    report = {
        "header": _PLATFORM_HEADER,
        "extra": sanitize_settings(extra_info or {}),
        "recent_lines_count": len(_RING),
    }

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("report.txt", json.dumps(report, indent=2, ensure_ascii=False) + "\n")
        if settings_dict is not None:
            zf.writestr("settings.json", json.dumps(sanitize_settings(settings_dict), indent=2, ensure_ascii=False))
        zf.writestr("ring_recent.log", "\n".join(get_recent_lines(2000)) + "\n")

        if _LOG_DIR and _LOG_DIR.exists():
            # Chronological rotated logs (oldest .5 -> .1 -> current)
            for base in ("app.log", "verbose.log"):
                files = []
                for idx in range(5, 0, -1):
                    p = _LOG_DIR / f"{base}.{idx}"
                    if p.is_file():
                        files.append(p)
                cur = _LOG_DIR / base
                if cur.is_file():
                    files.append(cur)
                if files:
                    chunks = []
                    for fp in files:
                        try:
                            chunks.append(f"=== {fp.name} ===\n" + redact_text(fp.read_text(encoding="utf-8", errors="replace")))
                        except Exception:
                            pass
                    zf.writestr(base, "\n".join(chunks))

            for p in sorted(_LOG_DIR.glob("faulthandler_*.log"))[-3:]:
                try:
                    zf.writestr(f"crashes/{p.name}", redact_text(p.read_text(encoding="utf-8", errors="replace")))
                except Exception:
                    pass
            con = _LOG_DIR / "console.log"
            if con.is_file():
                try:
                    txt = con.read_text(encoding="utf-8", errors="replace")
                    zf.writestr("console.log", redact_text(txt[-512_000:]))
                except Exception:
                    pass
            cdir = _LOG_DIR / "crashes"
            if cdir.is_dir():
                for cp in sorted(cdir.glob("*.log"))[-5:]:
                    try:
                        zf.writestr(f"crashes/{cp.name}", redact_text(cp.read_text(encoding="utf-8", errors="replace")))
                    except Exception:
                        pass

    return zip_path
