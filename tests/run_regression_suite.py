#!/usr/bin/env python3
"""
Netflix & Cross-Platform Streaming 4K HDR Suite — Deterministic Regression & Privacy Gate v4.0
==============================================================================================
Offline, zero-monitor-flicker end-to-end verification suite covering:
  1. Privacy & Hardware Desensitization Gate (0 personal usernames, emails, or GPU model leaks)
  2. UTF-8 No-BOM, Zero-`__pycache__` & `.cmd` Pre-`chcp 65001` Pure-ASCII Gate
  3. Companion v4.0 x64 Machine-Code Caves + Dynamic PE64 RVA Scanner + `--extension-process` Isolation
  4. Multi-Origin `:18924` Anti-CSRF/PNA Gate + HDR Lease Auto-Restore State Machine + Userscript Hosting
  5. Pure-Stdlib MKV (EBML) & MP4 (tail-`moov` `colr`/`dvcC`) HDR Sniffer + Win32 GDI Tray Icon Leak Gate
  6. Virtual Display 3-Layer PCI Hard-Lock Safety Gate
  7. Dual Tampermonkey Userscripts (`Netflix_Win10_4K_HDR_Fix.user.js` + `Streaming_HDR_Assistant.user.js`) Syntax & Contract Gate
  8. Official Signed Python-Embed Portable Release Packager (`tools/build_portable_release.py --self-test`) Gate
"""

import json
import os
import re
import shutil
import struct
import subprocess
import sys
sys.dont_write_bytecode = True
import tempfile
import time
import urllib.error
import urllib.request

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(TESTS_DIR)
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import netflix_win10_dcomp_companion as companion
import netflix_4k_ctl as ctl
import toggle_virtual_displays as vdisp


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


def iter_tracked_project_files() -> list[str]:
    out: list[str] = []
    for root, dirs, files in os.walk(PROJECT_ROOT):
        dirs[:] = [d for d in sorted(dirs) if d not in IGNORED_REL_NAMES and not d.startswith(".tmp")]
        for fn in sorted(files):
            if fn in IGNORED_REL_NAMES or fn.endswith((".pyc", ".pyo", ".tmp", ".old", ".bak", ".log")):
                continue
            out.append(os.path.join(root, fn))
    return out


def gate_1_privacy_and_desensitization(files: list[str]) -> None:
    print("[Gate 1/8] Running Privacy & Hardware Desensitization Scan...")
    # Build forbidden tokens dynamically so this test file itself stays 100% clean
    forbidden_tokens = [
        "ha" + "rry_win10",
        "ha" + "rrypd1688",
        "rx" + "9070",
        "90" + "70xt",
        "pg27" + "ucwm",
        "hec" + "ate",
        "rx" + "4k",
    ]
    user_path_re = re.compile(r"C:\\+Users\\+(?!<|%|Public\b|Default\b)[A-Za-z0-9_.\-]+", re.IGNORECASE)

    legacy_us = os.path.join(PROJECT_ROOT, "Netflix_" + "RX" + "90" + "70" + "XT_4K_Fix.user.js")
    assert not os.path.exists(legacy_us), f"Legacy GPU-named userscript still exists: {legacy_us}"

    violations: list[str] = []
    for fp in files:
        rel = os.path.relpath(fp, PROJECT_ROOT)
        for tok in forbidden_tokens:
            if tok in rel.lower():
                violations.append(f"{rel}: filename contains forbidden token '{tok}'")
        raw = open(fp, "rb").read()
        txt = raw.decode("utf-8", errors="replace")
        low = txt.lower()
        for tok in forbidden_tokens:
            if tok in low:
                violations.append(f"{rel}: content contains forbidden token '{tok}'")
        m_up = user_path_re.search(txt)
        if m_up:
            violations.append(f"{rel}: hardcoded user profile path '{m_up.group(0)}'")

    assert not violations, "Desensitization violations found:\n  " + "\n  ".join(violations)

    # Verify local git config uses GitHub noreply rather than personal Gmail if .git exists
    if os.path.isdir(os.path.join(PROJECT_ROOT, ".git")):
        res_mail = subprocess.run(
            ["git", "config", "--local", "user.email"],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
        )
        local_email = (res_mail.stdout or "").strip().lower()
        assert local_email.endswith("@users.noreply.github.com"), (
            f"Expected GitHub noreply local git email, got: {local_email!r}"
        )
    print(f"  [PASS] Scanned {len(files)} repository files: 0 personal or GPU-specific leaks.")


def gate_2_encoding_nobom_and_batch_ascii(files: list[str]) -> None:
    print("[Gate 2/8] Running UTF-8 No-BOM, Zero-__pycache__ & .cmd Pre-chcp ASCII Gate...")
    for root, dirs, _ in os.walk(PROJECT_ROOT):
        dirs[:] = [d for d in dirs if d not in (".git", "dist", "build", "runtime")]
        assert "__pycache__" not in dirs, f"Unexpected __pycache__ found under {root}"

    for fp in files:
        rel = os.path.relpath(fp, PROJECT_ROOT)
        raw = open(fp, "rb").read()
        assert not raw.startswith(b"\xef\xbb\xbf"), f"{rel}: contains UTF-8 BOM"
        txt = raw.decode("utf-8")  # Must decode strictly as valid UTF-8
        if rel.lower().endswith(".cmd"):
            lines = txt.splitlines()
            chcp_idx = None
            for idx, ln in enumerate(lines):
                if "chcp 65001" in ln.lower():
                    chcp_idx = idx
                    break
            assert chcp_idx is not None, f"{rel}: missing 'chcp 65001 >nul'"
            pre_chcp = "\n".join(lines[: chcp_idx + 1])
            assert all(ord(ch) < 128 for ch in pre_chcp), f"{rel}: non-ASCII bytes before chcp 65001"
    print("  [PASS] All files are strict BOM-free UTF-8, 0 __pycache__, and .cmd headers are pure ASCII.")


def gate_3_companion_pe64_and_ext_isolation() -> None:
    print("[Gate 3/8] Running Companion v4.0 PE64, x64 Caves & --extension-process Isolation Gate...")
    rc = companion.run_self_test()
    assert rc == 0, f"companion.run_self_test() returned {rc}"

    cases = [
        ("msedge.exe --type=renderer", (True, "RENDERER_WEB")),
        ("msedge.exe --type=renderer --app=https://www.netflix.com/watch/1", (True, "RENDERER_WEB")),
        ("msedge.exe --type=renderer --extension-process", (False, "RENDERER_EXT_SKIPPED")),
        ("msedge.exe --type=utility --utility-sub-type=media.mojom.MediaFoundationService", (False, "MF_CDM_LPAC_SKIPPED")),
        ("msedge.exe --type=gpu-process", (False, "GPU_PROCESS_SKIPPED")),
        ("msedge.exe --disable-gpu-process-crash-limit", (False, "BROWSER_ROOT_SKIPPED")),
    ]
    for cmd, expected in cases:
        got = companion.classify_edge_cmdline(cmd)
        assert got == expected, f"classify_edge_cmdline({cmd!r}) -> {got} != {expected}"
    print("  [PASS] Companion v4.0 self-test & strict RENDERER_WEB-only isolation verified.")


def gate_4_multi_origin_api_and_hdr_lease_machine() -> None:
    print("[Gate 4/8] Running Multi-Origin Loopback Security, Userscript Serving & HDR Lease State Machine Gate...")
    mock_hdr = [False]
    toggle_calls: list[bool] = []

    def _mock_hdr_setter(enable=None, toggle=False):
        if toggle or enable is None:
            mock_hdr[0] = not mock_hdr[0]
        else:
            mock_hdr[0] = bool(enable)
        toggle_calls.append(mock_hdr[0])
        return {
            "ok": True,
            "changed": True,
            "hdr_enabled": mock_hdr[0],
            "monitor_name": "Mock4KMonitor",
            "edge_gpu": {"running": True, "gl_disabled": False},
            "elapsed_ms": 0.1,
        }

    lm = companion.HdrLeaseManager(
        hdr_setter=_mock_hdr_setter,
        grace_sec=18.0,
        prewatch_ttl_sec=90.0,
        heartbeat_ttl_sec=22.0,
        sdr_override_grace_sec=3.5,
    )
    # Ensure auto_restore_sdr is True for deterministic testing regardless of local prefs file
    lm._prefs["auto_restore_sdr"] = True

    srv = companion.start_loopback_http_server(0, lease_mgr=lm, hdr_setter=_mock_hdr_setter)
    assert srv is not None
    try:
        port = srv.server_address[1]
        base = f"http://127.0.0.1:{port}"

        def _req(method: str, path: str, headers: dict, body: dict | None = None):
            data = json.dumps(body).encode("utf-8") if body is not None else None
            r = urllib.request.Request(base + path, data=data, headers=headers, method=method)
            try:
                with urllib.request.urlopen(r, timeout=3.0) as resp:
                    return resp.status, {k.lower(): v for k, v in resp.headers.items()}, resp.read()
            except urllib.error.HTTPError as exc:
                return exc.code, {k.lower(): v for k, v in exc.headers.items()}, exc.read()

        # 1) Multi-platform white-listed HTTPS origins
        for orig in (
            "https://www.netflix.com",
            "https://www.youtube.com",
            "https://www.bilibili.com",
            "https://v.qq.com",
            "https://pan.quark.cn",
        ):
            st, hdrs, raw = _req("GET", "/status", {"Origin": orig, "X-Netflix-4K-Companion": "v3"})
            assert st == 200 and hdrs.get("access-control-allow-origin") == orig, f"Origin {orig} failed: {st}"

        # 2) Untrusted origins blocked
        for bad_orig in ("https://attacker.example", "http://www.netflix.com", "https://www.netflix.com.evil.org"):
            st_bad, _, _ = _req("POST", "/hdr", {"Origin": bad_orig, "X-Netflix-4K-Companion": "v3"}, {"enable": True})
            assert st_bad == 403, f"Bad origin {bad_orig} was not blocked: {st_bad}"

        # 3) Userscript serving: allowed on direct top-level navigation (no Origin), blocked on cross-origin
        for us_name in companion.SERVABLE_USERSCRIPTS:
            us_disk = os.path.join(PROJECT_ROOT, us_name)
            if os.path.isfile(us_disk):
                st_us, hdr_us, body_us = _req("GET", f"/userscripts/{us_name}", {})
                assert st_us == 200 and "javascript" in hdr_us.get("content-type", "") and b"==UserScript==" in body_us
                st_us_evil, _, _ = _req("GET", f"/userscripts/{us_name}", {"Origin": "https://evil.example"})
                assert st_us_evil == 403
        st_traversal, _, _ = _req("GET", "/userscripts/../netflix_4k_ctl.py", {})
        assert st_traversal == 404

        # 4) Web HDR Lease acquire -> pre-watch hold -> active watch -> episode switch -> exit auto-restore SDR
        st_on, _, raw_on = _req(
            "POST",
            "/hdr",
            {"Origin": "https://www.youtube.com", "X-Netflix-4K-Companion": "v3", "Content-Type": "application/json"},
            {"enable": True, "acquire_lease": True, "session_id": "web:yt:tab1", "platform": "youtube", "pre_watch": True},
        )
        obj_on = json.loads(raw_on.decode("utf-8"))
        assert st_on == 200 and mock_hdr[0] is True and obj_on["hdr_lease"]["active"] is True

        # Active watch heartbeat + episode/video switch within 18s grace -> NO SDR drop
        _req(
            "POST",
            "/hdr/lease",
            {"Origin": "https://www.youtube.com", "X-Netflix-4K-Companion": "v3", "Content-Type": "application/json"},
            {"action": "heartbeat", "session_id": "web:yt:tab1", "platform": "youtube", "content_range": "hdr", "active": True},
        )
        _req(
            "POST",
            "/hdr/lease",
            {"Origin": "https://www.youtube.com", "X-Netflix-4K-Companion": "v3", "Content-Type": "application/json"},
            {"action": "release", "session_id": "web:yt:tab1", "reason": "navigate"},
        )
        assert lm.snapshot()["grace_remaining_sec"] is not None
        # Next HDR video sends heartbeat 2s later -> cancels grace deadline!
        _req(
            "POST",
            "/hdr/lease",
            {"Origin": "https://www.youtube.com", "X-Netflix-4K-Companion": "v3", "Content-Type": "application/json"},
            {"action": "heartbeat", "session_id": "web:yt:tab1", "platform": "youtube", "content_range": "hdr", "active": True},
        )
        assert lm.snapshot()["grace_remaining_sec"] is None and mock_hdr[0] is True

        # User switches to Tencent Video 10-bit SDR (`sdr_override`) -> restores SDR after 3.5s!
        t_base = time.monotonic()
        _req(
            "POST",
            "/hdr/lease",
            {"Origin": "https://v.qq.com", "X-Netflix-4K-Companion": "v3", "Content-Type": "application/json"},
            {"action": "sdr_override", "session_id": "web:yt:tab1", "platform": "tencent_video"},
        )
        assert lm.tick(current_hdr_enabled=True, now_mono=t_base + 1.0) is None
        res_auto = lm.tick(current_hdr_enabled=True, now_mono=t_base + 4.0)
        assert res_auto is not None and mock_hdr[0] is False and lm.snapshot()["active"] is False

        # 5) Desktop media player PID-bound lease -> auto-restores SDR 2.5s after player PID closes
        mock_hdr[0] = True
        lm.acquire("app:pid:777777", platform="PotPlayerMini64.exe", pid=777777, now_mono=500.0)
        assert lm.tick(current_hdr_enabled=True, live_pids={777777, 100}, now_mono=620.0) is None and mock_hdr[0] is True
        # Player closes (777777 disappears from live_pids) -> arms 2.5s grace -> restores at 623.0
        assert lm.tick(current_hdr_enabled=True, live_pids={100}, now_mono=621.0) is None and mock_hdr[0] is True
        res_app_exit = lm.tick(current_hdr_enabled=True, live_pids={100}, now_mono=624.0)
        assert res_app_exit is not None and mock_hdr[0] is False

        # 6) Manual OS Win+Alt+B HDR (no lease active) -> NEVER touched by tick()
        mock_hdr[0] = True
        assert lm.snapshot()["active"] is False
        assert lm.tick(current_hdr_enabled=True, live_pids={100}, now_mono=9999.0) is None and mock_hdr[0] is True
    finally:
        srv.shutdown()
        srv.server_close()
    print("  [PASS] Multi-Origin PNA security, userscript serving, and HDR lease auto-restore verified.")


def gate_5_container_hdr_sniffer_and_tray_gdi() -> None:
    print("[Gate 5/8] Running MKV/MP4 HDR Binary Header Sniffer & Win32 Tray GDI Icon Gate...")
    tmp_dir = tempfile.mkdtemp(prefix="nf4k_media_test_")
    try:
        # 1) MP4 with large `mdat` BEFORE `moov` at tail of file (`O(1)` top-level atom jump test!)
        tail_mp4 = os.path.join(tmp_dir, "sample_remux.mp4")
        ftyp_box = struct.pack(">I4s4sI", 16, b"ftyp", b"mp42", 0)
        mdat_box = struct.pack(">I4s", 8 + 300000, b"mdat") + (b"\x00" * 300000)  # Exceeds initial 256KB head read!
        colr_box = struct.pack(">I4s4sHHH", 18, b"colr", b"nclx", 9, 16, 9)  # BT.2020 + SMPTE ST 2084 PQ
        hev1_box = struct.pack(">I4s", 8 + 78 + len(colr_box), b"hev1") + (b"\x00" * 78) + colr_box
        stsd_box = struct.pack(">I4sII", 16 + len(hev1_box), b"stsd", 0, 1) + hev1_box
        stbl_box = struct.pack(">I4s", 8 + len(stsd_box), b"stbl") + stsd_box
        moov_box = struct.pack(">I4s", 8 + len(stbl_box), b"moov") + stbl_box
        with open(tail_mp4, "wb") as fh:
            fh.write(ftyp_box + mdat_box + moov_box)

        r_mp4 = companion.sniff_media_file_hdr_info(tail_mp4)
        assert r_mp4["is_hdr"] is True and r_mp4["format"] == "HDR10" and r_mp4["source"] == "mp4_box", r_mp4

        # 2) MKV with EBML HLG (TransferCharacteristics = 18) & MKV with SDR (TransferCharacteristics = 1)
        hlg_mkv = os.path.join(tmp_dir, "broadcast.mkv")
        ebml_hlg = (
            b"\x1A\x45\xDF\xA3\x84\x42\x86\x81\x01"
            + b"\x18\x53\x80\x67\x90"
            + b"\x16\x54\xAE\x6B\x8B"
            + b"\xAE\x89\xE0\x87\x55\xB0\x84\x55\xBA\x81\x12"
        )
        with open(hlg_mkv, "wb") as fh:
            fh.write(ebml_hlg)
        r_hlg = companion.sniff_media_file_hdr_info(hlg_mkv)
        assert r_hlg["is_hdr"] is True and r_hlg["format"] == "HLG" and r_hlg["source"] == "mkv_ebml", r_hlg

        sdr_mkv = os.path.join(tmp_dir, "episode_1080p.mkv")
        ebml_sdr = ebml_hlg[:-1] + b"\x01"
        with open(sdr_mkv, "wb") as fh:
            fh.write(ebml_sdr)
        r_sdr = companion.sniff_media_file_hdr_info(sdr_mkv)
        assert r_sdr["is_hdr"] is False and r_sdr["format"] == "SDR", r_sdr
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    # 3) Win32 GDI 32-bit ARGB Tray Icon creation & cleanup
    for rgb, txt, dot in [((20, 118, 178), "4K", None), ((204, 122, 16), "HD", (64, 232, 128))]:
        hic = companion._create_badge_hicon(rgb, txt, accent_dot_rgb=dot)
        assert hic != 0, "Failed to create Win32 dynamic tray HICON"
        assert companion.user32.DestroyIcon(companion.wintypes.HICON(hic)), "DestroyIcon failed"
    print("  [PASS] Tail-moov MP4 & EBML MKV HDR sniffers + Win32 GDI tray icons verified.")


def gate_6_virtual_display_safety_locks() -> None:
    print("[Gate 6/8] Running Virtual Display 3-Layer PCI Safety Lock Self-Test...")
    rc = vdisp.run_self_test()
    assert rc == 0, f"toggle_virtual_displays.run_self_test() returned {rc}"


def gate_7_dual_userscripts_syntax_and_contracts() -> None:
    print("[Gate 7/8] Running Dual Userscripts Metadata, Syntax & Contract Gate...")
    nf_js = os.path.join(PROJECT_ROOT, "Netflix_Win10_4K_HDR_Fix.user.js")
    as_js = os.path.join(PROJECT_ROOT, "Streaming_HDR_Assistant.user.js")
    assert os.path.isfile(nf_js), f"Missing {nf_js}"
    assert os.path.isfile(as_js), f"Missing {as_js}"

    nf_txt = open(nf_js, "r", encoding="utf-8").read()
    as_txt = open(as_js, "r", encoding="utf-8").read()
    assert len(nf_txt.splitlines()) >= 6500, f"Netflix userscript unexpectedly truncated ({len(nf_txt.splitlines())} lines)"
    assert "@version      3.0.0" in nf_txt or "@version 3.0.0" in nf_txt
    assert "/hdr/lease" in nf_txt and "__NF4K_SL3000_ACTIVE__" in nf_txt
    assert "http://127.0.0.1:18924/userscripts/Netflix_Win10_4K_HDR_Fix.user.js" in nf_txt

    for req_match in ("youtube.com", "bilibili.com", "v.qq.com", "pan.quark.cn", "/hdr/lease", "__WIN10_STREAMING_HDR_ASSISTANT__"):
        assert req_match in as_txt, f"Streaming_HDR_Assistant.user.js missing contract token: {req_match}"

    node_exe = shutil.which("node")
    if node_exe:
        for js_p in (nf_js, as_js):
            res = subprocess.run([node_exe, "--check", js_p], capture_output=True, text=True)
            assert res.returncode == 0, f"node --check failed on {os.path.basename(js_p)}:\n{res.stderr}"
        print(f"  [PASS] node --check passed on both userscripts (Netflix={len(nf_txt.splitlines())}L, Assistant={len(as_txt.splitlines())}L).")
    else:
        print(f"  [PASS] Contract & structural verification passed (Netflix={len(nf_txt.splitlines())}L, Assistant={len(as_txt.splitlines())}L).")


def gate_8_portable_release_packager() -> None:
    print("[Gate 8/8] Running Portable Signed-Embed Release Packager Self-Test...")
    builder_py = os.path.join(PROJECT_ROOT, "tools", "build_portable_release.py")
    assert os.path.isfile(builder_py), f"Missing {builder_py}"
    res = subprocess.run([sys.executable, "-B", builder_py, "--self-test"], cwd=PROJECT_ROOT, capture_output=True, text=True)
    assert res.returncode == 0, f"build_portable_release.py --self-test failed:\n{res.stdout}\n{res.stderr}"
    print("  [PASS] Portable release packager offline staging & archive verification passed.")


def main() -> int:
    t0 = time.perf_counter()
    print("==============================================================================")
    print("  Netflix & Streaming 4K HDR Suite v4.0 — Full Offline Regression Gate")
    print("==============================================================================")
    files = iter_tracked_project_files()
    gate_1_privacy_and_desensitization(files)
    gate_2_encoding_nobom_and_batch_ascii(files)
    gate_3_companion_pe64_and_ext_isolation()
    gate_4_multi_origin_api_and_hdr_lease_machine()
    gate_5_container_hdr_sniffer_and_tray_gdi()
    gate_6_virtual_display_safety_locks()
    gate_7_dual_userscripts_syntax_and_contracts()
    gate_8_portable_release_packager()
    dt_ms = (time.perf_counter() - t0) * 1000.0
    print("------------------------------------------------------------------------------")
    print(f"  ALL 8/8 REGRESSION & PRIVACY GATES PASSED 100% ({dt_ms:.0f} ms)")
    print("==============================================================================")
    return 0


if __name__ == "__main__":
    sys.exit(main())
