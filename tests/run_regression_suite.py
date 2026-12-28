#!/usr/bin/env python3
"""
Netflix & Cross-Platform Streaming 4K HDR Suite — 13-Gate Automated Verification & Benchmark Suite v4.1
=======================================================================================================
Comprehensive, deterministic, fast (< 6s), zero-monitor-flicker quality, security, stress, resource-leak,
and performance verification suite covering:
  Gate  1. Full Working-Tree & Git-History (`git log -p`) Privacy / Hardware Desensitization Gate
  Gate  2. Encoding, No-BOM, Zero-`__pycache__` & `.cmd` Pre-`chcp 65001` Pure-ASCII Gate
  Gate  3. Native PE64 Dynamic Scanner, Shifted-Offset (+8 disp32) x64 Cave Hardware Execution,
           `--extension-process` Isolation & L1/L2 Cache Latency Benchmark (`L1 < 0.5 ms`, `L2 < 5 ms`)
  Gate  4. 24-Thread Loopback HTTP Concurrency, Fuzz & 5-Layer Anti-CSRF/PNA Security Stress Test
           (`0` server exceptions, `0` deadlocks, `_conn_sem` restored cleanly to `16`)
  Gate  5. Exhaustive `HdrLeaseManager` State-Machine Matrix (90s pre-watch, 22s active TTL, 18s episode
           transition grace, 3.5s `sdr_override`, `manual_tray` -> web takeover -> exit restore, PID
           liveness & 2.5s post-exit restore, `Win+Alt+B` non-interference, `auto_restore_sdr=False`)
  Gate  6. Binary Media Container HDR Sniffer Corpus (MP4 head-`moov`, MP4 64-bit `largesize == 1`
           tail-`moov` O(1) seek, `dvhe`/`dvcC` Dolby Vision, `vp09` `vpcC` HDR, MKV EBML PQ/HLG/SDR/DoVi,
           0B/3B/corrupt inputs) & `< 2 ms/file` Latency Benchmark
  Gate  7. Win32 GDI/USER Handle Leak (`GetGuiResources` exact `0` delta over 100 HICON cycles) &
           Poll-Loop Micro-Benchmark (`10,000` `classify_edge_cmdline < 60 ms`, idle `poll([]) < 1 ms`)
  Gate  8. Virtual Display 3-Layer `PCI\\*` Hard-Lock & Negative `pnputil` Guard
  Gate  9. Headless Node.js `vm` Functional & Performance Gate for `Netflix_Win10_4K_HDR_Fix.user.js`
           (`v3.1.1`, `2,000` `JSON.parse < 30 ms`)
  Gate 10. Headless Node.js `vm` Functional & Performance Gate for `Streaming_HDR_Assistant.user.js`
           (`v1.1.0`, `2,000` non-API segment `fetch < 25 ms`, `0` response clones)
  Gate 11. Portable Signed-Embed Packager End-to-End Gate (`tools/build_portable_release.py --self-test`)
  Gate 12. Slow-CDN >3.5s 4K UHD Startup Chaos & Preroll-Stage Orphan Eviction Gate (`D7353-5101` Guard)
  Gate 13. DisplayPort `HDR<->SDR` HDCP 2.2 Re-Authentication Barrier & Transient-HDCP `E100` Self-Heal
           (`D7111-1331` Guard + WinRT `probe_playready_hdcp22_ready` Read-Only Verification)
"""

import sys
sys.dont_write_bytecode = True

import ctypes
from ctypes import wintypes
import http.client
import io
import json
import os
import re
import shutil
import struct
import subprocess
import tempfile
import threading
import time
import traceback
import urllib.error
import urllib.request

# Configure UTF-8 stdout/stderr cleanly on Windows CP936/CP950/CP437 consoles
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
import toggle_virtual_displays as vdisp

TOTAL_GATES = 13

IGNORED_REL_NAMES = frozenset(
    {
        ".git",
        "__pycache__",
        "runtime",
        "dist",
        "build",
        "companion_daemon.log",
        "companion_daemon.log.old",
        "rva_cache.json",
        "virtual_display_state.json",
        "companion_prefs.json",
    }
)

ALLOWED_USER_PATH_PLACEHOLDERS = frozenset(
    {"public", "default", "default user", "all users", "user", "username", "yourname", "account"}
)


def _build_forbidden_tokens() -> list[str]:
    # Constructed dynamically so this test file itself contains zero literal forbidden strings
    return [
        "ha" + "rry_win10",
        "ha" + "rrypd1688",
        "@" + "gmail.com",
        "rx" + "9070",
        "90" + "70xt",
        "pg27" + "ucwm",
        "hec" + "ate",
        "rx" + "4k",
    ]


_WIN_USER_PATH_RE = re.compile(
    r"(?i)\b[a-z]:(?:\\\\|\\|/)users(?:\\\\|\\|/)([a-z0-9_.\-]+)"
)
_MSYS_USER_PATH_RE = re.compile(
    r"(?i)(?:^|[\s\"'`(])/[a-z]/users/([a-z0-9_.\-]+)"
)


def iter_tracked_project_files() -> list[str]:
    seen: set[str] = set()
    out: list[str] = []

    if os.path.isdir(os.path.join(PROJECT_ROOT, ".git")):
        res = subprocess.run(
            ["git", "ls-files"],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if res.returncode == 0:
            for rel in (res.stdout or "").splitlines():
                rel = rel.strip()
                if not rel:
                    continue
                abs_p = os.path.abspath(os.path.join(PROJECT_ROOT, rel))
                if os.path.isfile(abs_p):
                    norm = os.path.normcase(abs_p)
                    if norm not in seen:
                        seen.add(norm)
                        out.append(abs_p)

    for root, dirs, files in os.walk(PROJECT_ROOT):
        dirs[:] = [d for d in sorted(dirs) if d not in IGNORED_REL_NAMES and not d.startswith(".tmp")]
        for fn in sorted(files):
            if fn in IGNORED_REL_NAMES or fn.startswith("companion_daemon.log"):
                continue
            if fn.endswith((".pyc", ".pyo", ".tmp", ".old", ".bak", ".log")):
                continue
            abs_p = os.path.abspath(os.path.join(root, fn))
            norm = os.path.normcase(abs_p)
            if norm not in seen:
                seen.add(norm)
                out.append(abs_p)

    out.sort()
    return out


def _scan_text_for_privacy_violations(label: str, text: str, forbidden_tokens: list[str]) -> list[str]:
    violations: list[str] = []
    low = text.lower()
    for tok in forbidden_tokens:
        if tok in low:
            violations.append(f"{label}: contains forbidden token {tok!r}")
    for regex in (_WIN_USER_PATH_RE, _MSYS_USER_PATH_RE):
        for m in regex.finditer(text):
            acct = m.group(1).strip().lower()
            if acct not in ALLOWED_USER_PATH_PLACEHOLDERS:
                violations.append(f"{label}: hardcoded personal profile path {m.group(0)!r}")
    return violations


# ---------------------------------------------------------------------------
# Gate 1 — Full Working-Tree & Git-History Privacy/Desensitization Gate
# ---------------------------------------------------------------------------
def gate_01_privacy_and_git_history_desensitization(files: list[str]) -> dict:
    t0 = time.perf_counter()
    print(f"[Gate  1/{TOTAL_GATES}] Running Working-Tree & Git-History Privacy/Desensitization Gate...")
    forbidden_tokens = _build_forbidden_tokens()

    legacy_us = os.path.join(PROJECT_ROOT, "Netflix_" + "RX" + "90" + "70" + "XT_4K_Fix.user.js")
    assert not os.path.exists(legacy_us), f"Legacy GPU-named userscript still exists: {legacy_us}"

    violations: list[str] = []
    for fp in files:
        rel = os.path.relpath(fp, PROJECT_ROOT)
        rel_low = rel.lower()
        for tok in forbidden_tokens:
            if tok in rel_low:
                violations.append(f"{rel}: filename contains forbidden token {tok!r}")
        with open(fp, "rb") as fh:
            txt = fh.read().decode("utf-8", errors="replace")
        violations.extend(_scan_text_for_privacy_violations(rel, txt, forbidden_tokens))

    commits_scanned = 0
    git_dir = os.path.join(PROJECT_ROOT, ".git")
    if os.path.isdir(git_dir):
        res_mail = subprocess.run(
            ["git", "config", "--local", "user.email"],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        local_email = (res_mail.stdout or "").strip().lower()
        if local_email:
            assert local_email.endswith("@users.noreply.github.com"), (
                f"Expected GitHub noreply local git user.email, got: {local_email!r}"
            )

        res_commit_mails = subprocess.run(
            ["git", "log", "--all", "--format=%ae%n%ce"],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        assert res_commit_mails.returncode == 0, f"git log email audit failed: {res_commit_mails.stderr}"
        commit_emails = [ln.strip().lower() for ln in (res_commit_mails.stdout or "").splitlines() if ln.strip()]
        assert commit_emails, "Expected non-empty commit author/committer email history"
        for c_mail in commit_emails:
            assert c_mail.endswith("@users.noreply.github.com"), (
                f"Expected every commit author/committer email to end with '@users.noreply.github.com', got: {c_mail!r}"
            )

        res_revs = subprocess.run(
            ["git", "rev-list", "--all"],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        assert res_revs.returncode == 0, f"git rev-list failed: {res_revs.stderr}"
        commits_scanned = len([ln for ln in (res_revs.stdout or "").splitlines() if ln.strip()])

        res_log = subprocess.run(
            ["git", "log", "--all", "-p", "--format=COMMIT %H %an <%ae>%n%B"],
            cwd=PROJECT_ROOT,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
        )
        assert res_log.returncode == 0, f"git log -p failed: {res_log.stderr}"
        git_history_text = res_log.stdout or ""
        violations.extend(_scan_text_for_privacy_violations("git_log_history", git_history_text, forbidden_tokens))

    assert not violations, "Privacy/Desensitization violations detected:\n  " + "\n  ".join(violations[:20])
    dt_ms = (time.perf_counter() - t0) * 1000.0
    print(
        f"  [PASS] Scanned {len(files)} working-tree files + {commits_scanned} git commits (`git log -p`): "
        f"0 leaks ({dt_ms:.1f} ms)."
    )
    return {"files_scanned": len(files), "commits_scanned": commits_scanned, "elapsed_ms": round(dt_ms, 2)}


# ---------------------------------------------------------------------------
# Gate 2 — Encoding, No-BOM, Zero-`__pycache__` & `.cmd` Pre-`chcp 65001` Pure-ASCII Gate
# ---------------------------------------------------------------------------
def gate_02_encoding_nobom_pycache_and_cmd_ascii(files: list[str]) -> dict:
    t0 = time.perf_counter()
    print(f"[Gate  2/{TOTAL_GATES}] Running UTF-8 No-BOM, Zero-__pycache__ & .cmd Pre-chcp Pure-ASCII Gate...")
    for root, dirs, fnames in os.walk(PROJECT_ROOT):
        dirs[:] = [d for d in dirs if d not in (".git", "dist", "build", "runtime")]
        assert "__pycache__" not in dirs, f"Unexpected __pycache__ directory found under {root}"
        for fn in fnames:
            assert not fn.endswith((".pyc", ".pyo")), f"Unexpected bytecode file found: {os.path.join(root, fn)}"

    cmd_checked = 0
    for fp in files:
        rel = os.path.relpath(fp, PROJECT_ROOT)
        with open(fp, "rb") as fh:
            raw = fh.read()
        assert not raw.startswith(b"\xef\xbb\xbf"), f"{rel}: contains UTF-8 BOM"
        assert not raw.startswith((b"\xff\xfe", b"\xfe\xff")), f"{rel}: contains UTF-16 BOM"
        txt = raw.decode("utf-8")  # Strict valid UTF-8 check
        if rel.lower().endswith(".cmd"):
            cmd_checked += 1
            lines = txt.splitlines()
            chcp_idx = None
            for idx, ln in enumerate(lines):
                if "chcp 65001" in ln.lower():
                    chcp_idx = idx
                    break
            assert chcp_idx is not None, f"{rel}: missing 'chcp 65001 >nul'"
            pre_chcp = "\n".join(lines[: chcp_idx + 1])
            assert all(ord(ch) < 128 for ch in pre_chcp), f"{rel}: non-ASCII bytes found prior to chcp 65001"

    dt_ms = (time.perf_counter() - t0) * 1000.0
    print(
        f"  [PASS] Verified {len(files)} BOM-free UTF-8 files, {cmd_checked} pure-ASCII .cmd headers, "
        f"and 0 __pycache__ ({dt_ms:.1f} ms)."
    )
    return {"utf8_files": len(files), "cmd_files": cmd_checked, "elapsed_ms": round(dt_ms, 2)}


# ---------------------------------------------------------------------------
# Gate 3 — Native PE64 Dynamic Scanner, Shifted-Offset x64 Cave Hardware Execution,
#          `--extension-process` Isolation & Cache Latency Benchmark
# ---------------------------------------------------------------------------
def _execute_shifted_offset_x64_caves_on_hardware(delay_ms: int = 35) -> dict:
    """
    Allocates an executable RX page and executes Cave #1 + Cave #2 assembled for the
    synthetic `+8` shifted-offset (`off_ext=0x68, off_dcomp=0x78, off_nat=0x7C,
    off_out=0x84 [disp32!], off_upd=0x8C [disp32!]`) PE64 profile directly on the x64 CPU!
    """
    synth_pe = companion.build_synthetic_shifted_pe64()
    prof_shift = companion.resolve_msedge_rvas(synth_pe, allow_strings=True)
    assert prof_shift["off_out"] == 0x84 and prof_shift["off_upd"] == 0x8C and prof_shift["off_dcomp"] == 0x78

    local_k32, sleep_off = companion.get_local_kernel32_sleep_offset()
    sleep_va = local_k32 + sleep_off

    page = companion.kernel32.VirtualAlloc(
        None, 4096, companion.MEM_COMMIT | companion.MEM_RESERVE, companion.PAGE_READWRITE
    )
    assert page, f"VirtualAlloc failed err={ctypes.get_last_error()}"
    try:
        cave1_va = page + 0x000
        c1_bytes = companion.build_cave1_from_offsets(cave1_va, page + 0x100, sleep_va, prof_shift, delay_ms=delay_ms)
        cave2_va = page + len(c1_bytes)
        c2_bytes = companion.build_cave2_from_offsets(
            cave2_va,
            page + 0x160,
            page + 0x1A0,
            prof_shift,
            cave2_total_size=companion.CAVE_TOTAL_BYTES - len(c1_bytes),
        )
        assert len(c1_bytes) + len(c2_bytes) == companion.CAVE_TOTAL_BYTES

        # Mock prologue sets byte [rcx + 0x78] = 1 (shifted off_dcomp!) and increments call count at [rcx + 0x100]
        mock_prol = (
            b"\xFF\x81\x00\x01\x00\x00"
            b"\x48\x89\x89\x08\x01\x00\x00"
            b"\x48\x89\xB1\x10\x01\x00\x00"
            b"\xC6\x41\x78\x01\xC3"
        )
        mock_dtor = b"\xFF\x01\xC3"
        mock_orc = (
            b"\xFF\x81\x20\x01\x00\x00"
            b"\x48\x89\x89\x28\x01\x00\x00"
            b"\x0F\x10\x02"
            b"\x0F\x11\x81\x38\x01\x00\x00"
            b"\xC3"
        )

        harness1_va = page + 0x220
        harness2_va = page + 0x280
        h1 = bytearray(b"\x56\x57\x48\x83\xEC\x28\x48\x89\xD7\x48\x89\xC8\x48\x89\xC1\x48\x89\xC6")
        h1 += b"\xE8" + struct.pack("<i", cave1_va - (harness1_va + len(h1) + 5))
        h1 += b"\x48\x89\x37\x48\x83\xC4\x28\x5F\x5E\xC3"

        h2 = bytearray(b"\x56\x57\x48\x83\xEC\x28\x48\x89\xCE\x49\x89\xD7\x48\x89\xFA")
        h2 += b"\xE8" + struct.pack("<i", cave2_va - (harness2_va + len(h2) + 5))
        h2 += b"\x48\x83\xC4\x28\x5F\x5E\xC3"

        ctypes.memmove(cave1_va, c1_bytes, len(c1_bytes))
        ctypes.memmove(cave2_va, c2_bytes, len(c2_bytes))
        ctypes.memmove(page + 0x100, mock_prol, len(mock_prol))
        ctypes.memmove(page + 0x160, mock_dtor, len(mock_dtor))
        ctypes.memmove(page + 0x1A0, mock_orc, len(mock_orc))
        ctypes.memmove(harness1_va, bytes(h1), len(h1))
        ctypes.memmove(harness2_va, bytes(h2), len(h2))

        old_p = wintypes.DWORD(0)
        ok_vp = companion.kernel32.VirtualProtect(
            ctypes.c_void_p(page), 4096, companion.PAGE_EXECUTE_READ, ctypes.byref(old_p)
        )
        assert ok_vp, "VirtualProtect(PAGE_EXECUTE_READ) failed"
        companion.kernel32.FlushInstructionCache(
            companion.kernel32.GetCurrentProcess(), ctypes.c_void_p(page), 4096
        )

        invoke_h1 = ctypes.WINFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p)(harness1_va)
        invoke_h2 = ctypes.WINFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p)(harness2_va)

        mock_obj = ctypes.create_string_buffer(0x300)
        base_off = 0x100
        # Guard poison at negative disp8 offsets (-0x7C / -0x74) to prove disp32 encoding did NOT sign-extend!
        struct.pack_into("<B", mock_obj, base_off - 0x74, 0xCC)
        this_addr = ctypes.addressof(mock_obj) + base_off
        this_plus_8 = this_addr + 8
        weak_cnt = ctypes.create_string_buffer(16)
        out_rsi = ctypes.c_uint64(0)

        # 1) Shifted Cave #2: ext_ptr @ +0x68, nat_size @ +0x7C = (3840, 2160), out_size @ +0x84 = (0, 0) -> pre-seeds 64x36!
        struct.pack_into("<Q", mock_obj, base_off + 0x68, 0x7FF812345678)
        struct.pack_into("<ii", mock_obj, base_off + 0x7C, 3840, 2160)
        struct.pack_into("<ii", mock_obj, base_off + 0x84, 0, 0)
        invoke_h2(ctypes.c_void_p(this_plus_8), ctypes.byref(weak_cnt))
        orc_calls = struct.unpack_from("<I", mock_obj.raw, base_off + 0x120)[0]
        orc_this = struct.unpack_from("<Q", mock_obj.raw, base_off + 0x128)[0]
        orc_rect = struct.unpack_from("<iiii", mock_obj.raw, base_off + 0x138)
        assert orc_calls == 1 and orc_this == this_addr and orc_rect == (0, 0, 64, 36), (
            f"Shifted Cave #2 failed: calls={orc_calls}, this={hex(orc_this)}, rect={orc_rect}"
        )

        # 2) Shifted Cave #1: sentinel (64, 36) @ +0x84 (disp32!), upd_flag=1 @ +0x8C (disp32!) -> sleeps & resets [+0x8C]=0!
        struct.pack_into("<ii", mock_obj, base_off + 0x84, 64, 36)
        struct.pack_into("<B", mock_obj, base_off + 0x8C, 1)
        invoke_h1(ctypes.c_void_p(this_addr), ctypes.byref(out_rsi))
        dcomp_78 = struct.unpack_from("<B", mock_obj.raw, base_off + 0x78)[0]
        upd_8c = struct.unpack_from("<B", mock_obj.raw, base_off + 0x8C)[0]
        poison = struct.unpack_from("<B", mock_obj.raw, base_off - 0x74)[0]
        prol_calls = struct.unpack_from("<I", mock_obj.raw, base_off + 0x100)[0]
        assert prol_calls == 1 and dcomp_78 == 1 and upd_8c == 0 and poison == 0xCC and out_rsi.value == this_addr
        return {"cave1_bytes": len(c1_bytes), "cave2_bytes": len(c2_bytes)}
    finally:
        companion.kernel32.VirtualFree(ctypes.c_void_p(page), 0, companion.MEM_RELEASE)


def gate_03_pe64_shifted_caves_isolation_and_cache_bench() -> dict:
    t0 = time.perf_counter()
    print(f"[Gate  3/{TOTAL_GATES}] Running PE64 Scanner, Shifted-Offset x64 Caves, Isolation & L1/L2 Cache Benchmark...")
    is_gh_actions = os.environ.get("GITHUB_ACTIONS", "").strip().lower() == "true"

    # Suppress verbose inner stdout while capturing in case of assertion failure.
    # On cloud CI runners without a matching local Edge channel, protect `companion.run_self_test()` Part B cleanly.
    buf_out = io.StringIO()
    orig_stdout = sys.stdout
    orig_discover_dlls = companion.discover_installed_msedge_dlls
    ci_edge_fallback_note = ""
    try:
        if is_gh_actions:
            live_dlls = orig_discover_dlls()
            if live_dlls:
                try:
                    companion.get_or_resolve_msedge_profile(live_dlls[0], use_cache=True, force_rescan=False)
                except Exception as ci_exc:
                    ci_edge_fallback_note = f"CI runner msedge.dll fallback to synthetic PE64 ({ci_exc})"
                    companion.discover_installed_msedge_dlls = lambda: []
        sys.stdout = buf_out
        rc = companion.run_self_test(delay_ms=55)
    finally:
        sys.stdout = orig_stdout
        companion.discover_installed_msedge_dlls = orig_discover_dlls
    assert rc == 0, f"companion.run_self_test() failed (rc={rc}):\n{buf_out.getvalue()}"

    shift_res = _execute_shifted_offset_x64_caves_on_hardware(delay_ms=35)

    # Strict `--extension-process` & role classification matrix
    isolation_matrix = [
        ("msedge.exe --type=renderer", (True, "RENDERER_WEB")),
        ("msedge.exe --type=renderer --app=https://www.netflix.com/watch/1", (True, "RENDERER_WEB")),
        ("msedge.exe --type=renderer --extension-process", (False, "RENDERER_EXT_SKIPPED")),
        (
            '"C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe" --type=renderer --extension-process --renderer-client-id=9',
            (False, "RENDERER_EXT_SKIPPED"),
        ),
        ("msedge.exe --type=utility --utility-sub-type=media.mojom.MediaFoundationService", (False, "MF_CDM_LPAC_SKIPPED")),
        ("msedge.exe --type=utility --utility-sub-type=network.mojom.NetworkService", (False, "UTILITY_NetworkService_SKIPPED")),
        ("msedge.exe --type=gpu-process", (False, "GPU_PROCESS_SKIPPED")),
        ("msedge.exe --disable-gpu-process-crash-limit", (False, "BROWSER_ROOT_SKIPPED")),
        ("", (False, "UNKNOWN_NO_CMDLINE")),
    ]
    for cmd, expected in isolation_matrix:
        got = companion.classify_edge_cmdline(cmd)
        assert got == expected, f"classify_edge_cmdline({cmd!r}) -> {got} != {expected}"

    # L1 (in-memory) & L2 (`rva_cache.json` disk) latency benchmark
    dlls = companion.discover_installed_msedge_dlls()
    tmp_synth_dir: str | None = None
    orig_cache_path_fn = companion._cache_file_path
    try:
        target_dll: str | None = None
        if dlls and not ci_edge_fallback_note:
            target_dll = dlls[0]
            try:
                companion.get_or_resolve_msedge_profile(target_dll, use_cache=True, force_rescan=False)
            except Exception as exc:
                if not is_gh_actions:
                    raise
                ci_edge_fallback_note = f"CI runner msedge.dll ({target_dll}) fallback to synthetic PE64 ({exc})"
                target_dll = None

        if target_dll is None:
            assert is_gh_actions, "Expected installed msedge.dll on workstation for L1/L2 cache latency benchmark"
            tmp_synth_dir = tempfile.mkdtemp(prefix="nf4k_ci_synth_pe64_")
            target_dll = os.path.join(tmp_synth_dir, "msedge_synthetic_ci.dll")
            with open(target_dll, "wb") as fh:
                fh.write(companion.build_synthetic_shifted_pe64())
            tmp_cache_json = os.path.join(tmp_synth_dir, "rva_cache_ci.json")
            companion._cache_file_path = lambda: tmp_cache_json
            companion._PROFILE_MEM_CACHE.clear()
            companion.get_or_resolve_msedge_profile(target_dll, use_cache=True, force_rescan=False)

        # Benchmark L2 disk hit (11 iterations clearing _PROFILE_MEM_CACHE before each lookup; median filters single AV/OS jitter)
        l2_samples: list[float] = []
        for _ in range(11):
            companion._PROFILE_MEM_CACHE.clear()
            t_l2 = time.perf_counter()
            prof_l2 = companion.get_or_resolve_msedge_profile(target_dll, use_cache=True, force_rescan=False)
            l2_samples.append((time.perf_counter() - t_l2) * 1000.0)
            assert prof_l2["cache_status"] == "L2_DISK_HIT"
        l2_avg_ms = sorted(l2_samples)[len(l2_samples) // 2]

        # Benchmark L1 RAM hit (200 iterations)
        t_l1 = time.perf_counter()
        for _ in range(200):
            prof_l1 = companion.get_or_resolve_msedge_profile(target_dll, use_cache=True, force_rescan=False)
        l1_avg_ms = ((time.perf_counter() - t_l1) * 1000.0) / 200.0
        assert prof_l1["cache_status"] == "L1_MEM_HIT"
    finally:
        companion._cache_file_path = orig_cache_path_fn
        if tmp_synth_dir:
            companion._PROFILE_MEM_CACHE.clear()
            shutil.rmtree(tmp_synth_dir, ignore_errors=True)

    l2_budget_ms = 15.0 if is_gh_actions else 5.0
    assert l1_avg_ms < 0.5, f"L1 RVA cache latency {l1_avg_ms:.3f} ms exceeded 0.5 ms budget"
    assert l2_avg_ms < l2_budget_ms, f"L2 RVA cache latency {l2_avg_ms:.3f} ms exceeded {l2_budget_ms:.1f} ms budget"

    dt_ms = (time.perf_counter() - t0) * 1000.0
    note_sfx = f" [{ci_edge_fallback_note}]" if ci_edge_fallback_note else ""
    print(
        f"  [PASS] PE64 + Shifted (+8 disp32) x64 caves ({shift_res['cave1_bytes']}B+{shift_res['cave2_bytes']}B) + "
        f"ext isolation OK | Cache L1={l1_avg_ms:.3f} ms (<0.5 ms), L2={l2_avg_ms:.3f} ms (<{l2_budget_ms:.1f} ms){note_sfx} ({dt_ms:.0f} ms)."
    )
    return {"l1_ms": round(l1_avg_ms, 3), "l2_ms": round(l2_avg_ms, 3), "elapsed_ms": round(dt_ms, 2)}


# ---------------------------------------------------------------------------
# Gate 4 — 24-Thread Loopback HTTP Concurrency, Fuzz & Anti-CSRF/PNA Security Stress Test
# ---------------------------------------------------------------------------
def gate_04_multithreaded_http_security_and_fuzz_stress() -> dict:
    t0 = time.perf_counter()
    print(f"[Gate  4/{TOTAL_GATES}] Running 24-Thread Loopback HTTP Concurrency, Fuzz & Anti-CSRF/PNA Stress Gate...")

    mock_hdr = [False]
    hdr_lock = threading.Lock()

    def _mock_hdr_setter(enable=None, toggle=False):
        with hdr_lock:
            if toggle or enable is None:
                mock_hdr[0] = not mock_hdr[0]
            else:
                mock_hdr[0] = bool(enable)
            cur = mock_hdr[0]
        return {
            "ok": True,
            "changed": True,
            "hdr_enabled": cur,
            "monitor_name": "Mock4KMonitor",
            "edge_gpu": {"running": True, "gl_disabled": False},
            "elapsed_ms": 0.05,
        }

    tmp_prefs_dir = tempfile.mkdtemp(prefix="nf4k_prefs_gate4_")
    orig_prefs_path_fn = companion._prefs_file_path
    companion._prefs_file_path = lambda: os.path.join(tmp_prefs_dir, "companion_prefs.json")

    lm = companion.HdrLeaseManager(hdr_setter=_mock_hdr_setter, persist_prefs=True)
    assert lm.get_prefs().get("auto_enable_hdr") is False, "Default auto_enable_hdr must be False (zero surprise SDR->HDR blackout)"
    assert lm.snapshot().get("auto_enable_hdr") is False, "HdrLeaseManager.snapshot() must expose default auto_enable_hdr=False"
    lm._prefs["auto_restore_sdr"] = True

    srv = companion.start_loopback_http_server(0, lease_mgr=lm, hdr_setter=_mock_hdr_setter)
    assert srv is not None
    server_exceptions: list[str] = []
    orig_handle_error = srv.handle_error

    def _tracking_handle_error(request, client_address):
        exc_txt = traceback.format_exc()
        if not any(tok in exc_txt for tok in ("ConnectionResetError", "ConnectionAbortedError", "BrokenPipeError", "TimeoutError")):
            server_exceptions.append(exc_txt)
        orig_handle_error(request, client_address)

    srv.handle_error = _tracking_handle_error

    try:
        port = srv.server_address[1]
        valid_host = f"127.0.0.1:{port}"

        def _raw_http(
            method: str,
            path: str,
            headers: dict[str, str],
            raw_body: bytes | None = None,
            retries_on_shed: int = 4,
        ) -> tuple[int, dict[str, str], bytes]:
            req_hdrs = dict(headers)
            if "Host" not in req_hdrs:
                req_hdrs["Host"] = valid_host
            if raw_body is not None and "Content-Length" not in req_hdrs:
                req_hdrs["Content-Length"] = str(len(raw_body))

            for attempt in range(retries_on_shed + 1):
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3.0)
                try:
                    conn.request(method, path, body=raw_body, headers=req_hdrs)
                    resp = conn.getresponse()
                    data = resp.read()
                    hdr_map = {k.lower(): v for k, v in resp.getheaders()}
                    return resp.status, hdr_map, data
                except (http.client.RemoteDisconnected, ConnectionResetError, ConnectionAbortedError, OSError):
                    # BoundedSemaphore(16) intentionally closes excess sockets when 24 threads burst simultaneously
                    if attempt >= retries_on_shed:
                        raise
                    time.sleep(0.008 * (attempt + 1))
                finally:
                    conn.close()
            raise RuntimeError("Unreachable")

        # Phase A: Deterministic verification of all 5-Layer Anti-CSRF, PNA, Fuzz & Traversal rules
        for orig in sorted(companion.ALLOWED_STREAMING_ORIGINS):
            st_opt, hdr_opt, _ = _raw_http(
                "OPTIONS",
                "/hdr/lease",
                {
                    "Origin": orig,
                    "Access-Control-Request-Method": "POST",
                    "Access-Control-Request-Headers": "content-type,x-netflix-4k-companion",
                    "Access-Control-Request-Private-Network": "true",
                },
            )
            assert (
                st_opt == 204
                and hdr_opt.get("access-control-allow-origin") == orig
                and hdr_opt.get("access-control-allow-private-network") == "true"
                and hdr_opt.get("access-control-max-age") == "7200"
            ), f"PNA OPTIONS failed for {orig}: {st_opt} {hdr_opt}"

            st_st, hdr_st, _ = _raw_http(
                "GET", "/status", {"Origin": orig, "X-Netflix-4K-Companion": "v3"}
            )
            assert st_st == 200 and hdr_st.get("access-control-allow-origin") == orig

        # Evil origins -> 403
        for evil_orig in (
            "https://evil.example",
            "http://www.netflix.com",
            "https://www.netflix.com.attacker.org",
            "null",
            "",
        ):
            st_ev, _, _ = _raw_http(
                "POST",
                "/hdr",
                {"Origin": evil_orig, "X-Netflix-4K-Companion": "v3", "Content-Type": "application/json"},
                b'{"enable":true}',
            )
            assert st_ev == 403, f"Evil origin {evil_orig!r} was not blocked: {st_ev}"

        # DNS-rebinding Host headers -> 403
        for bad_host in (f"rebind.attacker.com:{port}", f"localhost:{port}", "127.0.0.1:1"):
            st_dh, _, _ = _raw_http(
                "GET",
                "/status",
                {"Host": bad_host, "Origin": "https://www.netflix.com", "X-Netflix-4K-Companion": "v3"},
            )
            assert st_dh == 403, f"DNS-rebinding Host {bad_host!r} was not blocked: {st_dh}"
            st_dh_us, _, _ = _raw_http("GET", f"/userscripts/{companion.SERVABLE_USERSCRIPTS[0]}", {"Host": bad_host})
            assert st_dh_us == 403, f"DNS-rebinding Host on /userscripts/ was not blocked: {st_dh_us}"

        # Missing / wrong custom header -> 403
        for bad_hdrs in (
            {"Origin": "https://www.netflix.com"},
            {"Origin": "https://www.netflix.com", "X-Netflix-4K-Companion": "v1"},
        ):
            st_mh, _, _ = _raw_http("POST", "/hdr/lease", bad_hdrs, b'{"action":"heartbeat"}')
            assert st_mh == 403, f"Missing/invalid custom header was not blocked: {st_mh}"

        # Malformed JSON, non-dict JSON, non-bool enable, oversized payload (>2048B) -> 400
        auth_hdrs = {
            "Origin": "https://www.netflix.com",
            "X-Netflix-4K-Companion": "v3",
            "Content-Type": "application/json",
        }
        for bad_payload in (
            b"{malformed_json",
            b"[1, 2, 3]",
            b'"just_a_string"',
            b'{"enable": "not_a_bool"}',
            b'{"pad":"' + (b"A" * 2100) + b'"}',
        ):
            st_400, _, _ = _raw_http("POST", "/hdr", auth_hdrs, bad_payload)
            assert st_400 == 400, f"Malformed/oversized payload did not return 400: {st_400}"

        # POST /prefs security + persistence + auto_enable_hdr toggle verification
        st_pr_evil, _, _ = _raw_http(
            "POST",
            "/prefs",
            {"Origin": "https://evil.example", "X-Netflix-4K-Companion": "v3", "Content-Type": "application/json"},
            b'{"auto_enable_hdr":false}',
        )
        assert st_pr_evil == 403, f"Evil Origin on POST /prefs was not blocked: {st_pr_evil}"
        st_pr_nohdr, _, _ = _raw_http(
            "POST",
            "/prefs",
            {"Origin": "https://www.netflix.com", "Content-Type": "application/json"},
            b'{"auto_enable_hdr":false}',
        )
        assert st_pr_nohdr == 403, f"Missing custom header on POST /prefs was not blocked: {st_pr_nohdr}"
        st_pr_badjson, _, _ = _raw_http("POST", "/prefs", auth_hdrs, b"{bad_json")
        assert st_pr_badjson == 400, f"Malformed JSON on POST /prefs did not return 400: {st_pr_badjson}"

        yt_hdrs = {
            "Origin": "https://www.youtube.com",
            "X-Netflix-4K-Companion": "v3",
            "Content-Type": "application/json",
        }
        st_pr_on, _, raw_pr_on = _raw_http(
            "POST", "/prefs", yt_hdrs, b'{"auto_enable_hdr":true,"auto_restore_sdr":true}'
        )
        obj_pr_on = json.loads(raw_pr_on.decode("utf-8"))
        assert (
            st_pr_on == 200
            and obj_pr_on.get("ok") is True
            and obj_pr_on["prefs"]["auto_enable_hdr"] is True
            and obj_pr_on["hdr_lease"]["auto_enable_hdr"] is True
            and companion.load_companion_prefs()["auto_enable_hdr"] is True
        ), f"POST /prefs enable auto_enable_hdr failed: {st_pr_on} {obj_pr_on}"

        st_pr_off, _, raw_pr_off = _raw_http("POST", "/prefs", auth_hdrs, b'{"auto_enable_hdr":false}')
        obj_pr_off = json.loads(raw_pr_off.decode("utf-8"))
        assert (
            st_pr_off == 200
            and obj_pr_off.get("ok") is True
            and obj_pr_off["prefs"]["auto_enable_hdr"] is False
            and obj_pr_off["hdr_lease"]["auto_enable_hdr"] is False
            and companion.load_companion_prefs()["auto_enable_hdr"] is False
        ), f"POST /prefs disable auto_enable_hdr failed: {st_pr_off} {obj_pr_off}"

        # Local visual installer hub (`GET /install`) & single-browser launcher checks
        st_inst, hdr_inst, raw_inst = _raw_http("GET", "/install?browser=chrome", {})
        inst_html = raw_inst.decode("utf-8", errors="replace")
        assert (
            st_inst == 200
            and "text/html" in (hdr_inst.get("content-type") or "")
            and hdr_inst.get("x-frame-options") == "DENY"
            and "default-src 'none'" in (hdr_inst.get("content-security-policy") or "")
            and 'data-browser-hint="chrome"' in inst_html
            and "permGuideCard" in inst_html
            and "允许运行用户脚本" in inst_html
            and "chrome://extensions/?id=dhdgffkkebhmkfjojejmpbldmpobfkfo" in inst_html
            and "data-nf4k-streaming-active" in inst_html
            and "Netflix_Win10_4K_HDR_Fix.user.js" in inst_html
            and "Streaming_HDR_Assistant.user.js" in inst_html
            and "triggerInstall(" in inst_html
        ), f"GET /install?browser=chrome failed: {st_inst} {hdr_inst}"
        st_inst_head, hdr_inst_head, raw_inst_head = _raw_http("HEAD", "/install?browser=chrome", {})
        assert (
            st_inst_head == 200
            and raw_inst_head == b""
            and int(hdr_inst_head.get("content-length") or "0") == len(raw_inst)
        ), f"HEAD /install failed: {st_inst_head} {hdr_inst_head}"
        st_inst_rebind, _, _ = _raw_http("GET", "/install", {"Host": f"rebind.attacker.com:{port}"})
        assert st_inst_rebind == 403, f"DNS-rebinding Host on /install was not blocked: {st_inst_rebind}"
        for bad_inst_orig in ("https://evil.example", "https://www.netflix.com"):
            st_inst_xo, _, _ = _raw_http("GET", "/install", {"Origin": bad_inst_orig})
            assert st_inst_xo == 403, f"Cross-origin /install from {bad_inst_orig} was not blocked: {st_inst_xo}"

        spawned_cmds: list[list[str]] = []
        orig_disc_fn = companion.discover_userscript_browsers
        orig_popen_fn = companion.subprocess.Popen
        try:
            companion.discover_userscript_browsers = lambda: {
                "installed": [
                    {"id": "edge", "name": "Microsoft Edge", "exe": r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe", "scripts": list(companion.SERVABLE_USERSCRIPTS), "has_userscript_ext": True},
                    {"id": "chrome", "name": "Google Chrome", "exe": r"C:\Program Files\Google\Chrome\Application\chrome.exe", "scripts": ["Streaming_HDR_Assistant.user.js"], "has_userscript_ext": False},
                    {"id": "firefox", "name": "Mozilla Firefox", "exe": r"C:\Program Files\Mozilla Firefox\firefox.exe", "scripts": ["Streaming_HDR_Assistant.user.js"], "has_userscript_ext": True},
                ],
                "targets": [],
                "skipped_no_tampermonkey": [],
            }
            companion.subprocess.Popen = lambda argv, **kw: (spawned_cmds.append(list(argv)), None)[1]
            res_single_chrome = companion.open_userscript_installer_for_browser("chrome", port=port)
            assert (
                res_single_chrome.get("ok") is True
                and len(res_single_chrome["launched"]) == 1
                and len(spawned_cmds) == 1
                and spawned_cmds[0][1] == f"http://127.0.0.1:{port}/install?browser=chrome"
            ), f"Single-browser launcher must open ONLY Chrome onto /install: {res_single_chrome} {spawned_cmds}"
            spawned_cmds.clear()
            res_default_edge = companion.open_userscript_install_tabs_detailed(port=port)
            assert (
                res_default_edge.get("ok") is True
                and len(res_default_edge["launched"]) == 1
                and len(spawned_cmds) == 1
                and spawned_cmds[0][1] == f"http://127.0.0.1:{port}/install?browser=edge"
            ), f"Default launcher must open ONLY Edge (never all 3 browsers at once!): {res_default_edge} {spawned_cmds}"
        finally:
            companion.discover_userscript_browsers = orig_disc_fn
            companion.subprocess.Popen = orig_popen_fn

        # Path traversal & cross-origin `/userscripts/` protection
        for trav_path in (
            "/userscripts/..",
            "/userscripts/../netflix_4k_ctl.py",
            "/userscripts/../../Windows/win.ini",
            "/userscripts/not_whitelisted.user.js",
        ):
            st_tr, _, _ = _raw_http("GET", trav_path, {})
            assert st_tr == 404, f"Traversal path {trav_path!r} did not return 404: {st_tr}"

        for us_name in companion.SERVABLE_USERSCRIPTS:
            st_ok_us, _, raw_us = _raw_http("GET", f"/userscripts/{us_name}", {})
            assert st_ok_us == 200 and b"==UserScript==" in raw_us
            st_dl_us, hdr_dl_us, raw_dl_us = _raw_http("GET", f"/userscripts/{us_name}?download=1", {})
            assert (
                st_dl_us == 200
                and raw_dl_us == raw_us
                and f'attachment; filename="{us_name}"' in (hdr_dl_us.get("content-disposition") or "")
            ), f"Attachment download failed for {us_name}: {st_dl_us} {hdr_dl_us}"
            st_self_us, _, _ = _raw_http("GET", f"/userscripts/{us_name}", {"Origin": f"http://127.0.0.1:{port}"})
            assert st_self_us == 200, f"Same-origin /install fetch for {us_name} failed: {st_self_us}"
            st_head_us, hdr_head_us, raw_head_us = _raw_http("HEAD", f"/userscripts/{us_name}", {})
            assert st_head_us == 200 and raw_head_us == b"" and int(hdr_head_us.get("content-length") or "0") == len(raw_us)
            for ext_orig in (
                "chrome-extension://dhdgffkkebhmkfjojejmpbldmpobfkfo",
                "extension://iikmkjmpaadaobahmlepeloendndfphd",
                "moz-extension://12345678-1234-1234-1234-123456789abc",
            ):
                st_opt_ext, hdr_opt_ext, _ = _raw_http(
                    "OPTIONS",
                    f"/userscripts/{us_name}",
                    {
                        "Origin": ext_orig,
                        "Access-Control-Request-Method": "GET",
                        "Access-Control-Request-Private-Network": "true",
                    },
                )
                assert (
                    st_opt_ext == 204
                    and hdr_opt_ext.get("access-control-allow-origin") == ext_orig
                    and hdr_opt_ext.get("access-control-allow-private-network") == "true"
                ), f"Extension OPTIONS failed for {ext_orig}: {st_opt_ext} {hdr_opt_ext}"
                st_ext_us, hdr_ext_us, _ = _raw_http("GET", f"/userscripts/{us_name}", {"Origin": ext_orig})
                assert (
                    st_ext_us == 200
                    and hdr_ext_us.get("access-control-allow-origin") == ext_orig
                    and hdr_ext_us.get("access-control-allow-private-network") == "true"
                ), f"Extension GET failed for {ext_orig}: {st_ext_us} {hdr_ext_us}"
            st_xorig_opt, _, _ = _raw_http(
                "OPTIONS",
                f"/userscripts/{us_name}",
                {"Origin": "https://www.netflix.com", "Access-Control-Request-Method": "GET"},
            )
            assert st_xorig_opt == 403
            st_xorig_us, _, _ = _raw_http("GET", f"/userscripts/{us_name}", {"Origin": "https://www.netflix.com"})
            assert st_xorig_us == 403

        # Phase B: 24-Thread Concurrent Barrier Burst (mixed security fuzz + concurrent /hdr/lease mutations)
        num_threads = 24
        rounds_per_thread = 8
        barrier = threading.Barrier(num_threads)
        thread_errors: list[str] = []
        err_lock = threading.Lock()
        completed_ops = [0]
        origins_list = sorted(companion.ALLOWED_STREAMING_ORIGINS)

        def _stress_worker(tid: int) -> None:
            try:
                barrier.wait(timeout=5.0)
                orig = origins_list[tid % len(origins_list)]
                sid = f"web:stress:t{tid}"
                w_hdrs = {
                    "Origin": orig,
                    "X-Netflix-4K-Companion": "v3",
                    "Content-Type": "application/json",
                }
                for r in range(rounds_per_thread):
                    kind = (tid + r) % 9
                    if kind == 0:
                        st, _, _ = _raw_http(
                            "POST",
                            "/hdr/lease",
                            w_hdrs,
                            json.dumps({"action": "acquire", "session_id": sid, "platform": "netflix"}).encode(),
                        )
                        assert st == 200
                    elif kind == 1:
                        st, _, _ = _raw_http(
                            "POST",
                            "/hdr/lease",
                            w_hdrs,
                            json.dumps({"action": "heartbeat", "session_id": sid, "platform": "youtube", "content_range": "hdr", "active": True}).encode(),
                        )
                        assert st == 200
                    elif kind == 2:
                        st, _, _ = _raw_http(
                            "POST",
                            "/hdr/lease",
                            w_hdrs,
                            json.dumps({"action": "release", "session_id": sid, "reason": "stress_nav"}).encode(),
                        )
                        assert st == 200
                    elif kind == 3:
                        st, _, _ = _raw_http(
                            "POST",
                            "/hdr/lease",
                            w_hdrs,
                            json.dumps({"action": "sdr_override", "session_id": sid, "platform": "tencent"}).encode(),
                        )
                        assert st == 200
                    elif kind == 4:
                        st, _, _ = _raw_http(
                            "OPTIONS",
                            "/hdr/lease",
                            {"Origin": orig, "Access-Control-Request-Method": "POST", "Access-Control-Request-Private-Network": "true"},
                        )
                        assert st == 204
                    elif kind == 5:
                        st, _, _ = _raw_http(
                            "POST",
                            "/hdr",
                            {"Origin": "https://evil.fuzz.invalid", "X-Netflix-4K-Companion": "v3"},
                            b'{"enable":true}',
                        )
                        assert st == 403
                    elif kind == 6:
                        st, _, _ = _raw_http(
                            "GET",
                            "/status",
                            {"Host": f"dns-rebind.evil:{port}", "Origin": orig, "X-Netflix-4K-Companion": "v3"},
                        )
                        assert st == 403
                    elif kind == 7:
                        st, _, _ = _raw_http("POST", "/hdr/lease", w_hdrs, b"{corrupt_json_fuzz")
                        assert st == 400
                    else:
                        st, _, _ = _raw_http("GET", "/userscripts/../toggle_virtual_displays.py", {})
                        assert st == 404
                    with err_lock:
                        completed_ops[0] += 1
            except Exception as exc:
                with err_lock:
                    thread_errors.append(f"Thread-{tid}: {exc}")

        workers = [threading.Thread(target=_stress_worker, args=(i,), daemon=True) for i in range(num_threads)]
        for w in workers:
            w.start()
        for w in workers:
            w.join(timeout=8.0)
            assert not w.is_alive(), "Deadlock detected: HTTP stress worker thread failed to join within 8s"

        assert not thread_errors, "Concurrent HTTP worker errors:\n  " + "\n  ".join(thread_errors[:10])
        assert not server_exceptions, "Unhandled server exceptions:\n  " + "\n  ".join(server_exceptions[:5])

        # Wait up to 250ms for the final daemon request thread `finally: self._conn_sem.release()` to complete
        deadline_sem = time.perf_counter() + 0.25
        while getattr(srv._conn_sem, "_value", -1) != 16 and time.perf_counter() < deadline_sem:
            time.sleep(0.005)
        sem_val = getattr(srv._conn_sem, "_value", None)
        assert sem_val == 16, f"Expected BoundedSemaphore restored cleanly to 16, got {sem_val}"
    finally:
        srv.shutdown()
        srv.server_close()
        companion._prefs_file_path = orig_prefs_path_fn
        shutil.rmtree(tmp_prefs_dir, ignore_errors=True)

    dt_ms = (time.perf_counter() - t0) * 1000.0
    print(
        f"  [PASS] 24 concurrent threads ({completed_ops[0]} fuzz/PNA/lease ops): "
        f"0 server exceptions, 0 deadlocks, _conn_sem == 16 ({dt_ms:.0f} ms)."
    )
    return {"threads": 24, "total_ops": completed_ops[0], "conn_sem_after": 16, "elapsed_ms": round(dt_ms, 2)}


# ---------------------------------------------------------------------------
# Gate 5 — Exhaustive `HdrLeaseManager` State-Machine Matrix
# ---------------------------------------------------------------------------
def gate_05_exhaustive_hdr_lease_state_machine() -> dict:
    t0 = time.perf_counter()
    print(f"[Gate  5/{TOTAL_GATES}] Running Exhaustive HdrLeaseManager & Desktop Autopilot 9-Scenario Matrix...")

    tmp_dir = tempfile.mkdtemp(prefix="nf4k_prefs_gate5_")
    orig_prefs_path_fn = companion._prefs_file_path
    orig_companion_hdr_setter = companion.set_windows_hdr_state
    companion._prefs_file_path = lambda: os.path.join(tmp_dir, "companion_prefs.json")
    buf_out = io.StringIO()
    orig_stdout = sys.stdout
    try:
        mock_hdr = [False]
        transitions: list[tuple[str, bool]] = []

        def _setter(enable=None, toggle=False):
            if toggle or enable is None:
                mock_hdr[0] = not mock_hdr[0]
            else:
                mock_hdr[0] = bool(enable)
            transitions.append(("setter", mock_hdr[0]))
            return {"ok": True, "changed": True, "hdr_enabled": mock_hdr[0]}

        companion.set_windows_hdr_state = _setter

        lm = companion.HdrLeaseManager(
            hdr_setter=_setter,
            grace_sec=18.0,
            prewatch_ttl_sec=90.0,
            heartbeat_ttl_sec=22.0,
            sdr_override_grace_sec=3.5,
        )
        lm.update_pref("auto_restore_sdr", True)

        sys.stdout = buf_out  # Silence `[HDR-Lease] Auto-restored...` logs during deterministic matrix

        # 1) Pre-watch 90s warmup hold -> expires after 90s + 18s grace
        mock_hdr[0] = True
        lm.acquire("web:nf:pre", platform="netflix", pre_watch=True, now_mono=100.0)
        assert lm.tick(current_hdr_enabled=True, now_mono=189.5) is None and mock_hdr[0] is True
        assert lm.snapshot(now_mono=189.5)["session_count"] == 1
        assert lm.tick(current_hdr_enabled=True, now_mono=190.5) is None  # expires session & arms 18s grace
        assert lm.snapshot(now_mono=190.5)["session_count"] == 0
        assert lm.tick(current_hdr_enabled=True, now_mono=208.0) is None and mock_hdr[0] is True
        assert lm.tick(current_hdr_enabled=True, now_mono=208.6) is not None and mock_hdr[0] is False

        # 2) Active watch 22s heartbeat TTL -> kept alive by <22s heartbeats, expires after >22s silence + 18s grace
        mock_hdr[0] = True
        lm.acquire("web:yt:watch", platform="youtube", pre_watch=False, now_mono=300.0)
        lm.heartbeat("web:yt:watch", platform="youtube", content_range="hdr", active=True, now_mono=320.0)
        assert lm.tick(current_hdr_enabled=True, now_mono=341.5) is None and mock_hdr[0] is True
        assert lm.tick(current_hdr_enabled=True, now_mono=342.5) is None  # >22s since 320.0 -> arms 18s grace
        assert lm.tick(current_hdr_enabled=True, now_mono=360.6) is not None and mock_hdr[0] is False

        # 3) Episode-transition `release` + re-`heartbeat` within 18s grace -> 0 false SDR drop!
        transitions.clear()
        mock_hdr[0] = True
        lm.acquire("web:nf:ep1", platform="netflix", pre_watch=False, now_mono=500.0)
        lm.release("web:nf:ep1", reason="leave_watch", now_mono=510.0)
        assert lm.snapshot(now_mono=510.0)["grace_remaining_sec"] == 18.0
        assert lm.tick(current_hdr_enabled=True, now_mono=525.0) is None and mock_hdr[0] is True
        # Next episode starts at 526.0 (within 18s grace!) -> cancels grace deadline
        lm.heartbeat("web:nf:ep2", platform="netflix", content_range="hdr", active=True, now_mono=526.0)
        assert lm.snapshot(now_mono=526.0)["grace_remaining_sec"] is None
        assert lm.tick(current_hdr_enabled=True, now_mono=535.0) is None and mock_hdr[0] is True
        assert len(transitions) == 0, f"Expected 0 SDR drops during episode transition, got {transitions}"
        lm.clear_all()

        # 4) `sdr_override` 3.5s fast restore
        mock_hdr[0] = True
        lm.acquire("web:bili:hdr", platform="bilibili", pre_watch=False, now_mono=600.0)
        lm.sdr_override("web:bili:hdr", platform="tencent_video", now_mono=605.0)
        assert lm.snapshot(now_mono=605.0)["grace_remaining_sec"] == 3.5
        assert lm.tick(current_hdr_enabled=True, now_mono=608.0) is None and mock_hdr[0] is True
        assert lm.tick(current_hdr_enabled=True, now_mono=608.6) is not None and mock_hdr[0] is False

        # 5) `manual_tray` -> web session takeover -> exit restore
        mock_hdr[0] = True
        lm.acquire("manual_tray", platform="manual_tray", pre_watch=True, now_mono=700.0)
        lm.heartbeat("web:nf:movie", platform="netflix", content_range="hdr", active=True, now_mono=703.0)
        assert lm.snapshot(now_mono=703.0)["session_count"] == 1, "manual_tray placeholder must evict immediately on web takeover"
        assert lm.tick(current_hdr_enabled=True, now_mono=704.0) is None and mock_hdr[0] is True
        assert lm.snapshot(now_mono=704.0)["session_count"] == 1
        lm.release("web:nf:movie", reason="leave_watch", now_mono=715.0)
        assert lm.snapshot(now_mono=715.0)["session_count"] == 0
        assert lm.tick(current_hdr_enabled=True, now_mono=733.5) is not None and mock_hdr[0] is False

        # 6) Desktop player PID liveness (survives >90s without heartbeat) & 2.5s post-exit restore
        mock_hdr[0] = True
        lm.acquire("app:pid:91234", platform="PotPlayerMini64.exe", pid=91234, now_mono=800.0)
        assert lm.tick(current_hdr_enabled=True, live_pids={91234, 4}, now_mono=1200.0) is None and mock_hdr[0] is True
        assert lm.tick(current_hdr_enabled=True, live_pids={4}, now_mono=1202.0) is None  # PID gone -> arms 2.5s grace
        assert lm.snapshot(now_mono=1202.0)["grace_remaining_sec"] == 2.5
        assert lm.tick(current_hdr_enabled=True, live_pids={4}, now_mono=1204.0) is None and mock_hdr[0] is True
        assert lm.tick(current_hdr_enabled=True, live_pids={4}, now_mono=1204.6) is not None and mock_hdr[0] is False

        # 7) Manual OS `Win+Alt+B` non-interference
        transitions.clear()
        mock_hdr[0] = True
        assert lm.snapshot(now_mono=1500.0)["active"] is False
        assert lm.tick(current_hdr_enabled=True, live_pids={4}, now_mono=1600.0) is None
        assert mock_hdr[0] is True and len(transitions) == 0

        # 8) `auto_restore_sdr=False` preference toggle
        lm.update_pref("auto_restore_sdr", False)
        assert lm.get_prefs()["auto_restore_sdr"] is False
        mock_hdr[0] = True
        lm.acquire("web:yt:no_restore", platform="youtube", pre_watch=False, now_mono=1700.0)
        lm.release("web:yt:no_restore", reason="exit", now_mono=1705.0)
        assert lm.tick(current_hdr_enabled=True, now_mono=1750.0) is None and mock_hdr[0] is True
        lm.update_pref("auto_restore_sdr", True)
        res_re = lm.tick(current_hdr_enabled=True, now_mono=1751.0)
        if res_re is None:
            res_re = lm.tick(current_hdr_enabled=True, now_mono=1770.0)
        assert res_re is not None and mock_hdr[0] is False

        # 9) DesktopMediaWatcher: default `auto_enable_hdr=False` never auto-switches HDR on SDR screen (prompts only),
        #    while opt-in `auto_enable_hdr=True` performs single-fire HDR auto-enable + manual override respect + close auto-restore
        lm_fresh = companion.HdrLeaseManager(hdr_setter=_setter)
        assert lm_fresh.get_prefs().get("auto_enable_hdr") is False, "Fresh HdrLeaseManager must default auto_enable_hdr to False"
        watcher_def = companion.DesktopMediaWatcher(lm_fresh, hdr_setter=_setter)
        watcher_def._collect_visible_titles_for_pids = (
            lambda pids: {77700: "Dune.Part.Two.2024.2160p.HDR10.HEVC.mkv - mpv"} if 77700 in pids else {}
        )
        def_balloons: list[tuple[str, str]] = []
        mock_hdr[0] = False
        transitions.clear()
        watcher_def.poll([(77700, "mpv.exe")], current_hdr_enabled=False, notify_cb=lambda t, b: def_balloons.append((t, b)))
        assert mock_hdr[0] is False and len(transitions) == 0, "Default auto_enable_hdr=False MUST NOT auto-switch SDR screen to HDR"
        assert len(def_balloons) == 1, "Default auto_enable_hdr=False should emit 1 non-intrusive HDR prompt notification"

        lm.clear_all()
        lm.update_pref("auto_enable_hdr", True)
        lm.update_pref("auto_restore_sdr", True)
        assert lm.get_prefs().get("auto_enable_hdr") is True

        watcher = companion.DesktopMediaWatcher(lm)
        if hasattr(watcher, "_hdr_setter"):
            watcher._hdr_setter = _setter
        watcher._collect_visible_titles_for_pids = (
            lambda pids: {77701: "Oppenheimer.2023.2160p.UHD.BluRay.HDR10.HEVC.mkv - mpv"}
            if 77701 in pids
            else {}
        )
        balloons: list[tuple[str, str]] = []
        mock_hdr[0] = False
        transitions.clear()

        # Poll #1 on SDR desktop with local HDR10 movie -> Autopilot turns ON HDR & binds PID 77701 lease!
        st_auto1 = watcher.poll([(77701, "mpv.exe")], current_hdr_enabled=False, notify_cb=lambda t, b: balloons.append((t, b)))
        assert st_auto1["is_hdr_media"] is True and st_auto1["hdr_format"] == "HDR10"
        assert mock_hdr[0] is True, "DesktopMediaWatcher Autopilot did not auto-enable HDR10 for local HDR movie"
        assert lm.snapshot()["active"] is True and lm.snapshot()["session_count"] == 1
        assert len(transitions) == 1 and len(balloons) == 1

        # If user manually switches display back to SDR mid-movie, Autopilot MUST NOT fight them on Poll #2 (single-fire!)
        mock_hdr[0] = False
        watcher.poll([(77701, "mpv.exe")], current_hdr_enabled=False, notify_cb=lambda t, b: balloons.append((t, b)))
        assert mock_hdr[0] is False and len(transitions) == 1, "DesktopMediaWatcher Autopilot must fire at most once per (pid, media)"

        # When movie ends and player PID 77701 exits -> restores SDR after 2.5s player_closed grace!
        mock_hdr[0] = True
        t_close = time.monotonic()
        watcher.poll([], current_hdr_enabled=True)
        assert lm.tick(current_hdr_enabled=True, live_pids={4}, now_mono=t_close + 0.5) is None
        assert lm.tick(current_hdr_enabled=True, live_pids={4}, now_mono=t_close + 3.5) is not None
        assert mock_hdr[0] is False and lm.snapshot()["active"] is False

        # 10) Desktop streaming clients (Bilibili / Quark / Tencent Video): Chinese HDR badge recognition vs `臻彩MAX` 10-bit SDR
        lm_dc = companion.HdrLeaseManager(hdr_setter=_setter)
        watcher_dc = companion.DesktopMediaWatcher(lm_dc, hdr_setter=_setter)
        dc_balloons: list[tuple[str, str]] = []
        watcher_dc._collect_visible_titles_for_pids = lambda pids: {
            p: t
            for p, t in (
                (88001, "流浪地球2 4K 杜比视界 - 夸克网盘"),
                (88002, "影视飓风 真彩HDR 样片 - 哔哩哔哩"),
                (88003, "繁花 臻彩MAX 4K - 腾讯视频"),
            )
            if p in pids
        }
        st_q = watcher_dc.poll(
            [(88001, "quark.exe")],
            current_hdr_enabled=False,
            notify_cb=lambda t, b: dc_balloons.append((t, b)),
        )
        assert st_q["is_hdr_media"] is True and st_q["hdr_format"] == "Dolby Vision" and len(dc_balloons) == 1
        st_b = watcher_dc.poll(
            [(88002, "哔哩哔哩.exe")],
            current_hdr_enabled=False,
            notify_cb=lambda t, b: dc_balloons.append((t, b)),
        )
        assert st_b["is_hdr_media"] is True and st_b["hdr_format"] == "HDR10" and len(dc_balloons) == 2
        st_qq_sdr = watcher_dc.poll(
            [(88003, "qqlive.exe")],
            current_hdr_enabled=False,
            notify_cb=lambda t, b: dc_balloons.append((t, b)),
        )
        assert (
            st_qq_sdr["is_hdr_media"] is False
            and st_qq_sdr["hdr_format"] == "SDR"
            and st_qq_sdr["active_client_pid"] == 88003
            and len(dc_balloons) == 2
        ), f"Tencent 臻彩MAX (10-bit SDR) must never be misclassified as HDR: {st_qq_sdr}"

        # 11) Desktop client Close-to-System-Tray (`×` -> SW_HIDE, 0 visible windows while tray PID stays alive!)
        #     vs Taskbar-Minimize (`SW_MINIMIZE`, IsWindowVisible == True)
        mock_hdr[0] = True
        t_tray_base = time.monotonic()
        lm_dc.acquire("app:pid:88100", platform="quark.exe", pid=88100, now_mono=t_tray_base)
        # Taskbar-minimized or normal visible window -> IsWindowVisible remains True -> HDR stays ON
        watcher_dc._collect_visible_titles_for_pids = lambda pids: {88100: "夸克网盘"} if 88100 in pids else {}
        watcher_dc.poll([(88100, "quark.exe")], current_hdr_enabled=True)
        assert lm_dc.tick(current_hdr_enabled=True, live_pids={88100, 4}, now_mono=t_tray_base + 120.0) is None
        assert mock_hdr[0] is True and lm_dc.snapshot()["session_count"] == 1
        # User clicks `×` -> Quark hides window to System Tray (`titles == {}` while PID 88100 stays alive!)
        watcher_dc._collect_visible_titles_for_pids = lambda pids: {}
        watcher_dc.poll([(88100, "quark.exe")], current_hdr_enabled=True)
        snap_closed = lm_dc.snapshot()
        assert (
            snap_closed["session_count"] == 0
            and snap_closed["grace_reason"] == "desktop_client_window_closed"
            and snap_closed["grace_remaining_sec"] is not None
            and snap_closed["grace_remaining_sec"] <= 2.5
        ), f"Close-to-tray must immediately release desktop client lease with 2.5s grace: {snap_closed}"
        assert lm_dc.tick(current_hdr_enabled=True, live_pids={88100, 4}, now_mono=time.monotonic() + 3.0) is not None
        assert mock_hdr[0] is False and lm_dc.snapshot()["active"] is False

        # 12) Active bound `qqlive.exe` HDR lease is never cancelled by `sdr_override`, whereas orphaned lease (`session_count == 0`) is cleaned up
        mock_hdr[0] = True
        lm_dc.acquire("app:pid:88200", platform="qqlive.exe", pid=88200)
        watcher_dc._collect_visible_titles_for_pids = lambda pids: {88200: "腾讯视频"} if 88200 in pids else {}
        watcher_dc.poll([(88200, "qqlive.exe")], current_hdr_enabled=True)
        assert lm_dc.snapshot()["session_count"] == 1 and lm_dc.snapshot()["grace_remaining_sec"] is None
    finally:
        sys.stdout = orig_stdout
        companion.set_windows_hdr_state = orig_companion_hdr_setter
        companion._prefs_file_path = orig_prefs_path_fn
        shutil.rmtree(tmp_dir, ignore_errors=True)

    dt_ms = (time.perf_counter() - t0) * 1000.0
    print(f"  [PASS] All 12 HdrLeaseManager, Desktop Client & Autopilot scenarios verified deterministically ({dt_ms:.1f} ms).")
    return {"scenarios_verified": 12, "elapsed_ms": round(dt_ms, 2)}


# ---------------------------------------------------------------------------
# Gate 6 — Binary Media Container HDR Sniffer Corpus & `< 2 ms/file` Latency Benchmark
# ---------------------------------------------------------------------------
def _pack_mp4_box(btype: bytes, payload: bytes, largesize: bool = False) -> bytes:
    if largesize:
        return struct.pack(">I4sQ", 1, btype, 16 + len(payload)) + payload
    return struct.pack(">I4s", 8 + len(payload), btype) + payload


def _build_mp4_moov(sample_fourcc: bytes, child_boxes: bytes) -> bytes:
    sample_entry = _pack_mp4_box(sample_fourcc, (b"\x00" * 78) + child_boxes)
    stsd = _pack_mp4_box(b"stsd", struct.pack(">II", 0, 1) + sample_entry)
    stbl = _pack_mp4_box(b"stbl", stsd)
    minf = _pack_mp4_box(b"minf", stbl)
    mdia = _pack_mp4_box(b"mdia", minf)
    trak = _pack_mp4_box(b"trak", mdia)
    return _pack_mp4_box(b"moov", trak)


def _build_mkv_ebml(transfer_val: int, extra_track_bytes: bytes = b"") -> bytes:
    colour = b"\x55\xB0\x84\x55\xBA\x81" + bytes([transfer_val])
    video = b"\xE0" + bytes([0x80 | len(colour)]) + colour
    track_body = video + extra_track_bytes
    track_entry = b"\xAE" + bytes([0x80 | len(track_body)]) + track_body
    tracks = b"\x16\x54\xAE\x6B" + bytes([0x80 | len(track_entry)]) + track_entry
    segment = b"\x18\x53\x80\x67" + bytes([0x80 | len(tracks)]) + tracks
    ebml_hdr = b"\x1A\x45\xDF\xA3\x84\x42\x86\x81\x01"
    return ebml_hdr + segment


def gate_06_media_container_sniffer_corpus_and_bench() -> dict:
    t0 = time.perf_counter()
    print(f"[Gate  6/{TOTAL_GATES}] Running Binary Media Container HDR Sniffer Corpus & <2 ms/file Benchmark...")

    tmp_dir = tempfile.mkdtemp(prefix="nf4k_sniffer_corpus_")
    try:
        ftyp = struct.pack(">I4s4sI", 16, b"ftyp", b"mp42", 0)
        colr_pq = _pack_mp4_box(b"colr", struct.pack(">4sHHH", b"nclx", 9, 16, 9))
        colr_hlg = _pack_mp4_box(b"colr", struct.pack(">4sHHH", b"nclx", 9, 18, 9))
        colr_sdr = _pack_mp4_box(b"colr", struct.pack(">4sHHH", b"nclx", 1, 1, 1))
        dvcc_box = _pack_mp4_box(b"dvcC", b"\x01\x00\x10\x05" + (b"\x00" * 20))
        # vpcC fullbox: version/flags(4B) + profile(1B) + level(1B) + bitDepth(1B) + primaries=9(1B) + transfer=16(1B) + matrix=9(1B) + initLen(2B)
        vpcc_hdr = _pack_mp4_box(b"vpcC", struct.pack(">BBBBBBBBBBH", 1, 0, 0, 0, 2, 51, 0xA2, 9, 16, 9, 0))

        corpus_specs = [
            ("head_pq.mp4", ftyp + _build_mp4_moov(b"hev1", colr_pq), True, "HDR10", "mp4_box"),
            ("head_hlg.mp4", ftyp + _build_mp4_moov(b"hev1", colr_hlg), True, "HLG", "mp4_box"),
            ("head_sdr.mp4", ftyp + _build_mp4_moov(b"avc1", colr_sdr), False, "SDR", "mp4_box"),
            (
                "tail_largesize64_pq.mp4",
                ftyp + _pack_mp4_box(b"mdat", b"\x00" * 310000, largesize=True) + _build_mp4_moov(b"hvc1", colr_pq),
                True,
                "HDR10",
                "mp4_box",
            ),
            ("dovi_dvhe.mp4", ftyp + _build_mp4_moov(b"dvhe", dvcc_box), True, "Dolby Vision", "mp4_box"),
            ("vp9_vpcc_hdr.mp4", ftyp + _build_mp4_moov(b"vp09", vpcc_hdr), True, "HDR10", "mp4_box"),
            ("ebml_pq.mkv", _build_mkv_ebml(16), True, "HDR10", "mkv_ebml"),
            ("ebml_hlg.mkv", _build_mkv_ebml(18), True, "HLG", "mkv_ebml"),
            ("ebml_sdr.mkv", _build_mkv_ebml(1), False, "SDR", "mkv_ebml"),
            ("ebml_dovi.mkv", _build_mkv_ebml(16, extra_track_bytes=b"\x63\xA2\x88dvcC\x01\x00\x08\x00"), True, "Dolby Vision", "mkv_ebml"),
        ]

        valid_paths: list[str] = []
        for fname, raw_bytes, exp_hdr, exp_fmt, exp_src in corpus_specs:
            fpath = os.path.join(tmp_dir, fname)
            with open(fpath, "wb") as fh:
                fh.write(raw_bytes)
            res = companion.sniff_media_file_hdr_info(fpath)
            assert (
                res["is_hdr"] is exp_hdr and res["format"] == exp_fmt and res["source"] == exp_src
            ), f"{fname} mismatch: got {res}, expected {(exp_hdr, exp_fmt, exp_src)}"
            valid_paths.append(fpath)

        # Malformed / truncated / corrupt-box inputs -> 0 uncaught exceptions!
        malformed_specs = [
            ("empty_0b.mp4", b""),
            ("trunc_3b.mkv", b"\x1A\x45\xDF"),
            ("corrupt_zero_sz.mp4", ftyp + struct.pack(">I4s", 2, b"moov") + b"\xFF\xFF"),
            ("corrupt_largesize_eof.mp4", ftyp + struct.pack(">I4s", 1, b"mdat")),
            ("corrupt_overflow_sz.mp4", ftyp + struct.pack(">I4s", 0xFFFFFFFF, b"moov") + b"\x00" * 32),
            ("corrupt_ebml_vint.mkv", b"\x1A\x45\xDF\xA3\x00\xFF\x55\xB0\xFF\x55\xBA"),
        ]
        for mname, mbytes in malformed_specs:
            mpath = os.path.join(tmp_dir, mname)
            with open(mpath, "wb") as fh:
                fh.write(mbytes)
            mres = companion.sniff_media_file_hdr_info(mpath)
            assert isinstance(mres, dict) and mres["is_hdr"] is False

        # Benchmark `< 2.0 ms/file` across 15 passes over the 10-file valid corpus (150 file sniffs)
        total_sniffs = 0
        t_bench = time.perf_counter()
        for _ in range(15):
            for vp in valid_paths:
                companion.sniff_media_file_hdr_info(vp)
                total_sniffs += 1
        avg_ms_per_file = ((time.perf_counter() - t_bench) * 1000.0) / total_sniffs
        assert avg_ms_per_file < 2.0, f"Container HDR sniffer latency {avg_ms_per_file:.3f} ms/file exceeded 2.0 ms budget"
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    dt_ms = (time.perf_counter() - t0) * 1000.0
    print(
        f"  [PASS] 10 valid MP4/MKV HDR/DoVi/HLG/SDR containers + 6 malformed inputs OK | "
        f"avg={avg_ms_per_file:.3f} ms/file (<2.0 ms) ({dt_ms:.1f} ms)."
    )
    return {"corpus_files": 16, "avg_ms_per_file": round(avg_ms_per_file, 3), "elapsed_ms": round(dt_ms, 2)}


# ---------------------------------------------------------------------------
# Gate 7 — Win32 GDI/USER Handle Leak & Poll-Loop Micro-Benchmark Gate
# ---------------------------------------------------------------------------
def gate_07_win32_gdi_user_leak_and_poll_microbench() -> dict:
    t0 = time.perf_counter()
    print(f"[Gate  7/{TOTAL_GATES}] Running Win32 GDI/USER Handle Leak & Poll-Loop Micro-Benchmark Gate...")

    u32 = ctypes.WinDLL("user32", use_last_error=True)
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    u32.GetGuiResources.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    u32.GetGuiResources.restype = wintypes.DWORD
    u32.DestroyIcon.argtypes = [wintypes.HICON]
    u32.DestroyIcon.restype = wintypes.BOOL
    k32.GetCurrentProcess.argtypes = []
    k32.GetCurrentProcess.restype = wintypes.HANDLE

    h_proc = k32.GetCurrentProcess()
    badge_specs = [
        ((20, 118, 178), "4K", None),
        ((204, 122, 16), "HD", (64, 232, 128)),
        ((112, 68, 196), "HD", None),
        ((64, 82, 104), "4K", (242, 64, 64)),
    ]

    # Warmup Win32 thread GUI/GDI state before taking baseline handle counts
    for i in range(8):
        rgb, txt, dot = badge_specs[i % len(badge_specs)]
        hic = companion._create_badge_hicon(rgb, txt, accent_dot_rgb=dot)
        assert hic != 0, "Warmup _create_badge_hicon returned NULL"
        assert u32.DestroyIcon(wintypes.HICON(hic)), "Warmup DestroyIcon failed"

    gdi_before = int(u32.GetGuiResources(h_proc, 0))
    user_before = int(u32.GetGuiResources(h_proc, 1))

    for i in range(100):
        rgb, txt, dot = badge_specs[i % len(badge_specs)]
        hic = companion._create_badge_hicon(rgb, txt, accent_dot_rgb=dot)
        assert hic != 0, f"Cycle {i}: _create_badge_hicon returned NULL"
        assert u32.DestroyIcon(wintypes.HICON(hic)), f"Cycle {i}: DestroyIcon failed"

    gdi_after = int(u32.GetGuiResources(h_proc, 0))
    user_after = int(u32.GetGuiResources(h_proc, 1))
    gdi_delta = gdi_after - gdi_before
    user_delta = user_after - user_before
    assert gdi_delta == 0, f"Win32 GDI handle leak detected across 100 HICON cycles: delta={gdi_delta} ({gdi_before}->{gdi_after})"
    assert user_delta == 0, f"Win32 USER handle leak detected across 100 HICON cycles: delta={user_delta} ({user_before}->{user_after})"

    # Benchmark `classify_edge_cmdline` across 10,000 calls (< 60 ms budget)
    sample_cmdlines = (
        '"C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe" --type=renderer --renderer-client-id=14',
        '"C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe" --type=renderer --extension-process --renderer-client-id=5',
        '"C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe" --type=utility --utility-sub-type=media.mojom.MediaFoundationService',
        '"C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe" --type=gpu-process --gpu-preferences=UAAA',
        '"C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe" --disable-gpu-process-crash-limit --profile-directory=Default',
    )
    t_cls = time.perf_counter()
    for i in range(10000):
        companion.classify_edge_cmdline(sample_cmdlines[i % 5])
    classify_10k_ms = (time.perf_counter() - t_cls) * 1000.0
    assert classify_10k_ms < 60.0, f"10,000 classify_edge_cmdline calls took {classify_10k_ms:.2f} ms (budget < 60 ms)"

    # Benchmark `DesktopMediaWatcher.poll([])` idle path (< 1.0 ms budget)
    watcher = companion.DesktopMediaWatcher(companion.HdrLeaseManager())
    watcher.poll([], current_hdr_enabled=False)  # warmup
    t_poll = time.perf_counter()
    for _ in range(200):
        watcher.poll([], current_hdr_enabled=False)
    idle_poll_ms = ((time.perf_counter() - t_poll) * 1000.0) / 200.0
    assert idle_poll_ms < 1.0, f"DesktopMediaWatcher.poll([]) idle path took {idle_poll_ms:.4f} ms (budget < 1.0 ms)"

    dt_ms = (time.perf_counter() - t0) * 1000.0
    print(
        f"  [PASS] 100 HICON cycles: GDI_delta={gdi_delta}, USER_delta={user_delta} | "
        f"10k classify={classify_10k_ms:.2f} ms (<60 ms), idle poll([])={idle_poll_ms:.4f} ms (<1 ms) ({dt_ms:.1f} ms)."
    )
    return {
        "gdi_delta": gdi_delta,
        "user_delta": user_delta,
        "classify_10k_ms": round(classify_10k_ms, 2),
        "idle_poll_ms": round(idle_poll_ms, 4),
        "elapsed_ms": round(dt_ms, 2),
    }


# ---------------------------------------------------------------------------
# Gate 8 — Virtual Display 3-Layer `PCI\*` Hard-Lock & Negative `pnputil` Guard
# ---------------------------------------------------------------------------
def gate_08_virtual_display_pci_hardlock_and_pnputil_guard() -> dict:
    t0 = time.perf_counter()
    print(f"[Gate  8/{TOTAL_GATES}] Running Virtual Display 3-Layer PCI\\* Hard-Lock & Negative pnputil Guard...")

    buf_out = io.StringIO()
    orig_stdout = sys.stdout
    try:
        sys.stdout = buf_out
        rc = vdisp.run_self_test()
    finally:
        sys.stdout = orig_stdout
    assert rc == 0, f"toggle_virtual_displays.run_self_test() failed (rc={rc}):\n{buf_out.getvalue()}"

    # Exhaustive multi-vendor 3-Layer classifier assertions
    locked_cases = [
        ("PCI\\VEN_1002&DEV_7550\\6&111", "PCI", ["PCI\\VEN_1002"], "amdwddmg", "Discrete PCIe GPU", True, None, "HARD_PCI_BUS_LOCK"),
        ("PCI\\VEN_10DE&DEV_2684\\4&222", "PCI", ["PCI\\VEN_10DE"], "nvlddmkm", "Discrete PCIe GPU", False, None, "HARD_PCI_BUS_LOCK"),
        ("PCI\\VEN_8086&DEV_A780\\3&333", "PCI", ["PCI\\VEN_8086"], "igfxn", "Integrated PCIe GPU", False, None, "HARD_PCI_BUS_LOCK"),
        ("ACPI\\GPU0\\0", "ACPI", ["ACPI\\GPU0"], "acpigpu", "ACPI Display", False, None, "HARD_PHYSICAL_BUS_LOCK"),
        ("USB\\VID_17E9&PID_6000\\1", "USB", ["USB\\VID_17E9"], "dlusb", "USB Display", True, None, "HARD_PHYSICAL_BUS_LOCK"),
        ("DISPLAY\\MON0001\\4&555", "DISPLAY", ["MONITOR\\MON0001"], "monitor", "Physical Monitor", False, None, "HARD_PHYSICAL_BUS_LOCK"),
        ("ROOT\\BASICDISPLAY\\0000", "ROOT", ["ROOT\\BasicDisplay"], "BasicDisplay", "MS Basic Display", False, None, "WINDOWS_BASIC_DISPLAY_LOCK"),
        ("ROOT\\BASICRENDER\\0000", "ROOT", ["ROOT\\BasicRender"], "BasicRender", "MS Basic Render", False, None, "WINDOWS_BASIC_DISPLAY_LOCK"),
        ("VMBUS\\{DA0A7802}\\1", "VMBUS", ["VMBUS\\Video"], "HyperVideo", "Hyper-V Video", False, None, "VM_PRIMARY_DISPLAY_LOCK"),
        ("CUSTOM\\PHYS_OUT\\0", "CUSTOM", ["CUSTOM\\PHYS"], "custom", "Active Output", False, {"CUSTOM\\PHYS_OUT"}, "ACTIVE_PHYSICAL_MONITOR_LOCK"),
        ("ROOT\\MYSTERY_BUS\\0000", "ROOT", ["ROOT\\Unknown"], "UnknownSvc", "Unknown Adapter", False, None, "FAIL_CLOSED_UNKNOWN_DRIVER"),
    ]
    for inst_id, enum_nm, hw_ids, svc, desc, has_idd, phys_set, exp_reason in locked_cases:
        _, locked, reason = vdisp.classify_display_device_record(inst_id, enum_nm, hw_ids, svc, desc, has_idd, phys_set)
        assert locked is True and reason == exp_reason, f"{inst_id}: got {(locked, reason)}, expected (True, {exp_reason})"

    # Negative `_invoke_pnputil` guard: monkeypatch subprocess.run to prove it can NEVER be called for forbidden prefixes
    orig_subproc_run = vdisp.subprocess.run

    def _forbidden_subproc_spy(*_a, **_kw):
        raise AssertionError("CRITICAL: subprocess.run(pnputil.exe) MUST NEVER execute for protected bus prefixes!")

    vdisp.subprocess.run = _forbidden_subproc_spy
    try:
        for bad_id in (
            "PCI\\VEN_1002&DEV_7550\\0000",
            "pci\\ven_10de&dev_2684\\0000",
            "ACPI\\DISPLAY\\0000",
            "VMBUS\\VIDEO\\0000",
            "USB\\VID_17E9\\0000",
            "DISPLAY\\DEFAULT_MONITOR\\0000",
            "ROOT\\BASICDISPLAY\\0000",
            "ROOT\\BASICRENDER\\0000",
            "",
            "   ",
        ):
            caught = False
            try:
                vdisp._invoke_pnputil("/disable-device", bad_id)
            except RuntimeError as exc:
                caught = "SAFETY_LOCK_VIOLATION" in str(exc)
            assert caught, f"_invoke_pnputil failed to raise SAFETY_LOCK_VIOLATION for {bad_id!r}"

        bad_verb_caught = False
        try:
            vdisp._invoke_pnputil("/remove-device", "ROOT\\DISPLAY\\0047")
        except ValueError:
            bad_verb_caught = True
        assert bad_verb_caught, "_invoke_pnputil must reject unsupported verbs"
    finally:
        vdisp.subprocess.run = orig_subproc_run

    dt_ms = (time.perf_counter() - t0) * 1000.0
    print(f"  [PASS] All 11 3-layer hardware locks & 11 negative pnputil guards verified ({dt_ms:.1f} ms).")
    return {"locked_cases": len(locked_cases), "elapsed_ms": round(dt_ms, 2)}


# ---------------------------------------------------------------------------
# Gate 9, Gate 10 & Gate 12 — Headless Node.js `vm` Userscript Functional & Performance Gates
# ---------------------------------------------------------------------------
_JS_HARNESS_CACHE: dict[str, dict] | None = None


def _run_node_js_harness(gate_num: int) -> dict:
    global _JS_HARNESS_CACHE
    if _JS_HARNESS_CACHE is None:
        node_exe = shutil.which("node")
        assert node_exe, "Node.js (`node`) is required on PATH for headless `vm` userscript verification gates"
        harness_js = os.path.join(TESTS_DIR, "js_harness_runner.js")
        assert os.path.isfile(harness_js), f"Missing {harness_js}"

        res = subprocess.run(
            [node_exe, harness_js, "--gate=all", "--json"],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20.0,
        )
        assert res.returncode == 0, (
            f"js_harness_runner.js --gate=all failed (rc={res.returncode}):\n"
            f"STDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
        )
        payload = json.loads((res.stdout or "").strip().splitlines()[-1])
        assert payload.get("ok") is True
        _JS_HARNESS_CACHE = payload["results"]
    return _JS_HARNESS_CACHE[f"gate{gate_num}"]


def gate_09_netflix_userscript_vm_and_bench() -> dict:
    t0 = time.perf_counter()
    print(f"[Gate  9/{TOTAL_GATES}] Running Headless Node.js `vm` Autopilot & Benchmark Gate for Netflix_Win10_4K_HDR_Fix.user.js...")
    nf_js = os.path.join(PROJECT_ROOT, "Netflix_Win10_4K_HDR_Fix.user.js")
    assert os.path.isfile(nf_js), f"Missing {nf_js}"

    res = _run_node_js_harness(9)
    assert res["version"] == "v3.1.2", f"Expected Netflix userscript v3.1.2, got {res.get('version')}"
    assert res["json_parse_2000_ms"] < 30.0
    dt_ms = (time.perf_counter() - t0) * 1000.0
    print(
        f"  [PASS] v3.1.2 Autopilot + /install live probe + force_sdr purge + zero-F5 reload + mouse pills OK | "
        f"2,000 JSON.parse={res['json_parse_2000_ms']:.2f} ms (<30 ms) ({dt_ms:.0f} ms)."
    )
    return {**res, "gate_wall_ms": round(dt_ms, 2)}


def gate_10_streaming_assistant_vm_and_bench() -> dict:
    t0 = time.perf_counter()
    print(f"[Gate 10/{TOTAL_GATES}] Running Headless Node.js `vm` Autopilot & Benchmark Gate for Streaming_HDR_Assistant.user.js...")
    as_js = os.path.join(PROJECT_ROOT, "Streaming_HDR_Assistant.user.js")
    assert os.path.isfile(as_js), f"Missing {as_js}"

    res = _run_node_js_harness(10)
    assert res["version"] == "v1.1.2", f"Expected Streaming Assistant v1.1.2, got {res.get('version')}"
    assert res["segment_response_clones"] == 0
    assert res["segment_fetch_2000_ms"] < 25.0
    assert res["tencent_sdr_override_calls"] == 1
    b_disc = companion.discover_userscript_browsers()
    assert isinstance(b_disc, dict) and isinstance(b_disc.get("targets"), list), f"Invalid browser discovery: {b_disc}"
    dt_ms = (time.perf_counter() - t0) * 1000.0
    print(
        f"  [PASS] v1.1.2 YT Autopilot(t=95s) + /install live probe + Shorts exclusion + mouse pills OK | "
        f"2,000 segment fetch={res['segment_fetch_2000_ms']:.2f} ms (<25 ms, 0 clones) ({dt_ms:.0f} ms)."
    )
    return {**res, "gate_wall_ms": round(dt_ms, 2)}


# ---------------------------------------------------------------------------
# Gate 11 — Portable Signed-Embed Packager End-to-End Gate
# ---------------------------------------------------------------------------
def gate_11_portable_packager_end_to_end() -> dict:
    t0 = time.perf_counter()
    print(f"[Gate 11/{TOTAL_GATES}] Running Portable Signed-Embed Packager End-to-End Gate (`--self-test`)...")
    builder_py = os.path.join(PROJECT_ROOT, "tools", "build_portable_release.py")
    assert os.path.isfile(builder_py), f"Missing {builder_py}"

    res = subprocess.run(
        [sys.executable, "-B", builder_py, "--self-test"],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=20.0,
    )
    assert res.returncode == 0, (
        f"tools/build_portable_release.py --self-test failed (rc={res.returncode}):\n"
        f"{res.stdout}\n{res.stderr}"
    )

    dt_ms = (time.perf_counter() - t0) * 1000.0
    print(f"  [PASS] Signed PE64 Authenticode + isolated ._pth + privacy fail-closed + deterministic ZIP OK ({dt_ms:.0f} ms).")
    return {"elapsed_ms": round(dt_ms, 2)}


# ---------------------------------------------------------------------------
# Gate 12 — Slow-CDN >3.5s 4K UHD Startup Chaos & Preroll-Stage Orphan Eviction (`D7353-5101` Guard)
# ---------------------------------------------------------------------------
def gate_12_slow_cdn_4k_startup_chaos() -> dict:
    t0 = time.perf_counter()
    print(f"[Gate 12/{TOTAL_GATES}] Running Slow-CDN >3.5s 4K Startup Chaos & Preroll-Stage Orphan Eviction Gate...")
    res = _run_node_js_harness(12)
    assert res["version"] == "v3.1.2", f"Expected Netflix userscript v3.1.2, got {res.get('version')}"
    assert res["connected_at_3600ms"] is True
    assert res["connected_at_6500ms_gate_moof"] is True
    assert res["connected_at_7200ms_akira_adopt"] is True
    assert res["connected_at_12000ms_slow_cdn"] is True
    assert res["restaged_on_waiting_hook"] is True
    assert res["closed_ms_orphan_evicted_5s"] is True
    dt_ms = (time.perf_counter() - t0) * 1000.0
    print(
        f"  [PASS] videoElementInDom===True at 3.6s / 6.5s (GATE:MOOF) / 7.2s (Akira adopt) / 12.0s + "
        f"waiting re-stage + 5s closed-MS orphan eviction OK ({dt_ms:.0f} ms)."
    )
    return {**res, "gate_wall_ms": round(dt_ms, 2)}


# ---------------------------------------------------------------------------
# Gate 13 — DisplayPort `HDR<->SDR` HDCP 2.2 Re-Authentication Barrier & Transient-HDCP `E100` Self-Heal
# ---------------------------------------------------------------------------
def gate_13_dp_hdcp22_barrier_and_e100_self_heal() -> dict:
    t0 = time.perf_counter()
    print(
        f"[Gate 13/{TOTAL_GATES}] Running DisplayPort HDR<->SDR HDCP 2.2 Re-Auth Barrier & Transient-HDCP E100 Self-Heal Gate..."
    )
    res = _run_node_js_harness(13)
    assert res["version"] == "v3.1.2", f"Expected Netflix userscript v3.1.2, got {res.get('version')}"
    assert res["switch_premature_reloads"] == 0, "Expected 0 premature reloads during 1,800 ms HDCP 2.2 blackout"
    assert res["switch_reload_delay_ms"] >= 1920, (
        f"Expected 1-click HDR->SDR reload held >= 1920 ms (2x consecutive 'probably'), got {res.get('switch_reload_delay_ms')} ms"
    )
    assert res["ext_matchmedia_reload_delay_ms"] >= 1920, (
        f"Expected external matchMedia reload held >= 1920 ms (2x consecutive 'probably'), got {res.get('ext_matchmedia_reload_delay_ms')} ms"
    )
    assert res["e100_self_heal_reloads"] == 1, "Expected exact 1 self-healing reload on transient-HDCP E100"
    assert res["e100_anti_loop_reloads"] == 0, "Expected 0 repeat reloads on post-retry E100 (anti-loop invariant)"
    assert res["retry_key_cleared_on_playing"] is True, "Expected nf4k_hdcp_e100_retry_vid cleared on <video> playing"

    # Zero-flicker read-only verification of Companion's pure-WinRT PlayReady HDCP 2.2 probe helper
    assert hasattr(companion, "probe_playready_hdcp22_ready"), (
        "companion.probe_playready_hdcp22_ready missing from netflix_win10_dcomp_companion.py"
    )
    winrt_hdcp = companion.probe_playready_hdcp22_ready(require_hdr10=False)
    assert isinstance(winrt_hdcp, dict) and "hdcp22" in winrt_hdcp, (
        f"Unexpected probe_playready_hdcp22_ready payload: {winrt_hdcp!r}"
    )

    dt_ms = (time.perf_counter() - t0) * 1000.0
    print(
        f"  [PASS] 1-click switch held {res['switch_reload_delay_ms']} ms (>=1920 ms, 0 blackout reloads) | "
        f"ext matchMedia held {res['ext_matchmedia_reload_delay_ms']} ms | "
        f"mid-blackout E100 single self-heal=1, anti-loop=0 | WinRT hdcp22={winrt_hdcp.get('hdcp22')!r} ({dt_ms:.0f} ms)."
    )
    return {**res, "winrt_hdcp22": winrt_hdcp.get("hdcp22"), "gate_wall_ms": round(dt_ms, 2)}


# ---------------------------------------------------------------------------
# Suite Runner
# ---------------------------------------------------------------------------
def main() -> int:
    t0 = time.perf_counter()
    print("==============================================================================")
    print("  Netflix & Streaming 4K HDR Suite v4.1 — 13-Gate Quality, Security & Perf Suite")
    print("==============================================================================")
    files = iter_tracked_project_files()

    metrics = {
        "gate_01": gate_01_privacy_and_git_history_desensitization(files),
        "gate_02": gate_02_encoding_nobom_pycache_and_cmd_ascii(files),
        "gate_03": gate_03_pe64_shifted_caves_isolation_and_cache_bench(),
        "gate_04": gate_04_multithreaded_http_security_and_fuzz_stress(),
        "gate_05": gate_05_exhaustive_hdr_lease_state_machine(),
        "gate_06": gate_06_media_container_sniffer_corpus_and_bench(),
        "gate_07": gate_07_win32_gdi_user_leak_and_poll_microbench(),
        "gate_08": gate_08_virtual_display_pci_hardlock_and_pnputil_guard(),
        "gate_09": gate_09_netflix_userscript_vm_and_bench(),
        "gate_10": gate_10_streaming_assistant_vm_and_bench(),
        "gate_11": gate_11_portable_packager_end_to_end(),
        "gate_12": gate_12_slow_cdn_4k_startup_chaos(),
        "gate_13": gate_13_dp_hdcp22_barrier_and_e100_self_heal(),
    }

    # Final post-suite zero-__pycache__ assertion
    for root, dirs, _ in os.walk(PROJECT_ROOT):
        dirs[:] = [d for d in dirs if d not in (".git", "dist", "build", "runtime")]
        assert "__pycache__" not in dirs, f"Post-suite __pycache__ detected under {root}"

    dt_ms = (time.perf_counter() - t0) * 1000.0
    is_gh_actions = os.environ.get("GITHUB_ACTIONS", "").strip().lower() == "true"
    budget_ms = 25000.0 if is_gh_actions else 6000.0
    assert dt_ms < budget_ms, f"Suite runtime {dt_ms:.0f} ms exceeded {budget_ms:.0f} ms performance budget!"

    print("------------------------------------------------------------------------------")
    print(
        f"  ALL {TOTAL_GATES}/{TOTAL_GATES} VERIFICATION, STRESS, LEAK & BENCHMARK GATES PASSED 100% "
        f"({dt_ms:.0f} ms < {budget_ms:.0f} ms)"
    )
    print("==============================================================================")
    if "--json" in sys.argv[1:]:
        print(json.dumps({"ok": True, "gates_passed": TOTAL_GATES, "total_ms": round(dt_ms, 2), "metrics": metrics}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
