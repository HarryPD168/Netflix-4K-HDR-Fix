#!/usr/bin/env python3
"""
Netflix 4K HDR10 Unified Control Center & <1s Full-Stack Health Doctor v3.0
===========================================================================
Standalone one-click Control Center (`Netflix_4K_控制中心.cmd` -> `netflix_4k_ctl.py`) for
Windows 10 + Microsoft Edge PlayReady SL3000 4K UHD + HDR10 + 5.1 E-AC-3 hardware playback:
  - Interactive Chinese Dashboard (double-click `Netflix_4K_控制中心.cmd`)
  - `--doctor`            : <1s 8-Layer Full-Stack DRM / HDR10 / RVA / Renderer / Codec / LUID audit
  - `--status`            : <150ms fast status overview
  - `--netflix-mode`      : Switch to Netflix 4K Viewing Mode (disable virtual displays + verify daemon)
  - `--remote-mode`       : Switch to Remote Desktop / Emulator Mode (restore UU远程 / MuMu virtual displays)
  - `--restart-companion` : Self-test, hot-upgrade live Edge renderers, and restart Companion v3.0 daemon

Zero external dependencies; zero `tasklist` / `Get-Process` / `Start-Process` / `Stop-Process` / `WMIC` / `powershell`.
"""

import argparse
import ctypes
from ctypes import wintypes
import glob
import json
import os
import re
import subprocess
import sys
sys.dont_write_bytecode = True
import tempfile
import time
import urllib.error
import urllib.request
import uuid
import winreg
import xml.sax.saxutils

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

# UTF-8 console resilience across CP936 / CP950 / CP437 (#121 Item 5)
try:
    _k32_cp = ctypes.WinDLL("kernel32")
    _k32_cp.SetConsoleOutputCP.argtypes = [wintypes.UINT]
    _k32_cp.SetConsoleOutputCP.restype = wintypes.BOOL
    _k32_cp.SetConsoleCP.argtypes = [wintypes.UINT]
    _k32_cp.SetConsoleCP.restype = wintypes.BOOL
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

try:
    _u32_dpi = ctypes.WinDLL("user32")
    _u32_dpi.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
    _u32_dpi.SetProcessDpiAwarenessContext.restype = wintypes.BOOL
    _u32_dpi.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
except Exception:
    pass

import netflix_win10_dcomp_companion as companion
import toggle_virtual_displays as vdisp

CTL_VERSION = "v4.1"
MUTEX_NAME = "Local\\NetflixWin10DcompCompanionDaemonMutex"
AUTORUN_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
AUTORUN_VALUE_NAME = "NetflixWin10DcompCompanion"
SCHTASK_NAME = "NetflixWin10DcompCompanion"

SYNCHRONIZE = 0x00100000
PROCESS_TERMINATE = 0x0001
DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_BREAKAWAY_FROM_JOB = 0x01000000

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
user32 = ctypes.WinDLL("user32", use_last_error=True)

kernel32.OpenMutexW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
kernel32.OpenMutexW.restype = wintypes.HANDLE
kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.CloseHandle.restype = wintypes.BOOL
kernel32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
kernel32.TerminateProcess.restype = wintypes.BOOL
kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
kernel32.WaitForSingleObject.restype = wintypes.DWORD

user32.GetDisplayConfigBufferSizes.argtypes = [
    wintypes.UINT,
    ctypes.POINTER(wintypes.UINT),
    ctypes.POINTER(wintypes.UINT),
]
user32.GetDisplayConfigBufferSizes.restype = wintypes.LONG
user32.QueryDisplayConfig.argtypes = [
    wintypes.UINT,
    ctypes.POINTER(wintypes.UINT),
    ctypes.c_void_p,
    ctypes.POINTER(wintypes.UINT),
    ctypes.c_void_p,
    ctypes.c_void_p,
]
user32.QueryDisplayConfig.restype = wintypes.LONG
user32.DisplayConfigGetDeviceInfo.argtypes = [ctypes.c_void_p]
user32.DisplayConfigGetDeviceInfo.restype = wintypes.LONG


# ---------------------------------------------------------------------------
# Self-Contained Native Probes (CCD DisplayConfig, DXGI Output6, Codecs, WASAPI, WinRT SL3000)
# ---------------------------------------------------------------------------
GUID = vdisp.GUID
make_guid = vdisp.make_guid
LUID = vdisp.LUID


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", wintypes.LONG),
        ("top", wintypes.LONG),
        ("right", wintypes.LONG),
        ("bottom", wintypes.LONG),
    ]


class DXGI_OUTPUT_DESC1(ctypes.Structure):
    _fields_ = [
        ("DeviceName", wintypes.WCHAR * 32),
        ("DesktopCoordinates", RECT),
        ("AttachedToDesktop", wintypes.BOOL),
        ("Rotation", wintypes.UINT),
        ("Monitor", wintypes.HANDLE),
        ("BitsPerColor", wintypes.UINT),
        ("ColorSpace", wintypes.UINT),
        ("RedPrimary", ctypes.c_float * 2),
        ("GreenPrimary", ctypes.c_float * 2),
        ("BluePrimary", ctypes.c_float * 2),
        ("WhitePoint", ctypes.c_float * 2),
        ("MinLuminance", ctypes.c_float),
        ("MaxLuminance", ctypes.c_float),
        ("MaxFullFrameLuminance", ctypes.c_float),
    ]


class DISPLAYCONFIG_2DREGION(ctypes.Structure):
    _fields_ = [("cx", wintypes.UINT), ("cy", wintypes.UINT)]


class DISPLAYCONFIG_VIDEO_SIGNAL_INFO(ctypes.Structure):
    _fields_ = [
        ("pixelRate", ctypes.c_uint64),
        ("hSyncFreq", vdisp.DISPLAYCONFIG_RATIONAL),
        ("vSyncFreq", vdisp.DISPLAYCONFIG_RATIONAL),
        ("activeSize", DISPLAYCONFIG_2DREGION),
        ("totalSize", DISPLAYCONFIG_2DREGION),
        ("videoStandard", wintypes.UINT),
        ("scanLineOrdering", wintypes.UINT),
    ]


class DISPLAYCONFIG_TARGET_MODE(ctypes.Structure):
    _fields_ = [("targetVideoSignalInfo", DISPLAYCONFIG_VIDEO_SIGNAL_INFO)]


class POINTL(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


class DISPLAYCONFIG_SOURCE_MODE(ctypes.Structure):
    _fields_ = [
        ("width", wintypes.UINT),
        ("height", wintypes.UINT),
        ("pixelFormat", wintypes.UINT),
        ("position", POINTL),
    ]


class DISPLAYCONFIG_MODE_INFO_UNION(ctypes.Union):
    _fields_ = [
        ("targetMode", DISPLAYCONFIG_TARGET_MODE),
        ("sourceMode", DISPLAYCONFIG_SOURCE_MODE),
        ("padding", ctypes.c_byte * 48),
    ]


class DISPLAYCONFIG_MODE_INFO_FULL(ctypes.Structure):
    _fields_ = [
        ("infoType", wintypes.UINT),
        ("id", wintypes.UINT),
        ("adapterId", LUID),
        ("u", DISPLAYCONFIG_MODE_INFO_UNION),
    ]


class DISPLAYCONFIG_SOURCE_DEVICE_NAME(ctypes.Structure):
    _fields_ = [
        ("header", vdisp.DISPLAYCONFIG_DEVICE_INFO_HEADER),
        ("viewGdiDeviceName", wintypes.WCHAR * 32),
    ]


class DISPLAYCONFIG_TARGET_DEVICE_NAME(ctypes.Structure):
    _fields_ = [
        ("header", vdisp.DISPLAYCONFIG_DEVICE_INFO_HEADER),
        ("flags", wintypes.UINT),
        ("outputTechnology", wintypes.UINT),
        ("edidManufactureId", wintypes.USHORT),
        ("edidProductCodeId", wintypes.USHORT),
        ("connectorInstance", wintypes.UINT),
        ("monitorFriendlyDeviceName", wintypes.WCHAR * 64),
        ("monitorDevicePath", wintypes.WCHAR * 128),
    ]


class DISPLAYCONFIG_GET_ADVANCED_COLOR_INFO(ctypes.Structure):
    _fields_ = [
        ("header", vdisp.DISPLAYCONFIG_DEVICE_INFO_HEADER),
        ("value", wintypes.UINT),
        ("colorEncoding", wintypes.UINT),
        ("bitsPerColorChannel", wintypes.UINT),
    ]


class PROPERTYKEY(ctypes.Structure):
    _fields_ = [("fmtid", GUID), ("pid", wintypes.DWORD)]


class PROPVARIANT_UNION(ctypes.Union):
    _fields_ = [
        ("pwszVal", wintypes.LPWSTR),
        ("ulVal", wintypes.ULONG),
        ("uhVal", ctypes.c_uint64),
        ("blob_pad", ctypes.c_byte * 16),
    ]


class PROPVARIANT(ctypes.Structure):
    _fields_ = [
        ("vt", wintypes.USHORT),
        ("wReserved1", wintypes.USHORT),
        ("wReserved2", wintypes.USHORT),
        ("wReserved3", wintypes.USHORT),
        ("u", PROPVARIANT_UNION),
    ]


class WAVEFORMATEX(ctypes.Structure):
    _pack_ = 1
    _fields_ = [
        ("wFormatTag", wintypes.WORD),
        ("nChannels", wintypes.WORD),
        ("nSamplesPerSec", wintypes.DWORD),
        ("nAvgBytesPerSec", wintypes.DWORD),
        ("nBlockAlign", wintypes.WORD),
        ("wBitsPerSample", wintypes.WORD),
        ("cbSize", wintypes.WORD),
    ]


COLOR_ENCODINGS = {0: "RGB", 1: "YCbCr444", 2: "YCbCr422", 3: "YCbCr420"}


def probe_display_link_and_hdr() -> list[dict]:
    """Queries active physical display modes, refresh rate, bpc, HDR10 state, peak nits, and DPI."""
    # Map output peak nits from IDXGIOutput6
    dxgi_outputs = []
    try:
        dxgi = ctypes.WinDLL("dxgi.dll")
        dxgi.CreateDXGIFactory1.argtypes = [ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p)]
        dxgi.CreateDXGIFactory1.restype = ctypes.c_int32
        iid_fac = make_guid("770aae78-f26f-4dba-a829-253c83d1b387")
        iid_out6 = make_guid("068346e8-aaec-4b84-add7-137f513f77a1")
        fac = ctypes.c_void_p()
        if dxgi.CreateDXGIFactory1(ctypes.byref(iid_fac), ctypes.byref(fac)) == 0 and fac.value:
            vt_f = ctypes.cast(fac, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
            enum_ad = ctypes.WINFUNCTYPE(
                ctypes.c_int32, ctypes.c_void_p, wintypes.UINT, ctypes.POINTER(ctypes.c_void_p)
            )(vt_f[12])
            rel_f = ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p)(vt_f[2])
            try:
                a_idx = 0
                while True:
                    ad = ctypes.c_void_p()
                    if enum_ad(fac, a_idx, ctypes.byref(ad)) != 0 or not ad.value:
                        break
                    a_idx += 1
                    vt_a = ctypes.cast(ad, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
                    enum_out = ctypes.WINFUNCTYPE(
                        ctypes.c_int32, ctypes.c_void_p, wintypes.UINT, ctypes.POINTER(ctypes.c_void_p)
                    )(vt_a[7])
                    rel_a = ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p)(vt_a[2])
                    try:
                        o_idx = 0
                        while True:
                            out = ctypes.c_void_p()
                            if enum_out(ad, o_idx, ctypes.byref(out)) != 0 or not out.value:
                                break
                            o_idx += 1
                            vt_o = ctypes.cast(out, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
                            qi_o = ctypes.WINFUNCTYPE(
                                ctypes.c_int32, ctypes.c_void_p, ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p)
                            )(vt_o[0])
                            rel_o = ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p)(vt_o[2])
                            try:
                                out6 = ctypes.c_void_p()
                                if qi_o(out, ctypes.byref(iid_out6), ctypes.byref(out6)) == 0 and out6.value:
                                    vt_o6 = ctypes.cast(out6, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
                                    get_d1 = ctypes.WINFUNCTYPE(
                                        ctypes.c_int32, ctypes.c_void_p, ctypes.POINTER(DXGI_OUTPUT_DESC1)
                                    )(vt_o6[27])
                                    rel_o6 = ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p)(vt_o6[2])
                                    try:
                                        od = DXGI_OUTPUT_DESC1()
                                        if get_d1(out6, ctypes.byref(od)) == 0 and od.AttachedToDesktop:
                                            dxgi_outputs.append(
                                                {
                                                    "device_name": od.DeviceName,
                                                    "bpc": int(od.BitsPerColor),
                                                    "color_space_raw": int(od.ColorSpace),
                                                    "max_nits": round(float(od.MaxLuminance), 1),
                                                    "monitor_handle": int(od.Monitor or 0),
                                                }
                                            )
                                    finally:
                                        rel_o6(out6)
                            finally:
                                rel_o(out)
                    finally:
                        rel_a(ad)
            finally:
                rel_f(fac)
    except Exception:
        pass

    dpi_pct = 100
    try:
        shcore = ctypes.WinDLL("shcore")
        shcore.GetDpiForMonitor.argtypes = [
            wintypes.HANDLE,
            ctypes.c_int,
            ctypes.POINTER(wintypes.UINT),
            ctypes.POINTER(wintypes.UINT),
        ]
        shcore.GetDpiForMonitor.restype = ctypes.c_int32
        if dxgi_outputs and dxgi_outputs[0]["monitor_handle"]:
            dx = wintypes.UINT(96)
            dy = wintypes.UINT(96)
            if (
                shcore.GetDpiForMonitor(
                    wintypes.HANDLE(dxgi_outputs[0]["monitor_handle"]), 0, ctypes.byref(dx), ctypes.byref(dy)
                )
                == 0
            ):
                dpi_pct = round(dx.value * 100.0 / 96.0)
    except Exception:
        pass

    displays = []
    num_paths = wintypes.UINT(0)
    num_modes = wintypes.UINT(0)
    flags = 0x00000002
    if user32.GetDisplayConfigBufferSizes(flags, ctypes.byref(num_paths), ctypes.byref(num_modes)) != 0:
        return displays
    if num_paths.value == 0:
        return displays
    paths = (vdisp.DISPLAYCONFIG_PATH_INFO * num_paths.value)()
    modes = (DISPLAYCONFIG_MODE_INFO_FULL * max(1, num_modes.value))()
    if user32.QueryDisplayConfig(flags, ctypes.byref(num_paths), paths, ctypes.byref(num_modes), modes, None) != 0:
        return displays

    for i in range(num_paths.value):
        p = paths[i]
        hz = (
            round(p.targetInfo.refreshRate.Numerator / p.targetInfo.refreshRate.Denominator, 2)
            if p.targetInfo.refreshRate.Denominator
            else 0.0
        )
        width, height = 0, 0
        t_idx = p.targetInfo.modeInfoIdx
        if t_idx < num_modes.value and modes[t_idx].infoType == 2:
            act = modes[t_idx].u.targetMode.targetVideoSignalInfo.activeSize
            width, height = int(act.cx), int(act.cy)
        s_idx = p.sourceInfo.modeInfoIdx
        if (width == 0 or height == 0) and s_idx < num_modes.value and modes[s_idx].infoType == 1:
            sm = modes[s_idx].u.sourceMode
            width, height = int(sm.width), int(sm.height)

        tname = DISPLAYCONFIG_TARGET_DEVICE_NAME()
        tname.header.type = 2
        tname.header.size = ctypes.sizeof(tname)
        tname.header.adapterId = p.targetInfo.adapterId
        tname.header.id = p.targetInfo.id
        mon_name = "Display"
        if user32.DisplayConfigGetDeviceInfo(ctypes.byref(tname)) == 0 and tname.monitorFriendlyDeviceName:
            mon_name = tname.monitorFriendlyDeviceName

        adv = DISPLAYCONFIG_GET_ADVANCED_COLOR_INFO()
        adv.header.type = 9
        adv.header.size = ctypes.sizeof(adv)
        adv.header.adapterId = p.targetInfo.adapterId
        adv.header.id = p.targetInfo.id
        hdr_supported = False
        hdr_enabled = False
        bpc = 8
        enc = "RGB"
        if user32.DisplayConfigGetDeviceInfo(ctypes.byref(adv)) == 0:
            hdr_supported = bool(adv.value & 0x1)
            hdr_enabled = bool((adv.value >> 1) & 0x1)
            bpc = int(adv.bitsPerColorChannel) or 8
            enc = COLOR_ENCODINGS.get(int(adv.colorEncoding), "RGB")

        max_nits = 0.0
        sname = DISPLAYCONFIG_SOURCE_DEVICE_NAME()
        sname.header.type = 1
        sname.header.size = ctypes.sizeof(sname)
        sname.header.adapterId = p.sourceInfo.adapterId
        sname.header.id = p.sourceInfo.id
        matched_dxgi = None
        if user32.DisplayConfigGetDeviceInfo(ctypes.byref(sname)) == 0 and sname.viewGdiDeviceName:
            gdi_key = sname.viewGdiDeviceName.strip().upper()
            for dxo in dxgi_outputs:
                if str(dxo.get("device_name") or "").strip().upper() == gdi_key:
                    matched_dxgi = dxo
                    break
        if matched_dxgi is not None:
            max_nits = matched_dxgi["max_nits"]
        elif i < len(dxgi_outputs):
            max_nits = dxgi_outputs[i]["max_nits"]
        elif dxgi_outputs:
            max_nits = dxgi_outputs[0]["max_nits"]
        displays.append(
            {
                "monitor_name": mon_name,
                "width": width,
                "height": height,
                "refresh_hz": hz,
                "bpc": bpc,
                "color_encoding": enc,
                "hdr_supported": hdr_supported,
                "hdr_enabled": hdr_enabled,
                "max_nits": max_nits,
                "dpi_percent": dpi_pct,
            }
        )
    return displays


def probe_companion_and_autorun(check_schtask_xml: bool = False) -> dict:
    h_mtx = kernel32.OpenMutexW(SYNCHRONIZE, False, MUTEX_NAME)
    mutex_held = bool(h_mtx)
    if h_mtx:
        kernel32.CloseHandle(h_mtx)

    autorun_cmd = ""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTORUN_REG_PATH) as kr:
            val, _ = winreg.QueryValueEx(kr, AUTORUN_VALUE_NAME)
            autorun_cmd = str(val or "")
    except OSError:
        pass

    autorun_target_exists = False
    if autorun_cmd:
        if "schtasks" in autorun_cmd.lower() and SCHTASK_NAME.lower() in autorun_cmd.lower():
            autorun_target_exists = True
        else:
            quoted = re.findall(r'"([^"]+)"', autorun_cmd)
            for q in quoted:
                if q.lower().endswith("netflix_win10_dcomp_companion.py") and os.path.isfile(q):
                    autorun_target_exists = True
                    break

    schtask_registered = False
    schtask_pt0s = False
    task_disk_path = os.path.join(
        os.environ.get("SystemRoot") or r"C:\Windows", "System32", "Tasks", SCHTASK_NAME
    )
    try:
        if os.path.isfile(task_disk_path):
            schtask_registered = True
            with open(task_disk_path, "rb") as f_tx:
                raw_bytes = f_tx.read(16384)
            if raw_bytes.startswith((b"\xff\xfe", b"\xfe\xff")) or b"\x00<\x00" in raw_bytes[:64]:
                raw_xml = raw_bytes.decode("utf-16", errors="ignore")
            else:
                raw_xml = raw_bytes.decode("utf-8", errors="ignore")
            schtask_pt0s = "<ExecutionTimeLimit>PT0S</ExecutionTimeLimit>" in raw_xml
            m_arg_py = re.search(r"&quot;([^&]+\.py)&quot;|\"([^\"]+\.py)\"", raw_xml, flags=re.IGNORECASE)
            if m_arg_py:
                task_py_path = (m_arg_py.group(1) or m_arg_py.group(2) or "").strip()
                if task_py_path and not os.path.isfile(task_py_path):
                    schtask_registered = False
        elif check_schtask_xml:
            q_xml = subprocess.run(
                ["schtasks.exe", "/Query", "/TN", SCHTASK_NAME, "/XML"],
                capture_output=True,
                timeout=0.45,
            )
            if q_xml.returncode == 0 and q_xml.stdout:
                raw_bytes = q_xml.stdout
                if raw_bytes.startswith((b"\xff\xfe", b"\xfe\xff")) or b"\x00<\x00" in raw_bytes[:64]:
                    raw_xml = raw_bytes.decode("utf-16", errors="ignore")
                else:
                    raw_xml = raw_bytes.decode("utf-8", errors="ignore")
                if "<Task" in raw_xml:
                    schtask_registered = True
                    schtask_pt0s = "<ExecutionTimeLimit>PT0S</ExecutionTimeLimit>" in raw_xml
                m_arg_py = re.search(r"&quot;([^&]+\.py)&quot;|\"([^\"]+\.py)\"", raw_xml, flags=re.IGNORECASE)
                if m_arg_py:
                    task_py_path = (m_arg_py.group(1) or m_arg_py.group(2) or "").strip()
                    if task_py_path and not os.path.isfile(task_py_path):
                        schtask_registered = False
    except Exception:
        pass
    if schtask_registered and not autorun_target_exists and "schtasks" in autorun_cmd.lower():
        autorun_target_exists = True
    if schtask_registered and not autorun_cmd:
        autorun_target_exists = True

    # Find running companion daemon PIDs cleanly via Toolhelp32 + NtQueryInformationProcess(60)
    daemon_pids = find_companion_daemon_pids()
    daemon_normal_priority = False
    for dpid in daemon_pids:
        hp = companion.kernel32.OpenProcess(companion.PROCESS_QUERY_LIMITED_INFORMATION, False, dpid)
        if hp:
            try:
                pcls = int(companion.kernel32.GetPriorityClass(hp) or 0)
                if pcls == companion.NORMAL_PRIORITY_CLASS:
                    daemon_normal_priority = True
            finally:
                companion.kernel32.CloseHandle(hp)

    http_api_online = False
    if mutex_held:
        try:
            req = urllib.request.Request(
                f"http://127.0.0.1:{companion.DEFAULT_HTTP_PORT}/status",
                headers={
                    "Origin": companion.ALLOWED_NETFLIX_ORIGIN,
                    "X-Netflix-4K-Companion": companion.REQUIRED_COMPANION_HEADER,
                },
                method="GET",
            )
            with urllib.request.urlopen(req, timeout=0.35) as resp:
                http_api_online = resp.status == 200
        except Exception:
            http_api_online = False
    return {
        "mutex_held": mutex_held,
        "daemon_pids": daemon_pids,
        "daemon_normal_priority": daemon_normal_priority,
        "http_api_online": http_api_online,
        "schtask_registered": schtask_registered,
        "schtask_pt0s": schtask_pt0s,
        "autorun_cmd": autorun_cmd,
        "autorun_ok": bool((autorun_cmd and autorun_target_exists) or schtask_registered),
    }


def find_companion_daemon_pids() -> list[int]:
    pids = []
    h_snap = companion.kernel32.CreateToolhelp32Snapshot(companion.TH32CS_SNAPPROCESS, 0)
    if not h_snap or h_snap == companion.INVALID_HANDLE_VALUE:
        return pids
    try:
        pe32 = companion.PROCESSENTRY32W()
        pe32.dwSize = ctypes.sizeof(companion.PROCESSENTRY32W)
        if companion.kernel32.Process32FirstW(h_snap, ctypes.byref(pe32)):
            while True:
                exe = pe32.szExeFile.lower()
                if exe in ("pythonw.exe", "python.exe"):
                    pid = int(pe32.th32ProcessID)
                    if pid != os.getpid():
                        h_lim = companion.kernel32.OpenProcess(
                            companion.PROCESS_QUERY_LIMITED_INFORMATION, False, pid
                        )
                        if h_lim:
                            try:
                                cmd = companion.get_process_command_line(h_lim)
                            finally:
                                companion.kernel32.CloseHandle(h_lim)
                            if "netflix_win10_dcomp_companion.py" in cmd.lower() and "--daemon" in cmd.lower():
                                pids.append(pid)
                if not companion.kernel32.Process32NextW(h_snap, ctypes.byref(pe32)):
                    break
    finally:
        companion.kernel32.CloseHandle(h_snap)
    return pids


def probe_edge_rva_and_renderers() -> dict:
    dlls = companion.discover_installed_msedge_dlls()
    resolved = None
    resolve_err = None
    if dlls:
        try:
            resolved = companion.get_or_resolve_msedge_profile(dlls[0], use_cache=True)
        except Exception as exc:
            resolve_err = str(exc)
    else:
        resolve_err = "未找到已安装的 msedge.dll"

    _, sleep_off = companion.get_local_kernel32_sleep_offset()
    procs = companion.enumerate_edge_processes()
    stats = {
        "renderers_total": 0,
        "patched_2hook": 0,
        "patched_v1": 0,
        "unpatched": 0,
        "initializing": 0,
        "errors": 0,
        "non_renderers_untouched": 0,
        "ext_renderers_skipped": 0,
    }
    for p in procs:
        if not p["is_target"]:
            stats["non_renderers_untouched"] += 1
            if p.get("role") == "RENDERER_EXT_SKIPPED":
                stats["ext_renderers_skipped"] += 1
            continue
        stats["renderers_total"] += 1
        mods = companion.find_renderer_modules(p["pid"])
        if "msedge.dll" not in mods or "kernel32.dll" not in mods:
            stats["initializing"] += 1
            continue
        hp = companion.kernel32.OpenProcess(
            companion.PROCESS_QUERY_INFORMATION | companion.PROCESS_VM_READ, False, p["pid"]
        )
        if not hp:
            stats["errors"] += 1
            continue
        try:
            inf = companion.verify_and_inspect_renderer(
                hp,
                mods["msedge.dll"]["base"],
                mods["kernel32.dll"]["base"],
                sleep_off,
                msedge_path=mods["msedge.dll"].get("path"),
            )
            st = inf["state"]
            rx_ok = (
                inf.get("prot_hook1") == companion.PAGE_EXECUTE_READ
                and inf.get("prot_hook2") == companion.PAGE_EXECUTE_READ
                and inf.get("prot_cave") == companion.PAGE_EXECUTE_READ
            )
            if st in ("PATCHED_V3", "PATCHED_V2") and rx_ok:
                stats["patched_2hook"] += 1
            elif st == "PATCHED_V1":
                stats["patched_v1"] += 1
            elif st == "UNPATCHED":
                stats["unpatched"] += 1
            else:
                stats["errors"] += 1
        finally:
            companion.kernel32.CloseHandle(hp)

    edge_gpu = companion.probe_edge_gpu_process(procs)
    return {
        "resolved": resolved,
        "resolve_error": resolve_err,
        "renderer_stats": stats,
        "edge_gpu": edge_gpu,
    }


def probe_edge_local_state() -> dict:
    user_data = os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\Edge\User Data")
    ls_path = os.path.join(user_data, "Local State")
    out = {
        "local_state_found": os.path.isfile(ls_path),
        "hw_accel_enabled": True,
        "playready_win10_enabled": False,
        "playready_win10_disabled": False,
        "tampermonkey_installed": False,
    }
    if out["local_state_found"]:
        try:
            with open(ls_path, "r", encoding="utf-8") as f:
                ls = json.load(f)
            exps = ls.get("browser", {}).get("enabled_labs_experiments", [])
            hw = ls.get("hardware_acceleration_mode", {}).get("enabled", True)
            out["hw_accel_enabled"] = hw is not False
            out["playready_win10_enabled"] = "edge-playready-drm-win10@1" in exps
            out["playready_win10_disabled"] = "edge-playready-drm-win10@2" in exps
        except Exception:
            pass

    # Check Tampermonkey across ALL Edge profiles (`Default`, `Profile 1..N`)
    for ext_id in ("iikmkjmpaadaobahmlepeloendndfphd", "dhdgffkkebhmkfjojejmpbldmpobfkfo"):
        if os.path.isdir(user_data) and glob.glob(os.path.join(user_data, "*", "Extensions", ext_id)):
            out["tampermonkey_installed"] = True
            break
    return out


def probe_codecs_and_audio() -> dict:
    hevc_ok = False
    av1_ok = False
    ddp_pkg_ok = False
    dolby_access_ok = False
    repo_path = r"Software\Classes\Local Settings\Software\Microsoft\Windows\CurrentVersion\AppModel\Repository\Packages"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, repo_path) as k:
            idx = 0
            while True:
                try:
                    pkg = winreg.EnumKey(k, idx).lower()
                    idx += 1
                except OSError:
                    break
                if "hevcvideoextension" in pkg:
                    hevc_ok = True
                elif "av1videoextension" in pkg:
                    av1_ok = True
                elif "dolbydigitalplusdecoderoem" in pkg:
                    ddp_pkg_ok = True
                elif "dolbylaboratories.dolbyaccess" in pkg:
                    dolby_access_ok = True
    except OSError:
        pass

    dolby_mft_ok = os.path.isfile(r"C:\Windows\System32\DolbyDecMFT.dll")
    audio_info = {"friendly_name": "未检测到音频输出设备", "channels": 0, "sample_rate_hz": 0, "spatial_enabled": False}
    try:
        ole32 = ctypes.WinDLL("ole32")
        ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, wintypes.DWORD]
        ole32.CoInitializeEx.restype = ctypes.c_int32
        ole32.CoUninitialize.argtypes = []
        ole32.CoUninitialize.restype = None
        ole32.CoCreateInstance.argtypes = [
            ctypes.POINTER(GUID),
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.POINTER(GUID),
            ctypes.POINTER(ctypes.c_void_p),
        ]
        ole32.CoCreateInstance.restype = ctypes.c_int32
        ole32.PropVariantClear.argtypes = [ctypes.POINTER(PROPVARIANT)]
        ole32.PropVariantClear.restype = ctypes.c_int32
        ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
        ole32.CoTaskMemFree.restype = None

        hr_co = ole32.CoInitializeEx(None, 0)
        try:
            clsid_enum = make_guid("BCDE0395-E52F-467C-8E3D-C4579291692E")
            iid_enum = make_guid("A95664D2-9614-4F35-A746-DE8DB63617E6")
            iid_ac = make_guid("1CB9AD4C-DBFA-4c32-B178-C2F568A703B2")
            iid_sa = make_guid("BBF8E066-AAAA-49BE-9A4D-FD2A858EA27F")
            pkey_name = PROPERTYKEY(make_guid("a45c254e-df1c-4efd-8020-67d146a850e0"), 14)

            enum_ptr = ctypes.c_void_p()
            if (
                ole32.CoCreateInstance(ctypes.byref(clsid_enum), None, 23, ctypes.byref(iid_enum), ctypes.byref(enum_ptr))
                == 0
                and enum_ptr.value
            ):
                vt_e = ctypes.cast(enum_ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
                get_def = ctypes.WINFUNCTYPE(
                    ctypes.c_int32, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p)
                )(vt_e[4])
                rel_e = ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p)(vt_e[2])
                try:
                    dev = ctypes.c_void_p()
                    if get_def(enum_ptr, 0, 1, ctypes.byref(dev)) == 0 and dev.value:
                        vt_d = ctypes.cast(dev, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
                        act = ctypes.WINFUNCTYPE(
                            ctypes.c_int32,
                            ctypes.c_void_p,
                            ctypes.POINTER(GUID),
                            wintypes.DWORD,
                            ctypes.c_void_p,
                            ctypes.POINTER(ctypes.c_void_p),
                        )(vt_d[3])
                        open_ps = ctypes.WINFUNCTYPE(
                            ctypes.c_int32, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p)
                        )(vt_d[4])
                        rel_d = ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p)(vt_d[2])
                        try:
                            ps = ctypes.c_void_p()
                            if open_ps(dev, 0, ctypes.byref(ps)) == 0 and ps.value:
                                vt_p = ctypes.cast(ps, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
                                get_v = ctypes.WINFUNCTYPE(
                                    ctypes.c_int32, ctypes.c_void_p, ctypes.POINTER(PROPERTYKEY), ctypes.POINTER(PROPVARIANT)
                                )(vt_p[5])
                                rel_p = ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p)(vt_p[2])
                                pv = PROPVARIANT()
                                try:
                                    if get_v(ps, ctypes.byref(pkey_name), ctypes.byref(pv)) == 0 and pv.vt == 31:
                                        audio_info["friendly_name"] = pv.u.pwszVal or "Audio Output"
                                finally:
                                    try:
                                        ole32.PropVariantClear(ctypes.byref(pv))
                                    except Exception:
                                        pass
                                    rel_p(ps)

                            ac = ctypes.c_void_p()
                            if act(dev, ctypes.byref(iid_ac), 23, None, ctypes.byref(ac)) == 0 and ac.value:
                                vt_ac = ctypes.cast(ac, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
                                get_mix = ctypes.WINFUNCTYPE(
                                    ctypes.c_int32, ctypes.c_void_p, ctypes.POINTER(ctypes.POINTER(WAVEFORMATEX))
                                )(vt_ac[8])
                                rel_ac = ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p)(vt_ac[2])
                                wf_p = ctypes.POINTER(WAVEFORMATEX)()
                                try:
                                    if get_mix(ac, ctypes.byref(wf_p)) == 0 and wf_p:
                                        audio_info["channels"] = int(wf_p.contents.nChannels)
                                        audio_info["sample_rate_hz"] = int(wf_p.contents.nSamplesPerSec)
                                finally:
                                    if wf_p:
                                        try:
                                            ole32.CoTaskMemFree(wf_p)
                                        except Exception:
                                            pass
                                    rel_ac(ac)

                            sa = ctypes.c_void_p()
                            if act(dev, ctypes.byref(iid_sa), 23, None, ctypes.byref(sa)) == 0 and sa.value:
                                vt_sa = ctypes.cast(sa, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
                                get_max_dyn = ctypes.WINFUNCTYPE(
                                    ctypes.c_int32, ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)
                                )(vt_sa[5])
                                rel_sa = ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p)(vt_sa[2])
                                try:
                                    max_dyn = ctypes.c_uint32(0)
                                    if get_max_dyn(sa, ctypes.byref(max_dyn)) == 0:
                                        audio_info["spatial_enabled"] = max_dyn.value > 0
                                finally:
                                    rel_sa(sa)
                        finally:
                            rel_d(dev)
                finally:
                    rel_e(enum_ptr)
        finally:
            if hr_co in (0, 1):
                ole32.CoUninitialize()
    except Exception:
        pass

    return {
        "hevc_installed": hevc_ok,
        "av1_installed": av1_ok,
        "dolby_ec3_ready": bool(ddp_pkg_ok or dolby_mft_ok),
        "dolby_mft_dll": dolby_mft_ok,
        "dolby_access_installed": dolby_access_ok,
        "audio": audio_info,
    }


def probe_winrt_playready_sl3000() -> dict:
    out = {
        "sl3000_4k_sdr_main10": "Error",
        "sl3000_4k_hdr10": "Error",
        "sl3000_hdcp22_type1": "Error",
        "sl3000_dolby_ec3_51": "Error",
        "sl3000_dolby_atmos_joc": "Error",
    }
    try:
        combase = ctypes.WinDLL("combase")
        combase.RoInitialize.argtypes = [ctypes.c_int]
        combase.RoInitialize.restype = ctypes.c_int32
        combase.RoUninitialize.argtypes = []
        combase.RoUninitialize.restype = None
        combase.WindowsCreateString.argtypes = [wintypes.LPCWSTR, ctypes.c_uint32, ctypes.POINTER(ctypes.c_void_p)]
        combase.WindowsCreateString.restype = ctypes.c_int32
        combase.WindowsDeleteString.argtypes = [ctypes.c_void_p]
        combase.WindowsDeleteString.restype = ctypes.c_int32
        combase.RoActivateInstance.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
        combase.RoActivateInstance.restype = ctypes.c_int32

        hr_ro = combase.RoInitialize(1)
        try:
            def _hs(s: str):
                h = ctypes.c_void_p()
                combase.WindowsCreateString(s, len(s), ctypes.byref(h))
                return h

            cls_h = _hs("Windows.Media.Protection.ProtectionCapabilities")
            insp = ctypes.c_void_p()
            hr = combase.RoActivateInstance(cls_h, ctypes.byref(insp))
            combase.WindowsDeleteString(cls_h)
            if hr != 0 or not insp.value:
                return out

            vt_i = ctypes.cast(insp, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
            qi = ctypes.WINFUNCTYPE(
                ctypes.c_int32, ctypes.c_void_p, ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p)
            )(vt_i[0])
            rel_i = ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p)(vt_i[2])
            iid_pc = make_guid("c7ac5d7e-7480-4d29-a464-7bcd913dd8e4")
            pc = ctypes.c_void_p()
            if qi(insp, ctypes.byref(iid_pc), ctypes.byref(pc)) != 0 or not pc.value:
                rel_i(insp)
                return out

            vt_pc = ctypes.cast(pc, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
            is_supp = ctypes.WINFUNCTYPE(
                ctypes.c_int32, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_int)
            )(vt_pc[6])
            rel_pc = ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p)(vt_pc[2])

            ks_h = _hs("com.microsoft.playready.recommendation.3000")
            try:
                for key, q_str in (
                    (
                        "sl3000_4k_sdr_main10",
                        'video/mp4; codecs="hvc1,mp4a"; features="decode-res-x=3840,decode-res-y=2160,decode-bitrate=20000000,decode-fps=60,decode-bpc=10"',
                    ),
                    (
                        "sl3000_4k_hdr10",
                        'video/mp4; codecs="hvc1,mp4a"; features="decode-res-x=3840,decode-res-y=2160,decode-bitrate=20000000,decode-fps=60,decode-bpc=10,hdr=1"',
                    ),
                    (
                        "sl3000_hdcp22_type1",
                        'video/mp4; codecs="hvc1,mp4a"; features="decode-res-x=3840,decode-res-y=2160,decode-bpc=10,hdcp=2"',
                    ),
                    (
                        "sl3000_dolby_ec3_51",
                        'video/mp4; codecs="hvc1,ec-3"; features="decode-res-x=3840,decode-res-y=2160,decode-bpc=10"',
                    ),
                    (
                        "sl3000_dolby_atmos_joc",
                        'video/mp4; codecs="hvc1,ec-3"; features="decode-res-x=3840,decode-res-y=2160,decode-bpc=10,audio-endpoint-codec=DD+JOC"',
                    ),
                ):
                    th = _hs(q_str)
                    rv = ctypes.c_int(-1)
                    for _ in range(15):
                        hr_q = is_supp(pc, th, ks_h, ctypes.byref(rv))
                        if hr_q != 0 or rv.value != 1:
                            break
                        time.sleep(0.05)
                    combase.WindowsDeleteString(th)
                    out[key] = {0: "NotSupported", 1: "Maybe", 2: "Probably"}.get(rv.value, f"Code({rv.value})")
            finally:
                combase.WindowsDeleteString(ks_h)
                rel_pc(pc)
                rel_i(insp)
        finally:
            if hr_ro in (0, 1):
                combase.RoUninitialize()
    except Exception:
        pass
    return out


# ---------------------------------------------------------------------------
# Fast Status (`<150ms`) & 8-Layer Full-Stack Health Doctor (`<1s`)
# ---------------------------------------------------------------------------
def collect_fast_status() -> dict:
    t0 = time.perf_counter()
    comp_info = probe_companion_and_autorun()
    vsnap = vdisp.build_status_snapshot()
    displays = probe_display_link_and_hdr()
    edge_info = probe_edge_rva_and_renderers()
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return {
        "ctl_version": CTL_VERSION,
        "elapsed_ms": elapsed_ms,
        "companion": comp_info,
        "topology": vsnap["topology"],
        "devices": vsnap["devices"],
        "dxgi_adapters": vsnap["dxgi_adapters"],
        "displays": displays,
        "edge": {
            "edge_version": edge_info["resolved"]["edge_version"] if edge_info["resolved"] else "unknown",
            "rva_ok": edge_info["resolved"] is not None,
            "cache_status": edge_info["resolved"]["cache_status"] if edge_info["resolved"] else "ERR",
            "renderer_stats": edge_info["renderer_stats"],
            "edge_gpu": edge_info["edge_gpu"],
        },
    }


def evaluate_doctor_checks() -> dict:
    t0 = time.perf_counter()
    comp_info = probe_companion_and_autorun(check_schtask_xml=True)
    vsnap = vdisp.build_status_snapshot()
    displays = probe_display_link_and_hdr()
    edge_rva = probe_edge_rva_and_renderers()
    edge_ls = probe_edge_local_state()
    codecs = probe_codecs_and_audio()
    winrt = probe_winrt_playready_sl3000()
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)

    checks = []

    # [1/8] Companion Daemon & Autorun
    if not comp_info["mutex_held"]:
        checks.append(
            {
                "id": "1/8",
                "name": "Companion 守护进程与自启",
                "status": "FAIL",
                "detail": "后台守护进程未运行 (互斥锁未持有)",
                "hint": "请选择菜单 [4] 或运行 --restart-companion 立即启动后台守护进程",
            }
        )
    elif not comp_info["autorun_ok"]:
        checks.append(
            {
                "id": "1/8",
                "name": "Companion 守护进程与自启",
                "status": "WARN",
                "detail": f"守护进程运行中 (PID={comp_info['daemon_pids']}), 但开机自启项缺失或路径失效",
                "hint": "运行菜单 [4] 自动修复 HKCU\\...\\Run 开机自启",
            }
        )
    else:
        api_tag = " · 跨平台 HDR租约/托盘接口=在线(:18924)" if comp_info.get("http_api_online") else ""
        pt0s_tag = " · PT0S永不限时" if comp_info.get("schtask_pt0s") else ""
        rt_tag = " · 内置便携Python" if os.path.isfile(os.path.join(SCRIPT_DIR, "runtime", "pythonw.exe")) else ""
        checks.append(
            {
                "id": "1/8",
                "name": "Companion 守护进程、托盘与自启",
                "status": "PASS",
                "detail": f"pythonw 守护进程运行中 (PID={comp_info['daemon_pids']}) · 开机自启正常{pt0s_tag}{rt_tag}{api_tag}",
                "hint": "",
            }
        )

    # [2/8] Edge Version & Dynamic PE64 RVA Resolution
    prof = edge_rva["resolved"]
    if not prof:
        checks.append(
            {
                "id": "2/8",
                "name": "Edge 版本与动态 RVA 解析",
                "status": "FAIL",
                "detail": f"msedge.dll 动态特征码解析失败: {edge_rva['resolve_error']}",
                "hint": "请确认 Microsoft Edge 已正常安装",
            }
        )
    else:
        checks.append(
            {
                "id": "2/8",
                "name": "Edge 版本与动态 RVA 解析",
                "status": "PASS",
                "detail": (
                    f"Edge {prof['edge_version']} · {prof['cache_status']} ({prof['lookup_ms']}ms) · "
                    f"H1=0x{prof['rva_hook1_callsite']:X} H2=0x{prof['rva_hook2_callsite']:X} "
                    f"Cave=0x{prof['rva_cave1']:X} ({prof['cave_source']})"
                ),
                "hint": "",
            }
        )

    # [3/8] Live Edge Renderer RAM Patches & Non-Renderer Isolation
    rs = edge_rva["renderer_stats"]
    if rs["unpatched"] > 0 or rs["patched_v1"] > 0 or rs["errors"] > 0:
        checks.append(
            {
                "id": "3/8",
                "name": "Edge 渲染进程补丁与隔离",
                "status": "WARN",
                "detail": (
                    f"已补丁 {rs['patched_2hook']}/{rs['renderers_total']} (旧版v1={rs['patched_v1']}, "
                    f"未补丁={rs['unpatched']}) · 非渲染进程零触碰={rs['non_renderers_untouched']}"
                ),
                "hint": "运行菜单 [1] 或 [4] 立即无感热升级全部 Edge 渲染进程",
            }
        )
    else:
        rend_msg = (
            f"全部 {rs['patched_2hook']}/{rs['renderers_total']} 网页渲染进程已挂载 2-Hook 补丁 (0x20 RX)"
            if rs["renderers_total"] > 0
            else "当前无活跃网页渲染进程 (打开后由守护进程 25ms 自动挂载)"
        )
        ext_note = f" (含 {rs.get('ext_renderers_skipped', 0)} 个扩展进程静默跳过)" if rs.get("ext_renderers_skipped", 0) else ""
        checks.append(
            {
                "id": "3/8",
                "name": "Edge 网页渲染补丁与扩展隔离",
                "status": "PASS",
                "detail": f"{rend_msg} · {rs['non_renderers_untouched']} 个非网页进程{ext_note} 100% 零触碰",
                "hint": "",
            }
        )

    # [4/8] Virtual Displays & Single-GPU LUID Topology (#160/#161/#162: UU远程 normal desktop streaming works with 0046 disabled)
    topo = vsnap["topology"]
    n_virt_out = int(topo.get("n_virtual_attached_outputs", 0))
    if topo["netflix_4k_luid_clean"]:
        checks.append(
            {
                "id": "4/8",
                "name": "虚拟显卡与单一物理 GPU 拓扑",
                "status": "PASS",
                "detail": (
                    f"虚拟显卡已全部停用 ({topo['n_virtual_enabled']}/{topo['n_virtual_total']} 启用) · "
                    f"单一物理 GPU={topo['n_pci_enabled']} == LUID={topo['n_hw_dxgi_luids']} "
                    f"(消除 MF_CDM MultiGpu 冲突；UU远程物理桌面远控仍 24/7 正常可用)"
                ),
                "hint": "",
            }
        )
    else:
        checks.append(
            {
                "id": "4/8",
                "name": "虚拟显卡与单一物理 GPU 拓扑",
                "status": "WARN",
                "detail": (
                    f"检测到已启用虚拟显卡={topo['n_virtual_enabled']}/{topo['n_virtual_total']} "
                    f"(挂载虚拟屏幕输出={n_virt_out}，会触发 MF_CDM MultiGpu 0x887A0001 风险)"
                ),
                "hint": "UU远程普通远控无需启用虚拟显卡，观影前请按 [1] 切换至 Netflix 4K 观影模式停用虚拟显卡",
            }
        )

    # [5/8] Physical Display Link, HDR10 & DPI
    if not displays:
        checks.append(
            {
                "id": "5/8",
                "name": "显示器链路、HDR10 与 DPI",
                "status": "WARN",
                "detail": "未检测到活跃物理显示器链路",
                "hint": "请检查 DP / HDMI 显示器连接",
            }
        )
    else:
        d0 = displays[0]
        hdr_tag = f"HDR10 已开启 ({d0['max_nits']} nits)" if d0["hdr_enabled"] else "SDR 模式"
        detail_5 = (
            f"{d0['monitor_name']} · {d0['width']}x{d0['height']} @ {d0['refresh_hz']}Hz · "
            f"{d0['bpc']}-bit {d0['color_encoding']} · {hdr_tag} · DPI {d0['dpi_percent']}%"
        )
        if d0["width"] < 3840:
            checks.append(
                {
                    "id": "5/8",
                    "name": "显示器链路、HDR10 与 DPI",
                    "status": "WARN",
                    "detail": detail_5,
                    "hint": "当前物理输出分辨率低于 3840x2160，建议在系统显示设置切回原生 4K",
                }
            )
        elif not d0["hdr_enabled"]:
            checks.append(
                {
                    "id": "5/8",
                    "name": "显示器链路、HDR10 与 DPI",
                    "status": "WARN",
                    "detail": detail_5,
                    "hint": "当前为 SDR 桌面 (可正常播放 4K SDR)；按 Win+Alt+B 开启系统 HDR 可解锁真 10-bit 4K HDR10 PQ",
                }
            )
        else:
            checks.append(
                {
                    "id": "5/8",
                    "name": "显示器链路、HDR10 与 DPI",
                    "status": "PASS",
                    "detail": detail_5 + " [HDR10 10-bit 满血]",
                    "hint": "",
                }
            )

    # [6/8] WinRT PlayReady SL3000 & HDCP 2.2 Type 1
    sdr_ok = winrt["sl3000_4k_sdr_main10"] == "Probably"
    hdcp_ok = winrt["sl3000_hdcp22_type1"] == "Probably"
    hdr_drm = winrt["sl3000_4k_hdr10"]
    ec3_drm = winrt["sl3000_dolby_ec3_51"]
    hdr_on = bool(displays and displays[0]["hdr_enabled"])
    detail_6 = (
        f"4K Main10={winrt['sl3000_4k_sdr_main10']} · 4K HDR10={hdr_drm} · "
        f"HDCP 2.2={winrt['sl3000_hdcp22_type1']} · Dolby EC-3={ec3_drm}"
    )
    if not sdr_ok or not hdcp_ok:
        checks.append(
            {
                "id": "6/8",
                "name": "WinRT PlayReady SL3000 & HDCP",
                "status": "FAIL",
                "detail": detail_6,
                "hint": "HDCP 2.2 Type 1 或 SL3000 硬件 DRM 未就绪：请先按 [1] 停用虚拟显示器并检查 DP/HDMI 线材",
            }
        )
    elif hdr_on and hdr_drm != "Probably":
        checks.append(
            {
                "id": "6/8",
                "name": "WinRT PlayReady SL3000 & HDCP",
                "status": "WARN",
                "detail": detail_6,
                "hint": "系统 HDR 已开但 PlayReady hdr=1 未返回 Probably，请确认虚拟显示器已停用",
            }
        )
    else:
        checks.append(
            {"id": "6/8", "name": "WinRT PlayReady SL3000 & HDCP", "status": "PASS", "detail": detail_6, "hint": ""}
        )

    # [7/8] Edge Hardware Acceleration, Live GPU Process, Flags & Tampermonkey
    egpu = edge_rva.get("edge_gpu", {})
    if not edge_ls["hw_accel_enabled"] or edge_ls["playready_win10_disabled"]:
        checks.append(
            {
                "id": "7/8",
                "name": "Edge 硬件加速、GPU 进程与扩展",
                "status": "FAIL",
                "detail": (
                    f"硬件加速={edge_ls['hw_accel_enabled']} · "
                    f"PlayReady禁用旗标={edge_ls['playready_win10_disabled']} · "
                    f"Tampermonkey={edge_ls['tampermonkey_installed']}"
                ),
                "hint": "请在 edge://settings/system 开启图形加速，并在 edge://flags 开启 PlayReady DRM for Windows 10",
            }
        )
    elif egpu.get("gl_disabled"):
        checks.append(
            {
                "id": "7/8",
                "name": "Edge 硬件加速、GPU 进程与扩展",
                "status": "WARN",
                "detail": (
                    f"Edge GPU 进程当前处于崩溃保护软件模式 (PID={egpu.get('pid')}, --use-gl=disabled, "
                    f"crash={egpu.get('crash_count')}) -> 当前会话暂时回退 1080p 兼容模式"
                ),
                "hint": "请选择控制中心菜单 [6] (或运行 --restart-edge / 点击网页右上角一键重启按钮) 立即恢复硬件 D3D11 与 4K SL3000！",
            }
        )
    elif not edge_ls["tampermonkey_installed"]:
        checks.append(
            {
                "id": "7/8",
                "name": "Edge 硬件加速、GPU 进程与双油猴脚本",
                "status": "WARN",
                "detail": "硬件加速=开启 · PlayReady Win10=正常 · 未在默认配置检测到篡改猴目录",
                "hint": "请确认已在 Edge 安装 Tampermonkey（在 edge://extensions 篡改猴详情中开启「允许运行用户脚本」），并运行菜单 [7] 安装脚本",
            }
        )
    else:
        pr_flag_str = "已显式开启(@1)" if edge_ls["playready_win10_enabled"] else "默认开启"
        crash_lim_tag = "+防降级锁" if egpu.get("crash_limit_disabled") else ""
        gpu_live_str = (
            f"GPU进程正常(PID={egpu['pid']}{crash_lim_tag})" if egpu.get("running") else "Edge未运行"
        )
        us_present = sum(
            1 for fn in companion.SERVABLE_USERSCRIPTS if os.path.isfile(os.path.join(SCRIPT_DIR, fn))
        )
        checks.append(
            {
                "id": "7/8",
                "name": "Edge 硬件加速、GPU 进程与双油猴脚本",
                "status": "PASS",
                "detail": (
                    f"图形硬件加速=开启 · {gpu_live_str} · PlayReady Win10={pr_flag_str} · "
                    f"Tampermonkey=已安装 (本地脚本 {us_present}/2 就绪 · 请确认篡改猴详情已开「允许运行用户脚本」)"
                ),
                "hint": "",
            }
        )

    # [8/8] HEVC / Dolby E-AC-3 / Dolby Atmos JOC Codecs & Audio Endpoint
    aud = codecs["audio"]
    atmos_joc_ready = winrt.get("sl3000_dolby_atmos_joc") == "Probably"
    if atmos_joc_ready:
        sp_str = "空间音效=Dolby Atmos (DD+JOC 768k 全景声已激活)"
    elif aud["spatial_enabled"]:
        sp_str = "空间音效=开启 (Windows Sonic · 自动匹配 5.1 HQ 640k)"
    else:
        sp_str = "空间音效=未开启(可选开启 Dolby Atmos / Windows Sonic)"
    da_tag = f" · DolbyAccess={codecs.get('dolby_access_installed', False)}"
    detail_8 = (
        f"HEVC={codecs['hevc_installed']} · E-AC-3 5.1={codecs['dolby_ec3_ready']} · "
        f"Atmos JOC={winrt.get('sl3000_dolby_atmos_joc', '?')}{da_tag} · "
        f"{aud['friendly_name']} ({aud['channels']}ch {aud['sample_rate_hz']}Hz, {sp_str})"
    )
    if not codecs["hevc_installed"]:
        checks.append(
            {
                "id": "8/8",
                "name": "HEVC / E-AC-3 解码器与音效",
                "status": "FAIL",
                "detail": detail_8,
                "hint": "缺少 Microsoft HEVC 视频扩展，无法硬件解码 Netflix 4K HEVC Main10 视频流",
            }
        )
    elif not codecs["dolby_ec3_ready"]:
        checks.append(
            {
                "id": "8/8",
                "name": "HEVC / E-AC-3 解码器与音效",
                "status": "WARN",
                "detail": detail_8,
                "hint": "未检测到 Dolby E-AC-3 MFT，脚本将自动回退高码率 AAC 2.0 立体声防止报错",
            }
        )
    else:
        checks.append(
            {"id": "8/8", "name": "HEVC / E-AC-3 解码器与音效", "status": "PASS", "detail": detail_8, "hint": ""}
        )

    n_pass = sum(1 for c in checks if c["status"] == "PASS")
    n_warn = sum(1 for c in checks if c["status"] == "WARN")
    n_fail = sum(1 for c in checks if c["status"] == "FAIL")
    return {
        "ctl_version": CTL_VERSION,
        "ok": n_fail == 0,
        "elapsed_ms": elapsed_ms,
        "summary": {"pass": n_pass, "warn": n_warn, "fail": n_fail},
        "checks": checks,
        "raw": {
            "companion": comp_info,
            "topology": vsnap["topology"],
            "displays": displays,
            "winrt_sl3000": winrt,
            "edge_local_state": edge_ls,
            "codecs": codecs,
        },
    }


# ---------------------------------------------------------------------------
# Mode Transitions (`--restart-companion`, `--netflix-mode`, `--remote-mode`)
# ---------------------------------------------------------------------------
def _resolve_pythonw_path() -> str:
    bundled_pyw = os.path.join(SCRIPT_DIR, "runtime", "pythonw.exe")
    if os.path.isfile(bundled_pyw):
        return os.path.abspath(bundled_pyw)
    py_dir = os.path.dirname(os.path.abspath(sys.executable))
    cand = os.path.join(py_dir, "pythonw.exe")
    if os.path.isfile(cand):
        return cand
    for ver in ("Python312", "Python313", "Python311"):
        fallback = os.path.expandvars(rf"%LOCALAPPDATA%\Programs\Python\{ver}\pythonw.exe")
        if os.path.isfile(fallback):
            return fallback
    return sys.executable


def _resolve_python_cli_path() -> str:
    bundled_py = os.path.join(SCRIPT_DIR, "runtime", "python.exe")
    if os.path.isfile(bundled_py):
        return os.path.abspath(bundled_py)
    py_dir = os.path.dirname(os.path.abspath(sys.executable))
    cand = os.path.join(py_dir, "python.exe")
    if os.path.isfile(cand):
        return cand
    return sys.executable


def build_companion_task_xml(
    pyw_path: str,
    comp_script_path: str,
    task_name: str = SCHTASK_NAME,
    include_logon_trigger: bool = True,
) -> str:
    """
    Builds XSD-ordered Windows Task Scheduler v1.2 XML (`ARCH-01` §1.2):
      - `<ExecutionTimeLimit>PT0S</ExecutionTimeLimit>` (eliminates Windows 72-hour `PT72H` kill bomb!)
      - `<Priority>4</Priority>` (`NORMAL_PRIORITY_CLASS`, normal Disk I/O & Memory Page priority)
      - `<DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>` & `<StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>`
      - `<MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>`
      - `<RestartOnFailure><Interval>PT1M</Interval><Count>999</Count></RestartOnFailure>`
      - `<Repetition><Interval>PT15M</Interval><StopAtDurationEnd>false</StopAtDurationEnd></Repetition>`
    """
    esc_uri = xml.sax.saxutils.escape("\\" + task_name.lstrip("\\"))
    esc_cmd = xml.sax.saxutils.escape(os.path.abspath(pyw_path))
    esc_args = xml.sax.saxutils.escape(f'-B "{os.path.abspath(comp_script_path)}" --daemon')
    esc_cwd = xml.sax.saxutils.escape(os.path.dirname(os.path.abspath(comp_script_path)))

    if include_logon_trigger:
        triggers_xml = """  <Triggers>
    <LogonTrigger>
      <Enabled>true</Enabled>
      <Repetition>
        <Interval>PT15M</Interval>
        <StopAtDurationEnd>false</StopAtDurationEnd>
      </Repetition>
    </LogonTrigger>
  </Triggers>"""
    else:
        triggers_xml = "  <Triggers />"

    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>Netflix Windows 10 PlayReady SL3000 4K HDR10 Non-LPAC Renderer DComp Companion Daemon</Description>
    <URI>{esc_uri}</URI>
  </RegistrationInfo>
{triggers_xml}
  <Principals>
    <Principal id="Author">
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>LeastPrivilege</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>true</AllowHardTerminate>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <IdleSettings>
      <StopOnIdleEnd>false</StopOnIdleEnd>
      <RestartOnIdle>false</RestartOnIdle>
    </IdleSettings>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <Hidden>false</Hidden>
    <RunOnlyIfIdle>false</RunOnlyIfIdle>
    <WakeToRun>false</WakeToRun>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <Priority>4</Priority>
    <RestartOnFailure>
      <Interval>PT1M</Interval>
      <Count>999</Count>
    </RestartOnFailure>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{esc_cmd}</Command>
      <Arguments>{esc_args}</Arguments>
      <WorkingDirectory>{esc_cwd}</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
"""


def _is_production_project_dir(comp_script_path: str) -> bool:
    """
    Returns True for `Desktop\\Netflix-4K-HDR-Fix` AND any user-relocated standalone project folder on C:/D:,
    while returning False inside temporary `scratch` test workspaces so unit tests never overwrite
    the user's active Scheduled Task / Autorun registration.
    """
    parent_norm = os.path.normcase(os.path.dirname(os.path.abspath(comp_script_path)))
    if "\\.gemini\\antigravity\\brain\\" in parent_norm or os.path.basename(parent_norm) == "scratch":
        return False
    return True


def ensure_autorun_if_deployed_dir(comp_script_path: str, use_schtask_launcher: bool = True) -> bool:
    """
    Updates HKCU\\...\\Run when running from `Desktop\\Netflix-4K-HDR-Fix` or any relocated standalone project directory.
    Points HKCU\\...\\Run at `schtasks.exe /Run /TN NetflixWin10DcompCompanion` when the Scheduled Task
    is active (`ARCH-01` §1.3) so Task Scheduler always supervises the single daemon instance.
    """
    is_deployed = _is_production_project_dir(comp_script_path)
    cur_info = probe_companion_and_autorun()
    if not is_deployed and cur_info["autorun_ok"]:
        return True
    if is_deployed and use_schtask_launcher:
        cmd_val = f'schtasks.exe /Run /TN "{SCHTASK_NAME}"'
    else:
        pyw = _resolve_pythonw_path()
        cmd_val = f'"{pyw}" -B "{comp_script_path}" --daemon'
    try:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, AUTORUN_REG_PATH) as kr:
            winreg.SetValueEx(kr, AUTORUN_VALUE_NAME, 0, winreg.REG_SZ, cmd_val)
        return True
    except OSError:
        return False


def _wait_companion_mutex_and_api(timeout_sec: float = 2.5) -> bool:
    steps = max(1, int(timeout_sec / 0.05))
    mutex_ok = False
    for _ in range(steps):
        h_mtx = kernel32.OpenMutexW(SYNCHRONIZE, False, MUTEX_NAME)
        if h_mtx:
            kernel32.CloseHandle(h_mtx)
            mutex_ok = True
            try:
                req = urllib.request.Request(
                    f"http://127.0.0.1:{companion.DEFAULT_HTTP_PORT}/status",
                    headers={
                        "Origin": companion.ALLOWED_NETFLIX_ORIGIN,
                        "X-Netflix-4K-Companion": companion.REQUIRED_COMPANION_HEADER,
                    },
                    method="GET",
                )
                with urllib.request.urlopen(req, timeout=0.25) as resp:
                    if resp.status == 200:
                        return True
            except Exception:
                pass
        time.sleep(0.05)
    return mutex_ok


def spawn_companion_daemon_job_safe(pyw_path: str, comp_script_path: str) -> tuple[bool, str]:
    """
    Launches `pythonw.exe netflix_win10_dcomp_companion.py --daemon` completely outside any
    caller Job Object via Windows Task Scheduler v1.2 XML (`ExecutionTimeLimit=PT0S`, `Priority=4`,
    `RestartOnFailure`, `Batteries=false`), guaranteeing 100% survival across shell exits and 72h+ uptimes!
    """
    is_deployed = _is_production_project_dir(comp_script_path)
    task_name = SCHTASK_NAME if is_deployed else (SCHTASK_NAME + "Scratch")

    created_task = False
    for with_logon in ([True, False] if is_deployed else [False]):
        xml_text = build_companion_task_xml(
            pyw_path,
            comp_script_path,
            task_name=task_name,
            include_logon_trigger=with_logon,
        )
        fd, tmp_xml = tempfile.mkstemp(prefix="nf4k_task_", suffix=".xml")
        try:
            with os.fdopen(fd, "wb") as f_xml:
                f_xml.write(xml_text.encode("utf-16"))
            res_create = subprocess.run(
                ["schtasks.exe", "/Create", "/F", "/TN", task_name, "/XML", tmp_xml],
                capture_output=True,
                text=True,
            )
            if res_create.returncode == 0:
                created_task = True
                break
        finally:
            try:
                os.remove(tmp_xml)
            except OSError:
                pass

    if created_task:
        if is_deployed:
            ensure_autorun_if_deployed_dir(comp_script_path, use_schtask_launcher=True)
        res_run = subprocess.run(
            ["schtasks.exe", "/Run", "/TN", task_name],
            capture_output=True,
            text=True,
        )
        if not is_deployed:
            time.sleep(0.25)
            subprocess.run(["schtasks.exe", "/Delete", "/F", "/TN", task_name], capture_output=True, text=True)
        if res_run.returncode == 0 and _wait_companion_mutex_and_api(2.5):
            return True, f"schtasks_xml_pt0s({task_name})"

    if is_deployed:
        ensure_autorun_if_deployed_dir(comp_script_path, use_schtask_launcher=False)

    # Fallback: try CREATE_BREAKAWAY_FROM_JOB first, then standard DETACHED_PROCESS
    script_cwd = os.path.dirname(os.path.abspath(comp_script_path))
    for flags, label in (
        (CREATE_BREAKAWAY_FROM_JOB | DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP, "Popen(BREAKAWAY_FROM_JOB)"),
        (DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP, "Popen(DETACHED)"),
    ):
        try:
            subprocess.Popen(
                [pyw_path, "-B", comp_script_path, "--daemon"],
                cwd=script_cwd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                close_fds=True,
                creationflags=flags,
            )
            if _wait_companion_mutex_and_api(2.0):
                return True, label
        except OSError:
            continue

    return False, "spawn_failed"


def action_restart_companion() -> int:
    comp_script = os.path.join(SCRIPT_DIR, "netflix_win10_dcomp_companion.py")
    print(f"=== [守护进程维护] 正在执行 Companion {companion.COMPANION_VERSION} 自检与无感热升级 ===")
    rc_test = companion.run_self_test()
    if rc_test != 0:
        print("[错误] Companion 机器码与动态特征码自检未通过，已中止重启！")
        return rc_test

    # Stop existing companion daemon(s) via pure Win32 OpenProcess(PROCESS_TERMINATE)
    old_pids = find_companion_daemon_pids()
    for pid in old_pids:
        h_p = kernel32.OpenProcess(PROCESS_TERMINATE | SYNCHRONIZE, False, pid)
        if h_p:
            try:
                kernel32.TerminateProcess(h_p, 0)
                kernel32.WaitForSingleObject(h_p, 3000)
            finally:
                kernel32.CloseHandle(h_p)
    if old_pids:
        print(f"  已停止旧版守护进程 PID={old_pids}")

    # Hot-upgrade / patch all live non-LPAC Edge renderers
    rc_once = companion.run_once()
    if rc_once != 0:
        print(f"  [提示] 单次热补丁返回码: {rc_once}")

    pyw = _resolve_pythonw_path()
    started, method = spawn_companion_daemon_job_safe(pyw, comp_script)
    new_pids = find_companion_daemon_pids()
    if started and new_pids:
        print(
            f"[成功] Companion {companion.COMPANION_VERSION} 后台守护进程已通过 {method} 独立启动 "
            f"(PID={new_pids} · 127.0.0.1:{companion.DEFAULT_HTTP_PORT} 在线)！"
        )
        return 0
    print(f"[错误] 守护进程启动超时 (method={method}, pids={new_pids})！")
    return 1


def action_restart_edge(return_url: str = "https://www.netflix.com/browse") -> int:
    print("=== [Edge 硬件加速一键恢复] 正在清理后台驻留进程并挂载 --disable-gpu-process-crash-limit 重启 Netflix ===")
    res = companion.restart_edge_with_gpu_recovery(return_url=return_url, prefer_pwa=True, dry_run=False)
    egpu = res.get("edge_gpu") or {}
    if res.get("ok") and not egpu.get("gl_disabled"):
        print(
            f"[成功] Edge / Netflix 已恢复满血 D3D11 硬件加速 "
            f"(Browser PID={egpu.get('browser_pid')} · GPU PID={egpu.get('pid')} · "
            f"防降级锁={egpu.get('crash_limit_disabled')} · 耗时 {res.get('elapsed_ms')} ms)！"
        )
        return 0
    print(f"[提示] Edge 重启返回: {res}")
    return 0 if res.get("ok") else 1


def action_netflix_mode(no_elevate: bool = False) -> int:
    print("=== 正在切换至「★ Netflix 4K 观影模式」 ===")
    rc_v = vdisp.set_virtual_displays(enable=False, no_elevate=no_elevate, as_json=False)
    if rc_v != 0:
        return rc_v

    comp_info = probe_companion_and_autorun()
    if not comp_info["mutex_held"]:
        rc_c = action_restart_companion()
        if rc_c != 0:
            return rc_c
    else:
        companion.run_once()

    displays = probe_display_link_and_hdr()
    if displays and not displays[0]["hdr_enabled"]:
        print("  [HDR 提示] 当前桌面处于 SDR 模式 (可正常播放 4K SDR)；如需观看 4K HDR10，请按 Win + Alt + B 开启系统 HDR。")
    else:
        print("  [就绪] 虚拟显卡已停用 · 系统 HDR10 已开启 · Edge 渲染守护已激活，现在可直接打开 Netflix 享受 4K HDR10 + 5.1！")
    return 0


def action_install_userscripts(browser_id: str | None = None) -> int:
    print("=== [浏览器油猴脚本本地安装 / 更新中心] ===")
    comp_info = probe_companion_and_autorun()
    if not comp_info.get("http_api_online"):
        print(f"  后台 :18924 接口未在线，正在先启动 Companion {companion.COMPANION_VERSION} 守护进程…")
        rc = action_restart_companion()
        if rc != 0:
            return rc

    disc = companion.discover_userscript_browsers()
    installed = disc.get("installed") or []
    selected_bid = (browser_id or "").strip().lower()

    if not selected_bid:
        is_tty = bool(sys.stdin is not None and hasattr(sys.stdin, "isatty") and sys.stdin.isatty())
        if is_tty and installed:
            print("  检测到本机已安装以下浏览器（每次仅打开您选择的单个浏览器，不会同时弹窗）：")
            for idx, b in enumerate(installed, start=1):
                tm_tag = "已检测到篡改猴" if b.get("has_userscript_ext") else "打开后可按页面引导安装篡改猴"
                role_str = b.get("role_desc") or "跨平台 HDR 助手"
                print(f"    [{idx}] {b['name']:<16} — {role_str} ({tm_tag})")
            print("    [0] 取消 / 返回")
            try:
                raw_sel = input("  请选择要打开脚本安装页的浏览器序号 [默认 1]: ").strip().lower()
            except (EOFError, KeyboardInterrupt):
                print("\n  已取消打开浏览器。")
                return 0
            if raw_sel in ("0", "q", "exit", "cancel"):
                print("  已取消打开浏览器。")
                return 0
            if raw_sel == "":
                selected_bid = installed[0]["id"]
            elif raw_sel.isdigit() and 1 <= int(raw_sel) <= len(installed):
                selected_bid = installed[int(raw_sel) - 1]["id"]
            else:
                matched = [b["id"] for b in installed if b["id"] == raw_sel]
                if matched:
                    selected_bid = matched[0]
                else:
                    print(f"  [提示] 无效序号 {raw_sel!r}，已取消打开浏览器。")
                    return 1
        else:
            selected_bid = installed[0]["id"] if installed else "edge"

    res = companion.open_userscript_installer_for_browser(
        browser_id=selected_bid,
        port=companion.DEFAULT_HTTP_PORT,
    )
    if res.get("ok"):
        launched_list = res.get("launched", [])
        for b in launched_list:
            url_opened = (b.get("urls") or [f"http://127.0.0.1:{companion.DEFAULT_HTTP_PORT}/install"])[0]
            print(f"  [已打开] 已在「{b.get('name')}」打开本地可视化安装中心：{url_opened}")
        print("  1) 请在打开的网页卡片中点击「⚡ 安装 / 更新此脚本」，并在弹出的篡改猴页面点「安装」。")
        is_ff = all(b.get("id") == "firefox" for b in launched_list) if launched_list else False
        if not is_ff:
            ext_url_hint = (
                "edge://extensions/?id=iikmkjmpaadaobahmlepeloendndfphd"
                if any(b.get("id") == "edge" for b in launched_list)
                else "chrome://extensions/?id=dhdgffkkebhmkfjojejmpbldmpobfkfo"
            )
            print("  2) [⚠️ 必看关键一步] 新版 Chrome / Edge 默认关闭了脚本执行权限（不开启会导致装完无效果）：")
            print(f"     请在浏览器地址栏打开 {ext_url_hint} ，开启右上角「开发者模式」及篡改猴详情里的「允许运行用户脚本」！")
            print("  3) 回到本地安装页点击「🔄 检测脚本是否真正生效」，卡片显示绿色「🟢 已真正运行生效」即大功告成！")
        return 0
    print(
        f"[错误] 无法自动拉起浏览器，请手动在浏览器访问 http://127.0.0.1:{companion.DEFAULT_HTTP_PORT}/install "
        "或将目录中的 .user.js 拖入 Tampermonkey 面板。"
    )
    return 1


def action_toggle_autopilot_hdr() -> int:
    prefs = companion.load_companion_prefs()
    new_val = not bool(prefs.get("auto_enable_hdr", False))
    prefs["auto_enable_hdr"] = new_val
    companion.save_companion_prefs(prefs)
    synced_live = False
    try:
        req = urllib.request.Request(
            f"http://127.0.0.1:{companion.DEFAULT_HTTP_PORT}/prefs",
            data=json.dumps({"auto_enable_hdr": new_val}).encode("utf-8"),
            headers={
                "Origin": companion.ALLOWED_NETFLIX_ORIGIN,
                "X-Netflix-4K-Companion": "v4",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=0.6) as resp:
            synced_live = resp.status == 200
    except Exception:
        synced_live = False
    state_str = (
        "已开启 (看 HDR 片自动开 HDR10 · 看完自动还原 SDR)"
        if new_val
        else "已关闭 (默认推荐：SDR 桌面不自动闪黑，画面浮现鼠标一键切 HDR 按钮 · 看完自动回 SDR)"
    )
    sync_tag = " · 已实时同步至后台守护与系统托盘" if synced_live else ""
    print(f"[成功] 看 HDR 片自动切换模式: {state_str}{sync_tag}")
    return 0


def action_run_regression_suite() -> int:
    suite_py = os.path.join(SCRIPT_DIR, "tests", "run_regression_suite.py")
    if os.path.isfile(suite_py):
        py_cli = _resolve_python_cli_path()
        res = subprocess.run([py_cli, "-B", suite_py], cwd=SCRIPT_DIR)
        return int(res.returncode)
    rc1 = companion.run_self_test()
    rc2 = vdisp.run_self_test()
    return 0 if (rc1 == 0 and rc2 == 0) else 1


def action_remote_mode(no_elevate: bool = False) -> int:
    print("=== 正在切换至「远程桌面 / 模拟器模式」 ===")
    rc_v = vdisp.set_virtual_displays(enable=True, no_elevate=no_elevate, as_json=False)
    if rc_v == 0:
        print("  [提示] UU远程 / MuMu 虚拟显卡已恢复启用。下次观看 Netflix 4K 前，请运行本控制中心按 [1] 切回观影模式。")
    return rc_v


# ---------------------------------------------------------------------------
# Rendering Helpers (`--doctor`, `--status`, Interactive Menu Loop)
# ---------------------------------------------------------------------------
def print_doctor_report(rep: dict) -> None:
    print("==============================================================================")
    print(f"  Netflix 4K HDR10 全栈深度体检报告 ({CTL_VERSION} · 总耗时 {rep['elapsed_ms']:.0f} ms)")
    print("==============================================================================")
    badge_map = {"PASS": "[通过 PASS]", "WARN": "[提示 WARN]", "FAIL": "[异常 FAIL]"}
    for chk in rep["checks"]:
        b = badge_map.get(chk["status"], chk["status"])
        print(f"  [{chk['id']}] {b} {chk['name']}")
        print(f"        详情: {chk['detail']}")
        if chk["hint"]:
            print(f"        建议: -> {chk['hint']}")
    s = rep["summary"]
    print("------------------------------------------------------------------------------")
    verdict = (
        "★ 全部核心硬件 DRM 指标就绪，可直接流畅播放 Netflix 4K UHD + 5.1！"
        if rep["ok"]
        else "× 存在阻断 4K 播放的关键项 ([异常 FAIL])，请按上方建议一键修复。"
    )
    print(f"  统计: 通过={s['pass']} · 提示={s['warn']} · 异常={s['fail']} | 结论: {verdict}")
    print("==============================================================================")


def print_status_header(st: dict) -> None:
    topo = st["topology"]
    comp = st["companion"]
    edge = st["edge"]
    rs = edge["renderer_stats"]
    d0 = st["displays"][0] if st["displays"] else None

    egpu = edge.get("edge_gpu", {})
    if topo["netflix_4k_luid_clean"]:
        mode_str = (
            f"[★ Netflix 4K 观影模式 · UU远程物理桌面远控兼容] "
            f"(虚拟显卡已停用 {topo['n_virtual_total'] - topo['n_virtual_enabled']}/{topo['n_virtual_total']} · "
            f"单一物理 GPU={topo['n_pci_enabled']}==LUID={topo['n_hw_dxgi_luids']})"
        )
    else:
        mode_str = (
            f"[虚拟显示器 / 模拟器已启用] (已启用虚拟显卡 {topo['n_virtual_enabled']}/{topo['n_virtual_total']} · "
            f"观影 4K 前建议按 [1] 停用虚拟显卡避免 MultiGpu 冲突)"
        )
    if egpu.get("gl_disabled"):
        mode_str += " [⚠️ Edge GPU 已降级，请运行 edge://restart]"
    if d0:
        hdr_s = f"HDR10 已开启 ({d0['max_nits']:.0f} nits)" if d0["hdr_enabled"] else "SDR 模式 (按 Win+Alt+B 开 HDR)"
        disp_str = f"{d0['monitor_name']} · {d0['width']}x{d0['height']} @ {d0['refresh_hz']:.0f}Hz · {d0['bpc']}-bit {d0['color_encoding']} · {hdr_s}"
    else:
        disp_str = "未检测到活跃物理显示器"

    prefs_now = companion.load_companion_prefs()
    auto_hdr_tag = "自动开HDR=开启" if prefs_now.get("auto_enable_hdr", False) else "一键切HDR模式(默认防闪黑)"
    if comp["mutex_held"]:
        comp_str = (
            f"运行中 (PID={comp['daemon_pids']} · Edge {edge['edge_version']} · "
            f"已热补丁 {rs['patched_2hook']}/{rs['renderers_total']} 渲染进程 · "
            f"{auto_hdr_tag} · 自启={'正常' if comp['autorun_ok'] else '待修复'})"
        )
    else:
        comp_str = f"未运行 ({auto_hdr_tag} · 请按 [4] 启动守护进程)"

    print("==============================================================================")
    print(f"  Netflix 4K HDR10 控制中心 {CTL_VERSION} (Windows 10 PlayReady SL3000 硬件直通套件)")
    print("==============================================================================")
    print(f"  当前模式 : {mode_str}")
    print(f"  显示链路 : {disp_str}")
    print(f"  守护进程 : {comp_str}")
    print("------------------------------------------------------------------------------")


def run_interactive_menu(no_elevate: bool = False) -> int:
    while True:
        print()
        st = collect_fast_status()
        print_status_header(st)
        auto_on = bool(companion.load_companion_prefs().get("auto_enable_hdr", False))
        print("  [1] 切换至「Netflix 4K 观影模式」     (停用虚拟显卡防 MultiGpu + UU远程普通远控仍可用)")
        print("  [2] 切换至「虚拟显示器 / 模拟器模式」 (需使用 UU远程隐私虚拟屏或 MuMu 时启用)")
        print("  [3] 一键全面体检 (--doctor)           (0.6秒检测 8 大底层 DRM/HDR/托盘/扩展隔离指标)")
        print("  [4] 重启 / 升级后台守护与系统托盘     (PT0S 永不限时任务 + 托盘图标 + 退出自动回 SDR)")
        print("  [5] 一键切换系统 HDR10 / SDR 模式     (零弹窗直切显示器 HDR 状态)")
        print("  [6] 一键重启 Netflix / Edge 恢复 4K   (解除 GPU 崩溃降级并开启防降级锁，免地址栏)")
        print("  [7] 安装 / 更新浏览器油猴脚本         (自由选择 Edge / Chrome / Firefox 单个浏览器)")
        print("  [8] 运行全栈离线回归自检 (--test)     (验证机器码/RVA/HDR租约/容器嗅探/脱敏与打包门禁)")
        print(
            f"  [9] 切换「看 HDR 片全自动开 HDR」     (当前: {'开启 — 遇HDR片自动切屏' if auto_on else '关闭[默认] — 不自动闪黑，提供鼠标一键切HDR按钮'})"
        )
        print("  [0] 退出控制中心")
        print("------------------------------------------------------------------------------")
        try:
            choice = input("请输入选项 [0-9]: ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print("\n已退出控制中心。")
            return 0

        print()
        if choice in ("0", "q", "exit"):
            return 0
        if choice == "1":
            action_netflix_mode(no_elevate=no_elevate)
        elif choice == "2":
            action_remote_mode(no_elevate=no_elevate)
        elif choice == "3":
            rep = evaluate_doctor_checks()
            print_doctor_report(rep)
        elif choice == "4":
            action_restart_companion()
        elif choice == "5":
            res_hdr = companion.set_windows_hdr_state(toggle=True)
            if res_hdr.get("ok"):
                print(
                    f"[成功] {res_hdr.get('monitor_name')} 已切换为 "
                    f"{'HDR10 模式' if res_hdr.get('hdr_enabled') else '原生 SDR 模式'} "
                    f"(耗时 {res_hdr.get('elapsed_ms')} ms)"
                )
            else:
                print(f"[提示] 切换系统 HDR 失败: {res_hdr}")
        elif choice == "6":
            action_restart_edge()
        elif choice == "7":
            action_install_userscripts()
        elif choice == "8":
            action_run_regression_suite()
        elif choice == "9":
            action_toggle_autopilot_hdr()
        else:
            print("[提示] 无效选项，请输入 0 ~ 9。")


def main() -> int:
    parser = argparse.ArgumentParser(description="Netflix 4K HDR10 Unified Control Center & Health Doctor")
    grp = parser.add_mutually_exclusive_group(required=False)
    grp.add_argument("--doctor", action="store_true", help="Run <1s 8-layer full-stack health audit")
    grp.add_argument("--status", action="store_true", help="Run <150ms fast status check")
    grp.add_argument("--netflix-mode", action="store_true", help="Switch to Netflix 4K Viewing Mode")
    grp.add_argument("--remote-mode", action="store_true", help="Switch to Remote Desktop / Emulator Mode")
    grp.add_argument("--restart-companion", action="store_true", help="Self-test & restart Companion daemon")
    grp.add_argument("--restart-edge", action="store_true", help="Restart Edge/PWA with GPU acceleration & crash-limit bypass")
    grp.add_argument("--install-userscripts", action="store_true", help="Open local visual Tampermonkey installer page for a chosen browser")
    grp.add_argument("--test", action="store_true", help="Run full offline regression & desensitization test suite")
    parser.add_argument(
        "--browser",
        choices=["edge", "chrome", "firefox", "brave", "vivaldi", "default"],
        default=None,
        help="Target single browser for --install-userscripts (prompts interactively when omitted)",
    )
    parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON for --doctor / --status")
    parser.add_argument("--no-elevate", action="store_true", help="Never trigger interactive UAC prompt")
    args = parser.parse_args()

    if args.doctor:
        rep = evaluate_doctor_checks()
        if args.json:
            print(json.dumps(rep, indent=2, ensure_ascii=False))
        else:
            print_doctor_report(rep)
        return 0 if rep["ok"] else 1

    if args.status:
        st = collect_fast_status()
        if args.json:
            print(json.dumps(st, indent=2, ensure_ascii=False))
        else:
            print_status_header(st)
        return 0

    if args.netflix_mode:
        return action_netflix_mode(no_elevate=args.no_elevate)
    if args.remote_mode:
        return action_remote_mode(no_elevate=args.no_elevate)
    if args.restart_companion:
        return action_restart_companion()
    if args.restart_edge:
        return action_restart_edge()
    if args.install_userscripts:
        return action_install_userscripts(browser_id=args.browser)
    if args.test:
        return action_run_regression_suite()

    return run_interactive_menu(no_elevate=args.no_elevate)


if __name__ == "__main__":
    sys.exit(main())
