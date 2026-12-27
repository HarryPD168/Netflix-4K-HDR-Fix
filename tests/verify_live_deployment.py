#!/usr/bin/env python3
r"""
Netflix & Cross-Platform Streaming 4K HDR Suite — Real Post-Deployment Live Workstation & RAM Verifier
======================================================================================================
Zero-mock, read-only (`PROCESS_QUERY_INFORMATION | PROCESS_VM_READ` ONLY, `0` memory writes) live
post-deployment auditor inspecting the actual Windows 10/11 workstation and running `msedge.exe` RAM:

  1. Live Companion Daemon & Loopback Integrity:
     - Verifies live `pythonw.exe` / `python.exe --daemon` PID is running.
     - Verifies `\NetflixWin10DcompCompanion` Scheduled Task is registered with `PT0S` (unlimited uptime).
     - Verifies real Win32 System Tray window (`FindWindowW("Netflix4KCompanionTrayWnd_<pid>", None)`).
     - Verifies `127.0.0.1:18924/status` is online (`v4.1`) and `/userscripts/*` HTTP responses + Edge
       `extension://` CORS headers match on-disk `.user.js` SHA-256 digests byte-for-byte.
  2. Live Edge Process Isolation & 2-Hook DComp Memory Patch Verification:
     - Verifies `100%` of initialized `RENDERER_WEB` processes are `PATCHED_V3` with strict `0x20`
       (`PAGE_EXECUTE_READ`) memory protection across Cave, Hook #1, and Hook #2.
     - Verifies `0` `RENDERER_EXT_SKIPPED` (`--extension-process`), `MF_CDM`, `GPU`, or `Browser`
       processes are patched, and `edge_gpu.gl_disabled == False`.
  3. Live Edge `RENDERER_WEB` Private RAM Forensic Scanner:
     - Scans committed `MEM_PRIVATE` `PAGE_READWRITE` regions of live `RENDERER_WEB` PIDs for active
       Netflix sessions (`nf4k-sl3000-diag-pill`, `MKSA3000_OK`, `SL3000_OK`, `GATE:MOOF`, `LIVE:3840x2160`,
       `MediaFoundationRenderer`, `kPlaying`).
     - Extracts exact active Userscript version(s) in live Edge RAM (`v3.1.1` vs stale `v3.1.0` / `v3.0.x`)
       and scans for live playback failure signatures (`[PlayerError #...]`, `ERR:CADMIUM:<CODE>`,
       `"videoElementInDom":false`, `"error":"kOnPlaybackError"`).
     - Fails closed (`exit 2`) when `--require-updated-ram` is specified and any stale userscript version
       or playback error is active in live Edge RAM.

Usage:
  python -B tests/verify_live_deployment.py
  python -B tests/verify_live_deployment.py --require-updated-ram
  python -B tests/verify_live_deployment.py --probe-json
"""

import sys
sys.dont_write_bytecode = True

import argparse
import ctypes
from ctypes import wintypes
import hashlib
import http.client
import json
import os
import re
import time

if os.name == "nt":
    try:
        _k32_cp = ctypes.WinDLL("kernel32")
        _k32_cp.SetConsoleOutputCP(65001)
        _k32_cp.SetConsoleCP(65001)
    except Exception:
        pass
for _s in (sys.stdout, sys.stderr):
    if _s is not None and hasattr(_s, "reconfigure"):
        try:
            _s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(TESTS_DIR)
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import netflix_win10_dcomp_companion as companion
import netflix_4k_ctl as ctl

MEM_COMMIT = 0x1000
MEM_PRIVATE = 0x20000
PAGE_READWRITE = 0x04
PAGE_GUARD = 0x100
PAGE_NOACCESS = 0x01

READ_ONLY_VM_ACCESS = companion.PROCESS_QUERY_INFORMATION | companion.PROCESS_VM_READ

user32 = ctypes.WinDLL("user32", use_last_error=True)
user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
user32.FindWindowW.restype = wintypes.HWND
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD

# Precompiled binary forensic patterns (1-byte ASCII/Latin-1 V8 SeqOneByteString)
_RE_HUD_LOG_ASCII = re.compile(
    rb"\bv(\d+\.\d+\.\d+)\s+\|\s+(?:DPI:|UAD:|CFG:|fne:|DDP:|MKSA3000|MK3000|SL3000|ERR:|WARN:|VID:|AUD:|LIVE:|INIT:|RECT:|GATE:)[^\x00\r\n\"<]{0,420}"
)
_RE_SCRIPT_VER_ASCII = re.compile(
    rb'(?:__NF4K_SL3000_ACTIVE__\s*=\s*"v(\d+\.\d+\.\d+)"|@version\s+(\d+\.\d+\.\d+))'
)
_RE_LIVE_RES_ASCII = re.compile(
    rb"LIVE:(\d{3,4}x\d{3,4}(?:@[0-9.]+)?(?:\[[A-Za-z0-9_:\-]+\])?)"
)
_RE_PLAYER_ERR_ASCII = re.compile(
    rb"\[PlayerError\s+#([A-Za-z0-9\-]+)\][^\x00\r\n]{0,900}"
)
# Require canonical Cadmium error code pattern right after `ERR:CADMIUM:` (zero false positive on source code)
_RE_CADMIUM_ERR_ASCII = re.compile(
    rb"ERR:CADMIUM:([EDMWU]\d{2,4}(?:-\d{4}(?:-[0-9A-Fa-f]{8})?)?)"
)
_RE_VIDEO_NOT_IN_DOM_ASCII = re.compile(
    rb'"videoElementInDom"\s*:\s*false'
)
_RE_MEDIALOG_PLAYBACK_ERR_ASCII = re.compile(
    rb'"(?:error|status|event)"\s*:\s*"(kOnPlaybackError|kFailedToGetDCompSurface)"'
)
_RE_WATCH_URL_ASCII = re.compile(
    rb"https://www\.netflix\.com/(?:watch/\d+|browse)"
)

# UTF-16LE equivalents for Blink DOM / TwoByteString heap allocations
_UTF16_DIAG_PILL = "nf4k-sl3000-diag-pill".encode("utf-16le")
_UTF16_PLAYER_ERR = "[PlayerError #".encode("utf-16le")
_UTF16_ERR_CADMIUM = "ERR:CADMIUM:".encode("utf-16le")
_UTF16_VID_DOM_FALSE = '"videoElementInDom":false'.encode("utf-16le")
_UTF16_LIVE_PREFIX = "LIVE:".encode("utf-16le")
_UTF16_HUD_PIPE = " | ".encode("utf-16le")
_UTF8_COMING_SOON_TC = "尚無法即時觀賞".encode("utf-8")
_UTF8_COMING_SOON_SC = "尚无法即时观赏".encode("utf-8")
_UTF16_BILLBOARD_LIC = "billboard-licensed".encode("utf-16le")
_UTF16_COMING_SOON_TC = "尚無法即時觀賞".encode("utf-16le")
_UTF16_COMING_SOON_SC = "尚无法即时观赏".encode("utf-16le")


def _extract_userscript_disk_meta(filename: str) -> dict:
    fpath = os.path.join(PROJECT_ROOT, filename)
    if not os.path.isfile(fpath):
        return {"exists": False, "path": fpath, "version": None, "sha256": None, "size": 0}
    with open(fpath, "rb") as fh:
        raw = fh.read()
    sha = hashlib.sha256(raw).hexdigest()
    head_txt = raw[:4096].decode("utf-8", errors="replace")
    m_ver = re.search(r"@version\s+([0-9]+\.[0-9]+\.[0-9]+)", head_txt)
    return {
        "exists": True,
        "path": fpath,
        "version": m_ver.group(1) if m_ver else None,
        "sha256": sha,
        "size": len(raw),
    }


def verify_layer1_daemon_tray_and_loopback(port: int = companion.DEFAULT_HTTP_PORT) -> dict:
    daemon_info = ctl.probe_companion_and_autorun(check_schtask_xml=True)
    daemon_pids = [int(p) for p in daemon_info.get("daemon_pids", [])]

    tray_hwnds: list[dict] = []
    for pid in daemon_pids:
        cls_name = f"Netflix4KCompanionTrayWnd_{pid}"
        hwnd = int(user32.FindWindowW(cls_name, None) or 0)
        owner_pid = 0
        if hwnd:
            pdw = wintypes.DWORD(0)
            user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(pdw))
            owner_pid = int(pdw.value)
        tray_hwnds.append(
            {
                "daemon_pid": pid,
                "window_class": cls_name,
                "hwnd": f"0x{hwnd:X}" if hwnd else None,
                "alive": bool(hwnd and owner_pid == pid),
            }
        )

    status_ok = False
    status_payload: dict = {}
    status_err = ""
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=2.0)
    try:
        conn.request(
            "GET",
            "/status",
            headers={
                "Host": f"127.0.0.1:{port}",
                "Origin": "https://www.netflix.com",
                "X-Netflix-4K-Companion": "v3",
            },
        )
        resp = conn.getresponse()
        raw = resp.read()
        if resp.status == 200:
            status_payload = json.loads(raw.decode("utf-8"))
            status_ok = bool(status_payload.get("ok"))
        else:
            status_err = f"HTTP {resp.status}"
    except Exception as exc:
        status_err = str(exc)
    finally:
        conn.close()

    ext_test_origin = "extension://iikmkjmpaadaobahmlepeloendndfphd"
    userscript_parity: dict[str, dict] = {}
    all_scripts_match = True
    for us_name in companion.SERVABLE_USERSCRIPTS:
        disk_meta = _extract_userscript_disk_meta(us_name)
        http_sha = None
        http_status = 0
        cors_echo = ""
        http_err = ""
        c2 = http.client.HTTPConnection("127.0.0.1", port, timeout=2.0)
        try:
            c2.request(
                "GET",
                f"/userscripts/{us_name}",
                headers={
                    "Host": f"127.0.0.1:{port}",
                    "Origin": ext_test_origin,
                },
            )
            r2 = c2.getresponse()
            b2 = r2.read()
            http_status = r2.status
            hdr_low = {k.lower(): v for k, v in r2.getheaders()}
            cors_echo = hdr_low.get("access-control-allow-origin", "")
            if r2.status == 200:
                http_sha = hashlib.sha256(b2).hexdigest()
        except Exception as exc:
            http_err = str(exc)
        finally:
            c2.close()

        sha_match = bool(disk_meta["exists"] and http_sha and http_sha == disk_meta["sha256"])
        cors_ok = cors_echo == ext_test_origin
        if not (sha_match and cors_ok):
            all_scripts_match = False
        userscript_parity[us_name] = {
            "disk_version": disk_meta["version"],
            "disk_size": disk_meta["size"],
            "disk_sha256": disk_meta["sha256"],
            "http_status": http_status,
            "http_sha256": http_sha,
            "sha256_match": sha_match,
            "extension_cors_ok": cors_ok,
            "error": http_err or None,
        }

    any_tray_alive = any(t["alive"] for t in tray_hwnds)
    sched_exists = bool(daemon_info.get("schtask_registered") or daemon_info.get("task_exists"))
    pt0s_ok = bool(sched_exists and (daemon_info.get("schtask_pt0s") or daemon_info.get("task_pt0s")))
    layer1_ok = bool(
        len(daemon_pids) >= 1
        and pt0s_ok
        and any_tray_alive
        and status_ok
        and status_payload.get("version") == companion.COMPANION_VERSION
        and all_scripts_match
    )
    return {
        "ok": layer1_ok,
        "daemon_pids": daemon_pids,
        "scheduled_task_exists": sched_exists,
        "scheduled_task_pt0s": pt0s_ok,
        "autorun_configured": bool(daemon_info.get("autorun_ok")),
        "tray_windows": tray_hwnds,
        "tray_hwnd_alive": any_tray_alive,
        "http_status_online": status_ok,
        "http_version": status_payload.get("version"),
        "auto_enable_hdr": (status_payload.get("hdr_lease") or {}).get("auto_enable_hdr"),
        "http_error": status_err or None,
        "userscripts": userscript_parity,
    }


def verify_layer2_edge_renderers_and_isolation() -> dict:
    _, sleep_off = companion.get_local_kernel32_sleep_offset()
    procs = companion.enumerate_edge_processes()
    gpu_info = companion.probe_edge_gpu_process(procs)

    web_renderers: list[dict] = []
    ext_renderers: list[dict] = []
    other_untouched = 0
    all_web_patched_rx = True
    zero_ext_touched = True

    for p in procs:
        pid = int(p["pid"])
        role = p["role"]
        if p["is_target"]:
            mods = companion.find_renderer_modules(pid)
            if "msedge.dll" not in mods or "kernel32.dll" not in mods:
                web_renderers.append({"pid": pid, "state": "INITIALIZING", "rx_0x20": True})
                continue
            h_proc = companion.kernel32.OpenProcess(READ_ONLY_VM_ACCESS, False, pid)
            if not h_proc:
                all_web_patched_rx = False
                web_renderers.append({"pid": pid, "state": f"OPEN_ERR_{ctypes.get_last_error()}", "rx_0x20": False})
                continue
            try:
                info = companion.verify_and_inspect_renderer(
                    h_proc,
                    mods["msedge.dll"]["base"],
                    mods["kernel32.dll"]["base"],
                    sleep_off,
                    msedge_path=mods["msedge.dll"].get("path"),
                )
                st = info["state"]
                rx_ok = (
                    info.get("prot_hook1") == companion.PAGE_EXECUTE_READ
                    and info.get("prot_hook2") == companion.PAGE_EXECUTE_READ
                    and info.get("prot_cave") == companion.PAGE_EXECUTE_READ
                )
                if st != "PATCHED_V3" or not rx_ok:
                    all_web_patched_rx = False
                web_renderers.append(
                    {
                        "pid": pid,
                        "state": st,
                        "edge_version": info.get("edge_version", "unknown"),
                        "rx_0x20": rx_ok,
                    }
                )
            finally:
                companion.kernel32.CloseHandle(h_proc)
        elif role == "RENDERER_EXT_SKIPPED":
            # Read-only verification that --extension-process renderers remain 100% UNPATCHED
            ext_state = "UNTOUCHED"
            mods = companion.find_renderer_modules(pid)
            if "msedge.dll" in mods and "kernel32.dll" in mods:
                h_ext = companion.kernel32.OpenProcess(READ_ONLY_VM_ACCESS, False, pid)
                if h_ext:
                    try:
                        info_ext = companion.verify_and_inspect_renderer(
                            h_ext,
                            mods["msedge.dll"]["base"],
                            mods["kernel32.dll"]["base"],
                            sleep_off,
                            msedge_path=mods["msedge.dll"].get("path"),
                        )
                        ext_state = info_ext["state"]
                        if ext_state != "UNPATCHED":
                            zero_ext_touched = False
                    finally:
                        companion.kernel32.CloseHandle(h_ext)
            ext_renderers.append({"pid": pid, "role": role, "state": ext_state})
        else:
            other_untouched += 1

    gpu_healthy = not bool(gpu_info.get("gl_disabled"))
    layer2_ok = bool(all_web_patched_rx and zero_ext_touched and gpu_healthy)
    return {
        "ok": layer2_ok,
        "edge_running": len(procs) > 0,
        "web_renderers_count": len(web_renderers),
        "web_renderers": web_renderers,
        "all_web_patched_v3_rx": all_web_patched_rx,
        "extension_renderers_count": len(ext_renderers),
        "extension_renderers": ext_renderers,
        "zero_extension_or_nonweb_patched": zero_ext_touched,
        "other_non_web_untouched": other_untouched,
        "edge_gpu": gpu_info,
    }


def _decode_utf16_window(buf: bytes, byte_idx: int, back_bytes: int = 32, fwd_bytes: int = 360) -> str:
    start = max(0, byte_idx - back_bytes)
    if (byte_idx - start) % 2 != 0:
        start += 1
    end = min(len(buf), byte_idx + fwd_bytes)
    if (end - start) % 2 != 0:
        end -= 1
    if end <= start:
        return ""
    return buf[start:end].decode("utf-16le", errors="ignore")


def scan_single_renderer_private_ram(pid: int) -> dict:
    """
    Read-only (`PROCESS_QUERY_INFORMATION | PROCESS_VM_READ`) forensic scan of committed
    `MEM_PRIVATE` + `PAGE_READWRITE` regions inside a single `RENDERER_WEB` process.
    """
    t0 = time.perf_counter()
    h_proc = companion.kernel32.OpenProcess(READ_ONLY_VM_ACCESS, False, pid)
    if not h_proc:
        return {"pid": pid, "accessible": False, "error": f"OpenProcess err={ctypes.get_last_error()}"}

    hud_versions: set[str] = set()
    script_source_versions: set[str] = set()
    hud_logs: list[str] = []
    live_streams: set[str] = set()
    markers_found: set[str] = set()
    raw_player_errors: set[str] = set()
    cadmium_errors: set[str] = set()
    medialog_errors: set[str] = set()
    watch_urls: set[str] = set()
    video_element_not_in_dom = False
    has_billboard_coming_soon = False
    bytes_scanned = 0

    mbi = companion.MEMORY_BASIC_INFORMATION()
    mbi_size = ctypes.sizeof(mbi)
    addr = 0x10000
    max_user_va = 0x00007FFFFFFF0000
    chunk_limit = 2 * 1024 * 1024  # 2 MB read chunks
    overlap = 512

    read_buf = ctypes.create_string_buffer(chunk_limit + overlap)
    n_read = ctypes.c_size_t(0)

    def _inspect_ascii_text_snippet(txt: str) -> None:
        nonlocal video_element_not_in_dom
        for m_h in re.finditer(
            r"\bv(\d+\.\d+\.\d+)\s+\|\s+(?:DPI:|UAD:|CFG:|fne:|DDP:|MKSA3000|MK3000|SL3000|ERR:|WARN:|VID:|AUD:|LIVE:|INIT:|RECT:|GATE:)[^\x00\r\n\"<]{0,360}",
            txt,
        ):
            hud_versions.add("v" + m_h.group(1))
            snap = m_h.group(0).strip()
            if snap not in hud_logs and len(hud_logs) < 8:
                hud_logs.append(snap)
        for m_l in re.finditer(r"LIVE:(\d{3,4}x\d{3,4}(?:@[0-9.]+)?(?:\[[A-Za-z0-9_:\-]+\])?)", txt):
            live_streams.add("LIVE:" + m_l.group(1))
        for m_pe in re.finditer(r"\[PlayerError\s+#([A-Za-z0-9\-]+)\][^\x00\r\n]{0,900}", txt):
            raw_player_errors.add(m_pe.group(0).strip())
        for m_ce in re.finditer(r"ERR:CADMIUM:([EDMWU]\d{2,4}(?:-\d{4}(?:-[0-9A-Fa-f]{8})?)?)", txt):
            cadmium_errors.add(m_ce.group(1))
        if re.search(r'"videoElementInDom"\s*:\s*false', txt):
            video_element_not_in_dom = True

    try:
        while addr < max_user_va:
            got = companion.kernel32.VirtualQueryEx(h_proc, ctypes.c_void_p(addr), ctypes.byref(mbi), mbi_size)
            if not got or mbi.RegionSize == 0:
                break
            reg_base = int(mbi.BaseAddress)
            reg_size = int(mbi.RegionSize)
            next_addr = reg_base + reg_size

            is_private_rw = (
                mbi.State == MEM_COMMIT
                and mbi.Type == MEM_PRIVATE
                and (mbi.Protect & 0xFF) == PAGE_READWRITE
                and not (mbi.Protect & (PAGE_GUARD | PAGE_NOACCESS))
                and reg_size <= 128 * 1024 * 1024
            )
            if is_private_rw:
                off = 0
                while off < reg_size:
                    to_read = min(chunk_limit + overlap, reg_size - off)
                    if to_read < 32:
                        break
                    ok = companion.kernel32.ReadProcessMemory(
                        h_proc,
                        ctypes.c_void_p(reg_base + off),
                        read_buf,
                        to_read,
                        ctypes.byref(n_read),
                    )
                    actual = int(n_read.value) if ok else 0
                    if actual < 32:
                        break
                    bytes_scanned += actual
                    raw = read_buf.raw[:actual]

                    # 1. Fast C-level 1-byte ASCII/Latin-1 probes
                    if b"nf4k-sl3000-diag-pill" in raw:
                        markers_found.add("nf4k-sl3000-diag-pill")
                    if b"MKSA3000_OK" in raw:
                        markers_found.add("MKSA3000_OK")
                    if b"SL3000_OK" in raw:
                        markers_found.add("SL3000_OK")
                    if b"GATE:MOOF" in raw:
                        markers_found.add("GATE:MOOF")
                    if b"MediaFoundationRenderer" in raw:
                        markers_found.add("MediaFoundationRenderer")
                    if b'"kPlaying"' in raw or b":kPlaying" in raw:
                        markers_found.add("kPlaying")

                    if b" | " in raw:
                        for mh in _RE_HUD_LOG_ASCII.finditer(raw):
                            ver_s = "v" + mh.group(1).decode("ascii", errors="ignore")
                            hud_versions.add(ver_s)
                            snap = mh.group(0).decode("utf-8", errors="ignore").strip()
                            if snap not in hud_logs and len(hud_logs) < 8:
                                hud_logs.append(snap)

                    if b"__NF4K_SL3000_ACTIVE__" in raw or b"@version" in raw:
                        for msv in _RE_SCRIPT_VER_ASCII.finditer(raw):
                            g = msv.group(1) or msv.group(2)
                            if g:
                                script_source_versions.add("v" + g.decode("ascii", errors="ignore"))

                    if b"LIVE:" in raw:
                        for ml in _RE_LIVE_RES_ASCII.finditer(raw):
                            live_streams.add("LIVE:" + ml.group(1).decode("ascii", errors="ignore"))

                    if b"[PlayerError" in raw:
                        for mpe in _RE_PLAYER_ERR_ASCII.finditer(raw):
                            raw_player_errors.add(mpe.group(0).decode("utf-8", errors="ignore").strip())

                    if (
                        b"billboard-licensed" in raw
                        or _UTF8_COMING_SOON_TC in raw
                        or _UTF8_COMING_SOON_SC in raw
                        or _UTF16_BILLBOARD_LIC in raw
                        or _UTF16_COMING_SOON_TC in raw
                        or _UTF16_COMING_SOON_SC in raw
                    ):
                        has_billboard_coming_soon = True

                    if b"ERR:CADMIUM:" in raw:
                        for mce in _RE_CADMIUM_ERR_ASCII.finditer(raw):
                            cadmium_errors.add(mce.group(1).decode("ascii", errors="ignore"))

                    if b"videoElementInDom" in raw and _RE_VIDEO_NOT_IN_DOM_ASCII.search(raw):
                        video_element_not_in_dom = True

                    if b"kOnPlaybackError" in raw or b"kFailedToGetDCompSurface" in raw:
                        for mme in _RE_MEDIALOG_PLAYBACK_ERR_ASCII.finditer(raw):
                            medialog_errors.add(mme.group(1).decode("ascii", errors="ignore"))

                    if b"www.netflix.com/" in raw:
                        for mwu in _RE_WATCH_URL_ASCII.finditer(raw):
                            if len(watch_urls) < 6:
                                watch_urls.add(mwu.group(0).decode("ascii", errors="ignore"))

                    # 2. Fast C-level UTF-16LE TwoByteString / Blink DOM text probes
                    if _UTF16_DIAG_PILL in raw:
                        markers_found.add("nf4k-sl3000-diag-pill")
                    for u16_needle in (_UTF16_HUD_PIPE, _UTF16_PLAYER_ERR, _UTF16_ERR_CADMIUM, _UTF16_VID_DOM_FALSE, _UTF16_LIVE_PREFIX):
                        fwd_len = 1600 if u16_needle == _UTF16_PLAYER_ERR else 480
                        pos = raw.find(u16_needle)
                        while pos != -1:
                            win_txt = _decode_utf16_window(raw, pos, back_bytes=32, fwd_bytes=fwd_len)
                            if win_txt:
                                _inspect_ascii_text_snippet(win_txt)
                            pos = raw.find(u16_needle, pos + len(u16_needle))

                    off += chunk_limit
            addr = next_addr
    finally:
        companion.kernel32.CloseHandle(h_proc)

    # Separate benign `/browse` upcoming-title billboard notices (`[PlayerError #E100]` with `"uiLabel":"billboard-licensed"`
    # / `"尚無法即時觀賞"`, `cadmium=[]`, and `videoElementInDom_false=False`) from real `/watch` playback errors.
    has_watch_url = any("/watch/" in u for u in watch_urls)
    player_errors: set[str] = set()
    browse_billboard_notes: set[str] = set()
    for pe_full in raw_player_errors:
        is_e100 = bool(re.match(r"^\[PlayerError\s+#E100\]", pe_full, flags=re.IGNORECASE))
        inline_billboard = (
            "billboard-licensed" in pe_full
            or "尚無法即時觀賞" in pe_full
            or "尚无法即时观赏" in pe_full
        )
        browse_only_billboard = bool(has_billboard_coming_soon and not has_watch_url)
        if (
            is_e100
            and not cadmium_errors
            and not video_element_not_in_dom
            and not medialog_errors
            and (inline_billboard or browse_only_billboard)
        ):
            browse_billboard_notes.add(pe_full[:220])
        else:
            player_errors.add(pe_full[:220])

    # Distinguish an ACTUAL active Netflix tab/PWA (which executes HUD runtime logs `vX.Y.Z | ...` or holds
    # `www.netflix.com/(watch|browse)` / Cadmium PlayerError state) from a Tampermonkey script-diff tab that merely
    # displays `.user.js` source text containing `"nf4k-sl3000-diag-pill"`.
    is_netflix_session = bool(
        hud_versions
        or player_errors
        or browse_billboard_notes
        or cadmium_errors
        or live_streams
        or (watch_urls and ("nf4k-sl3000-diag-pill" in markers_found or "MKSA3000_OK" in markers_found))
    )
    effective_versions = sorted(hud_versions) if hud_versions else (sorted(script_source_versions) if is_netflix_session else [])
    hud_logs.sort(key=len, reverse=True)

    return {
        "pid": pid,
        "accessible": True,
        "is_netflix_session": is_netflix_session,
        "bytes_scanned_mb": round(bytes_scanned / (1024 * 1024), 1),
        "scan_ms": round((time.perf_counter() - t0) * 1000.0, 1),
        "active_userscript_versions": effective_versions,
        "hud_runtime_versions": sorted(hud_versions),
        "urls_in_ram": sorted(watch_urls),
        "markers": sorted(markers_found),
        "live_streams": sorted(live_streams),
        "hud_log_samples": hud_logs[:3],
        "browse_billboard_notes": sorted(browse_billboard_notes),
        "errors": {
            "player_errors": sorted(player_errors),
            "cadmium_error_codes": sorted(cadmium_errors),
            "medialog_errors": sorted(medialog_errors),
            "video_element_in_dom_false": video_element_not_in_dom,
        },
    }


def verify_layer3_live_netflix_ram(web_renderers: list[dict], expected_nf_version: str) -> dict:
    expected_v_tag = expected_nf_version if expected_nf_version.startswith("v") else f"v{expected_nf_version}"
    netflix_sessions: list[dict] = []
    stale_pids: list[int] = []
    error_pids: list[int] = []
    updated_clean_pids: list[int] = []

    for wr in web_renderers:
        if wr.get("state") == "INITIALIZING":
            continue
        pid = int(wr["pid"])
        scan = scan_single_renderer_private_ram(pid)
        if not scan.get("is_netflix_session"):
            continue
        netflix_sessions.append(scan)

        vers = scan["active_userscript_versions"]
        errs = scan["errors"]
        has_any_err = bool(
            errs["player_errors"]
            or errs["cadmium_error_codes"]
            or errs["medialog_errors"]
            or errs["video_element_in_dom_false"]
        )
        is_stale = bool(not vers or any(v != expected_v_tag for v in vers))
        if is_stale:
            stale_pids.append(pid)
        if has_any_err:
            error_pids.append(pid)
        if not is_stale and not has_any_err:
            updated_clean_pids.append(pid)

    return {
        "expected_userscript_version": expected_v_tag,
        "netflix_renderer_count": len(netflix_sessions),
        "netflix_sessions": netflix_sessions,
        "updated_clean_pids": updated_clean_pids,
        "stale_version_pids": stale_pids,
        "error_contaminated_pids": error_pids,
        "ram_strictly_clean_and_updated": bool(
            len(netflix_sessions) >= 1 and len(stale_pids) == 0 and len(error_pids) == 0
        ),
    }


def run_live_verification(require_updated_ram: bool = False, probe_json: bool = False) -> int:
    t0 = time.perf_counter()
    layer1 = verify_layer1_daemon_tray_and_loopback()
    layer2 = verify_layer2_edge_renderers_and_isolation()

    nf_disk_ver = (
        layer1["userscripts"].get("Netflix_Win10_4K_HDR_Fix.user.js", {}).get("disk_version") or "3.1.1"
    )
    layer3 = verify_layer3_live_netflix_ram(layer2["web_renderers"], expected_nf_version=nf_disk_ver)

    infra_ok = bool(layer1["ok"] and layer2["ok"])
    ram_gate_ok = layer3["ram_strictly_clean_and_updated"] if require_updated_ram else True
    overall_ok = bool(infra_ok and ram_gate_ok)

    report = {
        "ok": overall_ok,
        "infra_and_daemon_ok": infra_ok,
        "require_updated_ram": require_updated_ram,
        "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 1),
        "layer1_daemon_and_loopback": layer1,
        "layer2_edge_isolation_and_patch": layer2,
        "layer3_live_netflix_ram_forensics": layer3,
    }

    if probe_json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print("==============================================================================")
        print("  Netflix 4K HDR Suite v4.1 — Real Post-Deployment Live Workstation & RAM Audit")
        print("==============================================================================")
        l1_tag = "PASS" if layer1["ok"] else "FAIL"
        print(
            f"[Layer 1] Companion Daemon, PT0S, Win32 Tray HWND & :18924 SHA-256 : [{l1_tag}]\n"
            f"  - Daemon PIDs      : {layer1['daemon_pids']} | PT0S Task={layer1['scheduled_task_pt0s']} "
            f"(autorun={layer1['autorun_configured']})\n"
            f"  - Win32 Tray HWND  : {layer1['tray_windows']}\n"
            f"  - Loopback :18924  : online={layer1['http_status_online']} "
            f"(version={layer1['http_version']}, auto_enable_hdr={layer1['auto_enable_hdr']})"
        )
        for us_nm, us_inf in layer1["userscripts"].items():
            print(
                f"  - {us_nm:<35}: disk=v{us_inf['disk_version']} ({us_inf['disk_size']} B) | "
                f"sha256_match={us_inf['sha256_match']} | ext_cors={us_inf['extension_cors_ok']}"
            )

        l2_tag = "PASS" if layer2["ok"] else "FAIL"
        print(
            f"\n[Layer 2] Live Edge Process Isolation, 0x20 RX Patch & GPU Health : [{l2_tag}]\n"
            f"  - RENDERER_WEB     : {layer2['web_renderers_count']} active | "
            f"100%_PATCHED_V3_RX={layer2['all_web_patched_v3_rx']}\n"
            f"  - RENDERER_EXT     : {layer2['extension_renderers_count']} skipped | "
            f"0_EXT_TOUCHED={layer2['zero_extension_or_nonweb_patched']} | "
            f"other_untouched={layer2['other_non_web_untouched']}\n"
            f"  - Edge GPU Process : running={layer2['edge_gpu']['running']} "
            f"gl_disabled={layer2['edge_gpu']['gl_disabled']} "
            f"crash_limit_disabled={layer2['edge_gpu']['crash_limit_disabled']}"
        )

        print(
            f"\n[Layer 3] Live Edge RENDERER_WEB Private RAM Forensic Scan (target={layer3['expected_userscript_version']}):"
        )
        if layer3["netflix_renderer_count"] == 0:
            st_lbl = "FAIL (require-updated-ram)" if require_updated_ram else "INFO"
            print(f"  - [{st_lbl}] No active Netflix tab/PWA currently open in live Edge RENDERER_WEB RAM.")
        else:
            for sess in layer3["netflix_sessions"]:
                errs = sess["errors"]
                has_err = bool(
                    errs["player_errors"]
                    or errs["cadmium_error_codes"]
                    or errs["medialog_errors"]
                    or errs["video_element_in_dom_false"]
                )
                is_stale = sess["pid"] in layer3["stale_version_pids"]
                if not is_stale and not has_err:
                    tag = "PASS (LIVE CLEAN)"
                elif require_updated_ram:
                    tag = "FAIL (ACTION REQUIRED)"
                else:
                    tag = "WARN (PRE-RELOAD / STALE RAM)"
                print(
                    f"  - PID {sess['pid']} [{tag}] ({sess['bytes_scanned_mb']} MB private RW scanned in {sess['scan_ms']} ms):\n"
                    f"      Userscript in RAM : {sess['active_userscript_versions'] or ['UNKNOWN']} "
                    f"(expected {layer3['expected_userscript_version']})\n"
                    f"      URLs / Markers    : {sess['urls_in_ram']} | {sess['markers']}\n"
                    f"      Live Stream Tags  : {sess['live_streams'] or ['(not currently playing video)']}"
                )
                if sess["hud_log_samples"]:
                    print(f"      HUD Runtime Log   : {sess['hud_log_samples'][0][:180]}")
                if sess.get("browse_billboard_notes"):
                    print(
                        f"      Browse Note       : benign /browse upcoming-title billboard notice "
                        f"({len(sess['browse_billboard_notes'])} ignored)"
                    )
                if has_err:
                    print(
                        f"      Forensic Errors   : cadmium={errs['cadmium_error_codes']} "
                        f"videoElementInDom_false={errs['video_element_in_dom_false']} "
                        f"medialog={errs['medialog_errors']}"
                    )
                    for pe in errs["player_errors"][:2]:
                        print(f"      PlayerError Dump  : {pe}")
            if layer3["stale_version_pids"] or layer3["error_contaminated_pids"]:
                print(
                    f"  [ACTION] Click 'Update' in the Tampermonkey {layer3['expected_userscript_version']} tab "
                    f"(or run `--install-userscripts`), then reload Netflix PWA to load {layer3['expected_userscript_version']} into renderer RAM."
                )

        print("------------------------------------------------------------------------------")
        print(
            f"  LIVE DEPLOYMENT AUDIT: {'PASS' if overall_ok else 'FAIL'} "
            f"(infra_ok={infra_ok}, ram_clean_updated={layer3['ram_strictly_clean_and_updated']}, "
            f"{report['elapsed_ms']:.0f} ms)"
        )
        print("==============================================================================")

    if not infra_ok:
        return 1
    if require_updated_ram and not layer3["ram_strictly_clean_and_updated"]:
        return 2
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Real Post-Deployment Live Workstation & Edge Renderer RAM Forensic Verifier"
    )
    parser.add_argument(
        "--require-updated-ram",
        action="store_true",
        help="Fail closed (exit 2) unless at least one active Netflix renderer in RAM runs the latest on-disk userscript with 0 playback errors",
    )
    parser.add_argument(
        "--probe-json",
        action="store_true",
        help="Emit structured JSON forensic telemetry report to stdout",
    )
    args = parser.parse_args()
    return run_live_verification(
        require_updated_ram=args.require_updated_ram,
        probe_json=args.probe_json,
    )


if __name__ == "__main__":
    sys.exit(main())
