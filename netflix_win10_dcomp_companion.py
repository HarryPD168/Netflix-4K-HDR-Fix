#!/usr/bin/env python3
"""
Netflix Windows 10 PlayReady SL3000 4K — Architecture A Non-LPAC Renderer 2-Hook DComp Companion v3.0
=====================================================================================================
Resolves BOTH sides of the Windows 10 (`19041.x`) + Microsoft Edge + GPU PlayReady SL3000 HW-DRM
native DComp race across SDR 4K AND HDR10 4K (`D7361-1253-887A0001` `kOnPlaybackError` when
`T_rect >= T_Phase2 ≈ 41.5 ms` vs `D7361-1254-8007139F` `kFailedToGetDCompSurface` when
`T_dcomp < T_EID159 ≈ 119.4 ms`) without modifying any file on disk and without touching `MF_CDM`,
`mfsvr.dll`, `GPU`, or `PlayReady.dll`.

What's New in Companion v3.0 (`#117`, `#118`, `#121`, `scratch/upgrade_spec_cadmium.md`):
  - Zero Hardcoded Edge Build Lock: Pure-stdlib (`mmap`, `struct`, `re`, `json`) dynamic PE64 `.text` /
    `.pdata` / `.rdata` signature & struct-offset resolver (`< 250 ms` cold scan on `366 MB` `msedge.dll`,
    `< 0.5 ms` via persistent `rva_cache.json`, `0.00 ms` L1 in-memory hit).
  - Side-by-Side Silent Edge Update Resilience (`#121` Item 1): Resolves RVAs per target renderer's
    actual mapped `msedge.dll` path + `(file_size, pe_timedatestamp, size_of_image)`, so a long-running
    `pythonw.exe --daemon` automatically adapts across silent background Edge updates with zero restart.
  - Dynamic Struct-Offset Cave Assembler + 3-Tier Executable Cave Finder:
      * Tier 1: End-aligned `.text` tail `0xCC` padding (`0x11D0BF40..0x11D0BFFF` on `159.0.4402.78`,
        producing 100% byte-identical 88B Cave #1 + 104B Cave #2 machine code to `v2.0`).
      * Tier 2A: 16-byte-aligned `>= 192` B contiguous `0xCC` alignment cave inside `.text` (`0` `.pdata` overlap).
      * Tier 2B: Non-writable executable section page-tail slack (`0` `.pdata` overlap, exact unpatched restore).
  - Fail-Closed Live `ReadProcessMemory` Verification: Verifies all 7 live anchor byte windows in RAM
    before writing a single byte; cleanly hot-upgrades `v1` / `v2` -> `v3.0` and restores on `--unpatch`.
"""

import argparse
import ctypes
from ctypes import wintypes
import glob
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mmap
import os
import re
import struct
import subprocess
import sys
sys.dont_write_bytecode = True
import threading
import time
import urllib.error
import urllib.request
import uuid
import winreg

COMPANION_VERSION = "v4.1"
CACHE_SCHEMA_VERSION = "v3.0"
MAX_CACHE_ENTRIES = 16
DEFAULT_HTTP_PORT = 18924
ALLOWED_NETFLIX_ORIGIN = "https://www.netflix.com"
ALLOWED_STREAMING_ORIGINS = frozenset(
    {
        "https://www.netflix.com",
        "https://www.youtube.com",
        "https://m.youtube.com",
        "https://music.youtube.com",
        "https://www.bilibili.com",
        "https://bangumi.bilibili.com",
        "https://live.bilibili.com",
        "https://v.qq.com",
        "https://pan.quark.cn",
        "https://ai.quark.cn",
    }
)
SERVABLE_USERSCRIPTS = (
    "Netflix_Win10_4K_HDR_Fix.user.js",
    "Streaming_HDR_Assistant.user.js",
)
REQUIRED_COMPANION_HEADER = "v3"
ACCEPTED_COMPANION_HEADERS = frozenset({"v3", "v4"})
DEFAULT_LEASE_GRACE_SEC = 18.0
DEFAULT_PREWATCH_TTL_SEC = 90.0
DEFAULT_ACTIVE_HEARTBEAT_TTL_SEC = 22.0
DEFAULT_SDR_OVERRIDE_GRACE_SEC = 3.5

SENTINEL_W = 64
SENTINEL_H = 36
SENTINEL_QWORD = ((SENTINEL_H & 0xFFFFFFFF) << 32) | (SENTINEL_W & 0xFFFFFFFF)  # 0x0000002400000040

CAVE1_DEFAULT_SIZE = 88   # 0x58
CAVE2_DEFAULT_SIZE = 104  # 0x68 (91 code bytes + 13 0xCC)
CAVE_TOTAL_BYTES = 192
V1_TRAMPOLINE_SIZE = 64
DEFAULT_DELAY_MS = 200

IMAGE_SCN_MEM_EXECUTE = 0x20000000
IMAGE_SCN_MEM_WRITE = 0x80000000

# Reference 159.0.4402.78 RVAs & struct offsets (used ONLY as unit-test assertions in --self-test)
REF_159_EXPECTED = {
    "rva_hook1_callsite": 0x05CC4029,
    "rva_hook2_callsite": 0x05CC45B6,
    "rva_weakptr_dtor": 0x0107C4C0,
    "rva_on_output_rect_change": 0x0F28B3E0,
    "rva_init_dcomp_prologue": 0x0F28B478,
    "rva_init_dcomp_body": 0x05CC46AD,
    "rva_size_check": 0x05CC44A4,
    "rva_cave1": 0x11D0BF40,
    "rva_cave2": 0x11D0BF98,
    "off_ext": 0x60,
    "off_dcomp": 0x70,
    "off_nat": 0x74,
    "off_out": 0x7C,
    "off_upd": 0x84,
    "subobj_delta": 8,
}

# L1 in-memory profile cache keyed by `normpath|size|timestamp|sizeofimage|v3.0`
_PROFILE_MEM_CACHE: dict[str, dict] = {}

# ---------------------------------------------------------------------------
# Win32 / NT Native API Declarations (Zero tasklist / WMIC / Get-Process)
# ---------------------------------------------------------------------------
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
ntdll = ctypes.WinDLL("ntdll")
user32 = ctypes.WinDLL("user32", use_last_error=True)

TH32CS_SNAPPROCESS = 0x00000002
TH32CS_SNAPMODULE = 0x00000008

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
PROCESS_QUERY_INFORMATION = 0x0400
PROCESS_VM_OPERATION = 0x0008
PROCESS_VM_READ = 0x0010
PROCESS_VM_WRITE = 0x0020
RENDERER_PATCH_ACCESS = (
    PROCESS_QUERY_INFORMATION
    | PROCESS_QUERY_LIMITED_INFORMATION
    | PROCESS_VM_OPERATION
    | PROCESS_VM_READ
    | PROCESS_VM_WRITE
)

MEM_COMMIT = 0x1000
MEM_RESERVE = 0x2000
MEM_RELEASE = 0x8000

PAGE_READWRITE = 0x04
PAGE_EXECUTE_READ = 0x20
PAGE_EXECUTE_READWRITE = 0x40

INVALID_HANDLE_VALUE = wintypes.HANDLE(-1).value
ProcessCommandLineInformation = 60


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", wintypes.LONG),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * 260),
    ]


class MODULEENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("th32ModuleID", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("GlblcntUsage", wintypes.DWORD),
        ("ProccntUsage", wintypes.DWORD),
        ("modBaseAddr", ctypes.c_void_p),
        ("modBaseSize", wintypes.DWORD),
        ("hModule", wintypes.HMODULE),
        ("szModule", wintypes.WCHAR * 256),
        ("szExePath", wintypes.WCHAR * 260),
    ]


class MEMORY_BASIC_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("BaseAddress", ctypes.c_size_t),
        ("AllocationBase", ctypes.c_size_t),
        ("AllocationProtect", wintypes.DWORD),
        ("PartitionId", wintypes.WORD),
        ("RegionSize", ctypes.c_size_t),
        ("State", wintypes.DWORD),
        ("Protect", wintypes.DWORD),
        ("Type", wintypes.DWORD),
    ]


class UNICODE_STRING(ctypes.Structure):
    _fields_ = [
        ("Length", wintypes.USHORT),
        ("MaximumLength", wintypes.USHORT),
        ("Buffer", ctypes.c_void_p),
    ]


class LUID(ctypes.Structure):
    _fields_ = [
        ("LowPart", wintypes.DWORD),
        ("HighPart", wintypes.LONG),
    ]


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


def _make_guid(guid_str: str) -> GUID:
    u = uuid.UUID(guid_str)
    g = GUID()
    ctypes.memmove(ctypes.byref(g), u.bytes_le, 16)
    return g


class DISPLAYCONFIG_RATIONAL(ctypes.Structure):
    _fields_ = [
        ("Numerator", wintypes.UINT),
        ("Denominator", wintypes.UINT),
    ]


class DISPLAYCONFIG_PATH_SOURCE_INFO(ctypes.Structure):
    _fields_ = [
        ("adapterId", LUID),
        ("id", wintypes.UINT),
        ("modeInfoIdx", wintypes.UINT),
        ("statusFlags", wintypes.UINT),
    ]


class DISPLAYCONFIG_PATH_TARGET_INFO(ctypes.Structure):
    _fields_ = [
        ("adapterId", LUID),
        ("id", wintypes.UINT),
        ("modeInfoIdx", wintypes.UINT),
        ("outputTechnology", wintypes.UINT),
        ("rotation", wintypes.UINT),
        ("scaling", wintypes.UINT),
        ("refreshRate", DISPLAYCONFIG_RATIONAL),
        ("scanLineOrdering", wintypes.UINT),
        ("targetAvailable", wintypes.BOOL),
        ("statusFlags", wintypes.UINT),
    ]


class DISPLAYCONFIG_PATH_INFO(ctypes.Structure):
    _fields_ = [
        ("sourceInfo", DISPLAYCONFIG_PATH_SOURCE_INFO),
        ("targetInfo", DISPLAYCONFIG_PATH_TARGET_INFO),
        ("flags", wintypes.UINT),
    ]


class DISPLAYCONFIG_MODE_INFO(ctypes.Structure):
    _fields_ = [
        ("infoType", wintypes.UINT),
        ("id", wintypes.UINT),
        ("adapterId", LUID),
        ("padding", ctypes.c_byte * 48),
    ]


class DISPLAYCONFIG_DEVICE_INFO_HEADER(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_int32),
        ("size", ctypes.c_uint32),
        ("adapterId", LUID),
        ("id", ctypes.c_uint32),
    ]


class DISPLAYCONFIG_TARGET_DEVICE_NAME(ctypes.Structure):
    _fields_ = [
        ("header", DISPLAYCONFIG_DEVICE_INFO_HEADER),
        ("flags", wintypes.UINT),
        ("outputTechnology", wintypes.UINT),
        ("edidManufactureId", wintypes.USHORT),
        ("edidProductCodeId", wintypes.USHORT),
        ("connectorInstance", wintypes.UINT),
        ("monitorFriendlyDeviceName", wintypes.WCHAR * 64),
        ("monitorDevicePath", wintypes.WCHAR * 128),
    ]


class DISPLAYCONFIG_ADAPTER_NAME(ctypes.Structure):
    _fields_ = [
        ("header", DISPLAYCONFIG_DEVICE_INFO_HEADER),
        ("adapterDevicePath", wintypes.WCHAR * 128),
    ]


class DISPLAYCONFIG_GET_ADVANCED_COLOR_INFO(ctypes.Structure):
    _fields_ = [
        ("header", DISPLAYCONFIG_DEVICE_INFO_HEADER),
        ("value", ctypes.c_uint32),
        ("colorEncoding", ctypes.c_uint32),
        ("bitsPerColorChannel", ctypes.c_uint32),
    ]


class DISPLAYCONFIG_SET_ADVANCED_COLOR_STATE(ctypes.Structure):
    _fields_ = [
        ("header", DISPLAYCONFIG_DEVICE_INFO_HEADER),
        ("value", ctypes.c_uint32),
    ]


class DISPLAYCONFIG_SDR_WHITE_LEVEL(ctypes.Structure):
    _fields_ = [
        ("header", DISPLAYCONFIG_DEVICE_INFO_HEADER),
        ("SDRWhiteLevel", wintypes.ULONG),
    ]


kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
kernel32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
kernel32.Process32FirstW.restype = wintypes.BOOL
kernel32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
kernel32.Process32NextW.restype = wintypes.BOOL
kernel32.Module32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(MODULEENTRY32W)]
kernel32.Module32FirstW.restype = wintypes.BOOL
kernel32.Module32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(MODULEENTRY32W)]
kernel32.Module32NextW.restype = wintypes.BOOL
kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.CloseHandle.restype = wintypes.BOOL
kernel32.ReadProcessMemory.argtypes = [
    wintypes.HANDLE,
    ctypes.c_void_p,
    ctypes.c_void_p,
    ctypes.c_size_t,
    ctypes.POINTER(ctypes.c_size_t),
]
kernel32.ReadProcessMemory.restype = wintypes.BOOL
kernel32.WriteProcessMemory.argtypes = [
    wintypes.HANDLE,
    ctypes.c_void_p,
    ctypes.c_void_p,
    ctypes.c_size_t,
    ctypes.POINTER(ctypes.c_size_t),
]
kernel32.WriteProcessMemory.restype = wintypes.BOOL
kernel32.VirtualProtectEx.argtypes = [
    wintypes.HANDLE,
    ctypes.c_void_p,
    ctypes.c_size_t,
    wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD),
]
kernel32.VirtualProtectEx.restype = wintypes.BOOL
kernel32.VirtualQueryEx.argtypes = [
    wintypes.HANDLE,
    ctypes.c_void_p,
    ctypes.POINTER(MEMORY_BASIC_INFORMATION),
    ctypes.c_size_t,
]
kernel32.VirtualQueryEx.restype = ctypes.c_size_t
kernel32.FlushInstructionCache.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_size_t]
kernel32.FlushInstructionCache.restype = wintypes.BOOL
kernel32.GetCurrentProcess.argtypes = []
kernel32.GetCurrentProcess.restype = wintypes.HANDLE
kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
kernel32.GetModuleHandleW.restype = ctypes.c_void_p
kernel32.GetProcAddress.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
kernel32.GetProcAddress.restype = ctypes.c_void_p
kernel32.VirtualAlloc.argtypes = [ctypes.c_void_p, ctypes.c_size_t, wintypes.DWORD, wintypes.DWORD]
kernel32.VirtualAlloc.restype = ctypes.c_void_p
kernel32.VirtualProtect.argtypes = [
    ctypes.c_void_p,
    ctypes.c_size_t,
    wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD),
]
kernel32.VirtualProtect.restype = wintypes.BOOL
kernel32.VirtualFree.argtypes = [ctypes.c_void_p, ctypes.c_size_t, wintypes.DWORD]
kernel32.VirtualFree.restype = wintypes.BOOL
kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
kernel32.CreateMutexW.restype = wintypes.HANDLE
kernel32.SetPriorityClass.argtypes = [wintypes.HANDLE, wintypes.DWORD]
kernel32.SetPriorityClass.restype = wintypes.BOOL
kernel32.GetPriorityClass.argtypes = [wintypes.HANDLE]
kernel32.GetPriorityClass.restype = wintypes.DWORD
kernel32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
kernel32.TerminateProcess.restype = wintypes.BOOL
kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
kernel32.WaitForSingleObject.restype = wintypes.DWORD

NORMAL_PRIORITY_CLASS = 0x00000020
PROCESS_TERMINATE_ONLY = 0x0001
SYNCHRONIZE_ACCESS = 0x00100000
DETACHED_PROCESS_FLAG = 0x00000008
CREATE_NEW_PROCESS_GROUP_FLAG = 0x00000200
CREATE_BREAKAWAY_FROM_JOB_FLAG = 0x01000000
WM_CLOSE = 0x0010

WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
user32.EnumWindows.restype = wintypes.BOOL
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.IsWindowVisible.restype = wintypes.BOOL
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetClassNameW.restype = ctypes.c_int
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowTextW.restype = ctypes.c_int
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.PostMessageW.restype = wintypes.BOOL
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
user32.DisplayConfigSetDeviceInfo.argtypes = [ctypes.c_void_p]
user32.DisplayConfigSetDeviceInfo.restype = wintypes.LONG
user32.GetGuiResources.argtypes = [wintypes.HANDLE, wintypes.DWORD]
user32.GetGuiResources.restype = wintypes.DWORD

ntdll.NtQueryInformationProcess.argtypes = [
    wintypes.HANDLE,
    ctypes.c_uint,
    ctypes.c_void_p,
    wintypes.ULONG,
    ctypes.POINTER(wintypes.ULONG),
]
ntdll.NtQueryInformationProcess.restype = ctypes.c_int32


# ---------------------------------------------------------------------------
# Pure-Stdlib Dynamic PE64 Signature & Struct-Offset Resolver (< 250 ms)
# ---------------------------------------------------------------------------
def parse_pe64_headers(buf) -> dict:
    if len(buf) < 0x200 or buf[:2] != b"MZ":
        raise ValueError("Missing MZ signature")
    e_lfanew = struct.unpack_from("<I", buf, 0x3C)[0]
    if e_lfanew + 0x110 > len(buf) or buf[e_lfanew : e_lfanew + 4] != b"PE\x00\x00":
        raise ValueError("Missing PE signature")
    machine, num_sections, timedatestamp, _, _, size_opt_hdr, _ = struct.unpack_from(
        "<HHIIIHH", buf, e_lfanew + 4
    )
    if machine != 0x8664:
        raise ValueError(f"Expected AMD64 (0x8664), got 0x{machine:04X}")
    opt_off = e_lfanew + 24
    magic = struct.unpack_from("<H", buf, opt_off)[0]
    if magic != 0x20B:
        raise ValueError(f"Expected PE32+ (0x20B), got 0x{magic:04X}")
    sect_align, file_align = struct.unpack_from("<II", buf, opt_off + 32)
    size_of_image = struct.unpack_from("<I", buf, opt_off + 56)[0]
    sec_off = opt_off + size_opt_hdr
    sections = []
    by_name = {}
    for i in range(num_sections):
        if sec_off + (i + 1) * 40 > len(buf):
            break
        raw_name, vsize, va, raw_size, raw_ptr, _, _, _, _, chars = struct.unpack_from(
            "<8sIIIIIIHHI", buf, sec_off + i * 40
        )
        name = raw_name.rstrip(b"\x00").decode("ascii", errors="replace")
        sec = {
            "name": name,
            "vsize": vsize,
            "va": va,
            "raw_size": raw_size,
            "raw_ptr": raw_ptr,
            "chars": chars,
        }
        sections.append(sec)
        by_name[name] = sec
    return {
        "timedatestamp": timedatestamp,
        "size_of_image": size_of_image,
        "sect_align": sect_align,
        "file_align": file_align,
        "sections": sections,
        "by_name": by_name,
    }


def pdata_find_func(buf, pdata_sec: dict, rva: int) -> tuple[int, int, int] | None:
    p_off = pdata_sec["raw_ptr"]
    n = min(pdata_sec["vsize"], pdata_sec["raw_size"]) // 12
    lo, hi = 0, n - 1
    while lo <= hi:
        mid = (lo + hi) // 2
        b_rva, e_rva, uw_rva = struct.unpack_from("<III", buf, p_off + mid * 12)
        if rva < b_rva:
            hi = mid - 1
        elif rva >= e_rva:
            lo = mid + 1
        else:
            return b_rva, e_rva, uw_rva
    return None


def pdata_overlaps_range(buf, pdata_sec: dict, start_rva: int, end_rva: int) -> bool:
    p_off = pdata_sec["raw_ptr"]
    n = min(pdata_sec["vsize"], pdata_sec["raw_size"]) // 12
    lo, hi = 0, n
    while lo < hi:
        mid = (lo + hi) // 2
        b_rva, e_rva, _ = struct.unpack_from("<III", buf, p_off + mid * 12)
        if e_rva <= start_rva:
            lo = mid + 1
        else:
            hi = mid
    if lo < n:
        b_rva, e_rva, _ = struct.unpack_from("<III", buf, p_off + lo * 12)
        if b_rva < end_rva and e_rva > start_rva:
            return True
    return False


def find_section_for_rva(pe: dict, rva: int) -> dict | None:
    sect_align = max(0x1000, int(pe.get("sect_align") or 0x1000))
    for sec in pe["sections"]:
        va = sec["va"]
        span = max(sec["vsize"], sec["raw_size"])
        aligned_end = (va + span + sect_align - 1) & ~(sect_align - 1)
        if va <= rva < aligned_end:
            return sec
    return None


def read_pe_virtual_bytes(buf, pe: dict, rva: int, size: int) -> bytes:
    """
    Reads `size` bytes as mapped by the NT PE loader at `rva`:
      - Bytes within `sec["raw_size"]` come from file offset `raw_ptr + (rva - va)`.
      - Virtual page-tail slack past `raw_size` is zero-extended (`0x00`), matching live RAM.
    """
    sec = find_section_for_rva(pe, rva)
    if not sec:
        raise ValueError(f"RVA 0x{rva:08X} does not belong to any PE section")
    rel = rva - sec["va"]
    out = bytearray(size)
    if rel < sec["raw_size"]:
        avail = min(size, sec["raw_size"] - rel)
        foff = sec["raw_ptr"] + rel
        out[:avail] = buf[foff : foff + avail]
    return bytes(out)


def find_entry_thunk_for_body(
    buf, text_sec: dict, pdata_sec: dict, body_rva: int, hint_rva: int | None = None
) -> int:
    t_va = text_sec["va"]
    t_raw = text_sec["raw_ptr"]
    t_len = min(text_sec["vsize"], text_sec["raw_size"])
    pat = re.compile(rb"\x0F[\x84\x85].{4}\xE9(.{4})", re.DOTALL)

    ranges = []
    if hint_rva is not None and t_va <= hint_rva < t_va + t_len:
        h_off = t_raw + (hint_rva - t_va)
        w_lo = max(t_raw, h_off - 0x80000)
        w_hi = min(t_raw + t_len, h_off + 0x80000)
        ranges.append((w_lo, w_hi))
    ranges.append((t_raw, t_raw + t_len))

    for lo, hi in ranges:
        hits = []
        for m in pat.finditer(buf, lo, hi):
            jmp_foff = m.start() + 6
            jmp_rva = t_va + (jmp_foff - t_raw)
            disp = struct.unpack_from("<i", buf, jmp_foff + 1)[0]
            if jmp_rva + 5 + disp == body_rva:
                fn = pdata_find_func(buf, pdata_sec, jmp_rva)
                if fn:
                    hits.append(fn[0])
        if len(hits) == 1:
            return hits[0]
        if len(hits) > 1:
            raise RuntimeError(f"Ambiguous entry thunks for body 0x{body_rva:08X}: {[hex(x) for x in hits]}")
    return body_rva


def resolve_msedge_rvas(buf, allow_strings: bool = True) -> dict:
    """
    Closed 6-node PE64 verification graph resolving all required RVAs, struct offsets,
    and a >=192-byte executable code cave in `< 250 ms` (fail-closed if any match != 1).
    """
    t0 = time.perf_counter()
    pe = parse_pe64_headers(buf)
    if ".text" not in pe["by_name"] or ".pdata" not in pe["by_name"]:
        raise RuntimeError("PE64 image missing .text or .pdata section")
    text_sec = pe["by_name"][".text"]
    rdata_sec = pe["by_name"].get(".rdata")
    pdata_sec = pe["by_name"][".pdata"]

    t_va = text_sec["va"]
    t_raw = text_sec["raw_ptr"]
    t_end = t_raw + min(text_sec["vsize"], text_sec["raw_size"])

    # 1. Locate OnSetOutputRectDone + Hook #2 + InitializeDCOMPRenderingIfNeeded
    srd_candidates = []
    needle_h2 = b"\x48\x89\xC1\x48\x89\xC6\xE8"
    pos = t_raw
    while True:
        idx = buf.find(needle_h2, pos, t_end - 18)
        if idx == -1:
            break
        pos = idx + 1
        if buf[idx + 11 : idx + 14] not in (b"\x48\x8B\x96", b"\x48\x8B\x56"):
            continue
        rva_hook2_prefix = t_va + (idx - t_raw)
        rva_hook2_call = rva_hook2_prefix + 6
        h2_rel = struct.unpack_from("<i", buf, idx + 7)[0]
        rva_init_dcomp_prol = rva_hook2_call + 5 + h2_rel
        if not (t_va <= rva_init_dcomp_prol < t_va + (t_end - t_raw)):
            continue

        fn = pdata_find_func(buf, pdata_sec, rva_hook2_prefix)
        if not fn:
            continue
        b_rva, e_rva, _ = fn
        fn_foff = t_raw + (b_rva - t_va)
        fn_bytes = buf[fn_foff : fn_foff + (e_rva - b_rva)]

        m_head = re.search(
            rb"\x45\x84\xC0\x74.\x48\x8B\x0A(?:\x48\x89\x48(.)|\x48\x89\x88(.{4}))(?:\x80\x78(.)\x00|\x80\xB8(.{4})\x00)",
            fn_bytes[:64],
            re.DOTALL,
        )
        if not m_head:
            continue
        rva_size_check = b_rva + m_head.start() + 8
        size_check_len = m_head.end() - (m_head.start() + 8)
        off_out = m_head.group(1)[0] if m_head.group(1) else struct.unpack("<I", m_head.group(2))[0]
        off_upd = m_head.group(3)[0] if m_head.group(3) else struct.unpack("<I", m_head.group(4))[0]
        if not (0x30 <= off_out <= 0x200 and off_upd == off_out + 8):
            continue

        if allow_strings and rdata_sec:
            str_ok = False
            for lm in re.finditer(rb"\x48\x8D\x15(.{4})", fn_bytes, re.DOTALL):
                disp = struct.unpack("<i", lm.group(1))[0]
                s_rva = b_rva + lm.start() + 7 + disp
                if rdata_sec["va"] <= s_rva < rdata_sec["va"] + rdata_sec["raw_size"]:
                    s_foff = rdata_sec["raw_ptr"] + (s_rva - rdata_sec["va"])
                    if buf[s_foff : s_foff + 24] == b"Failed to SetOutputRect\x00":
                        str_ok = True
                        break
            if not str_ok:
                continue

        upd_set_pat = (
            (b"\xC6\x46" + bytes([off_upd]) + b"\x01")
            if off_upd < 0x80
            else (b"\xC6\x86" + struct.pack("<I", off_upd) + b"\x01")
        )
        if upd_set_pat not in fn_bytes:
            continue

        fn_prol = pdata_find_func(buf, pdata_sec, rva_init_dcomp_prol)
        if not fn_prol or fn_prol[0] != rva_init_dcomp_prol:
            continue
        prol_foff = t_raw + (fn_prol[0] - t_va)
        prol_bytes = buf[prol_foff : prol_foff + (fn_prol[1] - fn_prol[0])]
        if len(prol_bytes) >= 5 and prol_bytes[-5] == 0xE9:
            jmp_disp = struct.unpack_from("<i", prol_bytes, len(prol_bytes) - 4)[0]
            rva_init_dcomp_body = fn_prol[1] + jmp_disp
        else:
            rva_init_dcomp_body = rva_init_dcomp_prol

        body_foff = t_raw + (rva_init_dcomp_body - t_va)
        body_head = buf[body_foff : body_foff + 28]
        m_body = re.match(
            rb"(?:\x80\x79(.)\x00|\x80\xB9(.{4})\x00)\x0F\x85.{4}(?:\xC6\x41(.)\x01|\xC6\x81(.{4})\x01)(?:\x48\x8B\x71(.)|\x48\x8B\xB1(.{4}))",
            body_head,
            re.DOTALL,
        )
        if not m_body:
            continue
        off_dcomp = m_body.group(1)[0] if m_body.group(1) else struct.unpack("<I", m_body.group(2))[0]
        off_dcomp2 = m_body.group(3)[0] if m_body.group(3) else struct.unpack("<I", m_body.group(4))[0]
        off_ext = m_body.group(5)[0] if m_body.group(5) else struct.unpack("<I", m_body.group(6))[0]
        if off_dcomp != off_dcomp2:
            continue
        init_body_chk_len = 4 if off_dcomp < 0x80 else 7

        dcomp_chk_pat = (
            (b"\x80\x78" + bytes([off_dcomp]) + b"\x00")
            if off_dcomp < 0x80
            else (b"\x80\xB8" + struct.pack("<I", off_dcomp) + b"\x00")
        )
        if dcomp_chk_pat not in fn_bytes:
            continue

        srd_candidates.append(
            {
                "rva_srd_body": b_rva,
                "rva_size_check": rva_size_check,
                "size_check_len": size_check_len,
                "rva_hook2_prefix": rva_hook2_prefix,
                "rva_hook2_callsite": rva_hook2_call,
                "rva_init_dcomp_prologue": rva_init_dcomp_prol,
                "rva_init_dcomp_body": rva_init_dcomp_body,
                "init_body_chk_len": init_body_chk_len,
                "off_ext": off_ext,
                "off_dcomp": off_dcomp,
                "off_out": off_out,
                "off_upd": off_upd,
            }
        )

    if len(srd_candidates) == 0 and allow_strings:
        return resolve_msedge_rvas(buf, allow_strings=False)
    if len(srd_candidates) != 1:
        raise RuntimeError(f"Expected exactly 1 OnSetOutputRectDone match, got {len(srd_candidates)}")
    res = srd_candidates[0]
    thunk_hint = res["rva_init_dcomp_prologue"]
    body_hint_foff = t_raw + (res["rva_srd_body"] - t_va)

    # 2. Locate OnOutputRectChange via direct callback binding xref (`lea rax, [&OnSetOutputRectDone]`)
    rva_srd_entry = find_entry_thunk_for_body(buf, text_sec, pdata_sec, res["rva_srd_body"], hint_rva=thunk_hint)
    pat_lea_rax = re.compile(rb"\x48\x8D\x05(.{4})", re.DOTALL)
    orc_body_hits = []
    for lo, hi in [
        (max(t_raw, body_hint_foff - 0x100000), min(t_end, body_hint_foff + 0x100000)),
        (t_raw, t_end),
    ]:
        orc_body_hits = []
        for m in pat_lea_rax.finditer(buf, lo, hi):
            lea_rva = t_va + (m.start() - t_raw)
            disp = struct.unpack("<i", m.group(1))[0]
            if lea_rva + 7 + disp == rva_srd_entry:
                fn_orc = pdata_find_func(buf, pdata_sec, lea_rva)
                if fn_orc:
                    orc_body_hits.append(fn_orc)
        if orc_body_hits:
            break
    # Deduplicate if multiple lea xrefs exist inside the SAME function body
    orc_body_unique = sorted(set(orc_body_hits))
    if len(orc_body_unique) != 1:
        raise RuntimeError(
            f"Expected 1 OnOutputRectChange body referencing 0x{rva_srd_entry:08X}, got {len(orc_body_unique)}"
        )
    rva_orc_body = orc_body_unique[0][0]
    rva_orc_entry = find_entry_thunk_for_body(buf, text_sec, pdata_sec, rva_orc_body, hint_rva=thunk_hint)
    res["rva_on_output_rect_change"] = rva_orc_entry

    orc_foff = t_raw + (orc_body_unique[0][0] - t_va)
    orc_fn_bytes = buf[orc_foff : orc_foff + (orc_body_unique[0][1] - orc_body_unique[0][0])]
    orc_callees = {
        rva_orc_body + cm.start() + 5 + struct.unpack("<i", cm.group(1))[0]
        for cm in re.finditer(rb"\xE8(.{4})", orc_fn_bytes, re.DOTALL)
    }

    # 3. Locate OnVideoNaturalSizeChange + Hook #1 + WeakPtr::~WeakPtr (supports disp8 & disp32!)
    pat_nat_head = re.compile(
        rb"(?:\x48\x8D\x7E(.)|\x48\x8D\xBE(.{4}))\x48\x8B\x03(?:\x48\x89\x46(.)|\x48\x89\x86(.{4}))(?:\x4C\x8B\x76.|\x4C\x8B\xB6.{4})",
        re.DOTALL,
    )
    nat_candidates = []
    for lo, hi in [
        (max(t_raw, body_hint_foff - 0x200000), min(t_end, body_hint_foff + 0x200000)),
        (t_raw, t_end),
    ]:
        nat_candidates = []
        seen_nat_fns = set()
        for nm in pat_nat_head.finditer(buf, lo, hi):
            off_nat1 = nm.group(1)[0] if nm.group(1) else struct.unpack("<I", nm.group(2))[0]
            off_nat2 = nm.group(3)[0] if nm.group(3) else struct.unpack("<I", nm.group(4))[0]
            if off_nat1 != off_nat2:
                continue
            hit_rva = t_va + (nm.start() - t_raw)
            fn = pdata_find_func(buf, pdata_sec, hit_rva)
            if not fn or fn[0] in seen_nat_fns:
                continue
            seen_nat_fns.add(fn[0])
            b_rva, e_rva, _ = fn

            entry_rva = find_entry_thunk_for_body(buf, text_sec, pdata_sec, b_rva, hint_rva=thunk_hint)
            fn_ent = pdata_find_func(buf, pdata_sec, entry_rva)
            if not fn_ent:
                continue
            ent_foff = t_raw + (fn_ent[0] - t_va)
            ent_bytes = buf[ent_foff : ent_foff + (fn_ent[1] - fn_ent[0])]
            m_sub = re.search(rb"\x48\x8D\x41([\xE0-\xFC])", ent_bytes)
            if not m_sub:
                continue
            subobj_delta = -struct.unpack("b", m_sub.group(1))[0]
            if subobj_delta <= 0 or subobj_delta > 0x40:
                continue

            if off_nat1 + subobj_delta + 8 != res["off_out"]:
                continue

            fn_foff = t_raw + (b_rva - t_va)
            fn_bytes = buf[fn_foff : fn_foff + (e_rva - b_rva)]
            h1_matches = list(
                re.finditer(
                    rb"\xE8.{4}\x4C\x89\xF9\xE8(.{4})(?:\x48\x8B\x4E.|\x48\x8B\x8E.{4})\x48\x8B\x01",
                    fn_bytes,
                    re.DOTALL,
                )
            )
            if len(h1_matches) != 1:
                continue
            h1_m = h1_matches[0]
            rva_hook1_prefix = b_rva + h1_m.start()
            rva_hook1_call = rva_hook1_prefix + 8
            dtor_rel = struct.unpack("<i", h1_m.group(1))[0]
            rva_weakptr_dtor = rva_hook1_call + 5 + dtor_rel

            if rva_weakptr_dtor not in orc_callees:
                continue

            nat_candidates.append(
                {
                    "rva_nat_entry": entry_rva,
                    "rva_nat_body": b_rva,
                    "rva_hook1_prefix": rva_hook1_prefix,
                    "rva_hook1_callsite": rva_hook1_call,
                    "rva_weakptr_dtor": rva_weakptr_dtor,
                    "subobj_delta": subobj_delta,
                    "off_nat": off_nat1 + subobj_delta,
                }
            )
        if nat_candidates:
            break

    if len(nat_candidates) != 1:
        raise RuntimeError(f"Expected exactly 1 OnVideoNaturalSizeChange match, got {len(nat_candidates)}")
    res.update(nat_candidates[0])

    # 4. Compute dynamic Cave #1 & Cave #2 exact layout sizes for the resolved struct offsets
    dummy_c1 = build_cave1_from_offsets(0x11D0BF40, 0x0F28B478, 0x7FFB00001000, res, delay_ms=200)
    dummy_c2 = build_cave2_from_offsets(
        0x11D0BF40 + len(dummy_c1),
        0x0107C4C0,
        0x0F28B3E0,
        res,
        cave2_total_size=CAVE_TOTAL_BYTES - len(dummy_c1),
    )
    cave1_size = len(dummy_c1)
    cave2_size = len(dummy_c2)
    assert cave1_size + cave2_size == CAVE_TOTAL_BYTES

    # 5. 3-Tier >= 192-Byte Executable Code Cave Discovery (.pdata & ±2 GiB rel32 verified)
    cave_rva = None
    cave_source = None
    vsize_end_rva = t_va + text_sec["vsize"]
    raw_end_rva = t_va + text_sec["raw_size"]
    cand_tail_rva = (raw_end_rva - CAVE_TOTAL_BYTES) & ~15
    if cand_tail_rva >= vsize_end_rva and raw_end_rva - cand_tail_rva >= CAVE_TOTAL_BYTES:
        foff_start = t_raw + (cand_tail_rva - t_va)
        if buf[foff_start : foff_start + CAVE_TOTAL_BYTES] == (b"\xCC" * CAVE_TOTAL_BYTES):
            if not pdata_overlaps_range(buf, pdata_sec, cand_tail_rva, cand_tail_rva + CAVE_TOTAL_BYTES):
                cave_rva = cand_tail_rva
                cave_source = "TIER1_TEXT_TAIL_CC"

    if cave_rva is None:
        pat_cc = re.compile(rb"\xCC{208,}")
        pos_end = t_end
        while pos_end > t_raw and cave_rva is None:
            pos_lo = max(t_raw, pos_end - 0x400000)
            cc_hits = list(pat_cc.finditer(buf, pos_lo, pos_end))
            for cm in reversed(cc_hits):
                aligned_rva = ((t_va + (cm.start() - t_raw)) + 15) & ~15
                end_cc_rva = t_va + (cm.end() - t_raw)
                if end_cc_rva - aligned_rva >= CAVE_TOTAL_BYTES:
                    if not pdata_overlaps_range(buf, pdata_sec, aligned_rva, aligned_rva + CAVE_TOTAL_BYTES):
                        cave_rva = aligned_rva
                        cave_source = "TIER2A_TEXT_INTERNAL_CC"
                        break
            pos_end = pos_lo + 256 if pos_lo > t_raw else t_raw

    if cave_rva is None:
        for sec in pe["sections"]:
            if sec["name"] == ".text":
                continue
            if (sec["chars"] & IMAGE_SCN_MEM_EXECUTE) and not (sec["chars"] & IMAGE_SCN_MEM_WRITE):
                sec_vend = sec["va"] + sec["vsize"]
                page_end = (sec_vend + pe["sect_align"] - 1) & ~(pe["sect_align"] - 1)
                aligned_rva = (sec_vend + 15) & ~15
                if page_end - aligned_rva >= CAVE_TOTAL_BYTES:
                    if not pdata_overlaps_range(buf, pdata_sec, aligned_rva, aligned_rva + CAVE_TOTAL_BYTES):
                        cave_rva = aligned_rva
                        cave_source = f"TIER2B_EXEC_SEC_{sec['name']}_SLACK"
                        break

    if cave_rva is None:
        raise RuntimeError("Failed to find >= 192-byte executable code cave")

    for check_rva in (
        res["rva_hook1_callsite"],
        res["rva_hook2_callsite"],
        res["rva_weakptr_dtor"],
        res["rva_on_output_rect_change"],
        res["rva_init_dcomp_prologue"],
    ):
        if not (-0x7FFFFF00 <= (cave_rva - check_rva) <= 0x7FFFFF00):
            raise RuntimeError(f"Cave 0x{cave_rva:08X} out of rel32 range of 0x{check_rva:08X}")

    res["rva_cave1"] = cave_rva
    res["rva_cave2"] = cave_rva + cave1_size
    res["cave1_size"] = cave1_size
    res["cave2_size"] = cave2_size
    res["cave_source"] = cave_source
    res["allow_strings_used"] = allow_strings
    res["timedatestamp"] = pe["timedatestamp"]
    res["size_of_image"] = pe["size_of_image"]

    # Extract exact on-disk / virtual expected bytes for live ReadProcessMemory verification
    res["expected_hook1_prefix_hex"] = read_pe_virtual_bytes(buf, pe, res["rva_hook1_prefix"], 8).hex()
    res["expected_hook1_orig_call_hex"] = read_pe_virtual_bytes(buf, pe, res["rva_hook1_callsite"], 5).hex()
    res["expected_hook1_postfix_hex"] = read_pe_virtual_bytes(buf, pe, res["rva_hook1_callsite"] + 5, 7).hex()
    res["expected_hook2_prefix_hex"] = read_pe_virtual_bytes(buf, pe, res["rva_hook2_prefix"], 6).hex()
    res["expected_hook2_orig_call_hex"] = read_pe_virtual_bytes(buf, pe, res["rva_hook2_callsite"], 5).hex()
    res["expected_hook2_postfix_hex"] = read_pe_virtual_bytes(buf, pe, res["rva_hook2_callsite"] + 5, 7).hex()
    res["expected_size_check_hex"] = read_pe_virtual_bytes(
        buf, pe, res["rva_size_check"], res["size_check_len"]
    ).hex()
    res["expected_orc_prologue_hex"] = read_pe_virtual_bytes(
        buf, pe, res["rva_on_output_rect_change"], 11
    ).hex()
    res["expected_init_dcomp_prologue_hex"] = read_pe_virtual_bytes(
        buf, pe, res["rva_init_dcomp_prologue"], 9
    ).hex()
    res["expected_init_dcomp_body_hex"] = read_pe_virtual_bytes(
        buf, pe, res["rva_init_dcomp_body"], res["init_body_chk_len"]
    ).hex()
    res["expected_unpatched_cave_hex"] = read_pe_virtual_bytes(
        buf, pe, res["rva_cave1"], CAVE_TOTAL_BYTES
    ).hex()

    res["elapsed_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)
    return res


def _cache_file_path() -> str:
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "rva_cache.json")


def _extract_version_from_path(dll_path: str) -> str:
    m = re.search(r"[\\/]([0-9]+\.[0-9]+\.[0-9]+\.[0-9]+)[\\/]msedge\.dll$", dll_path, re.IGNORECASE)
    return m.group(1) if m else "unknown"


def get_or_resolve_msedge_profile(
    dll_path: str,
    use_cache: bool = True,
    force_rescan: bool = False,
) -> dict:
    """
    2-Level (`L1` RAM + `L2` `rva_cache.json`) dynamic PE64 profile resolver keyed by
    `(normcase_path, file_size, pe_timedatestamp, size_of_image, schema_version)`.
    When `force_rescan=True` (`--no-cache`), bypasses L1/L2 cache reads to perform a fresh
    cold PE64 scan while still persisting the verified result to L1 + `rva_cache.json` (when `use_cache=True`).
    """
    t0 = time.perf_counter()
    abs_path = os.path.abspath(dll_path)
    norm_path = os.path.normcase(abs_path)
    st = os.stat(abs_path)
    with open(abs_path, "rb") as fh:
        hdr_4k = fh.read(4096)
    pe_fast = parse_pe64_headers(hdr_4k)
    cache_key = (
        f"{norm_path}|{st.st_size}|{pe_fast['timedatestamp']:08X}|"
        f"{pe_fast['size_of_image']:08X}|{CACHE_SCHEMA_VERSION}"
    )

    if use_cache and not force_rescan and cache_key in _PROFILE_MEM_CACHE:
        prof = dict(_PROFILE_MEM_CACHE[cache_key])
        prof["cache_status"] = "L1_MEM_HIT"
        prof["lookup_ms"] = round((time.perf_counter() - t0) * 1000.0, 3)
        return prof

    cache_path = _cache_file_path()
    disk_store = {"schema": CACHE_SCHEMA_VERSION, "entries": {}}
    if os.path.isfile(cache_path):
        try:
            with open(cache_path, "r", encoding="utf-8") as cf:
                loaded = json.load(cf)
            if isinstance(loaded, dict) and loaded.get("schema") == CACHE_SCHEMA_VERSION:
                disk_store = loaded
                if use_cache and not force_rescan and cache_key in disk_store.get("entries", {}):
                    prof = dict(disk_store["entries"][cache_key])
                    _PROFILE_MEM_CACHE[cache_key] = dict(prof)
                    prof["cache_status"] = "L2_DISK_HIT"
                    prof["lookup_ms"] = round((time.perf_counter() - t0) * 1000.0, 3)
                    return prof
        except Exception:
            pass

    # Cold Miss -> Zero-copy mmap PE64 scan
    with open(abs_path, "rb") as fh:
        mm = mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ)
        try:
            prof = resolve_msedge_rvas(mm, allow_strings=True)
        finally:
            mm.close()

    prof["dll_path"] = abs_path
    prof["edge_version"] = _extract_version_from_path(abs_path)
    prof["file_size"] = st.st_size
    prof["cache_key"] = cache_key
    prof["resolved_at"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")

    _PROFILE_MEM_CACHE[cache_key] = dict(prof)
    if use_cache:
        try:
            entries = disk_store.setdefault("entries", {})
            entries[cache_key] = dict(prof)
            while len(entries) > MAX_CACHE_ENTRIES:
                oldest_k = next(iter(entries))
                if oldest_k == cache_key:
                    break
                entries.pop(oldest_k, None)
            tmp_path = f"{cache_path}.tmp.{os.getpid()}"
            with open(tmp_path, "w", encoding="utf-8") as tf:
                json.dump(disk_store, tf, indent=2)
            os.replace(tmp_path, cache_path)
        except Exception:
            pass

    out = dict(prof)
    out["cache_status"] = "COLD_SCAN"
    out["lookup_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)
    return out


# ---------------------------------------------------------------------------
# Dynamic Struct-Offset Machine-Code Builders (disp8 & disp32 Safe!)
# ---------------------------------------------------------------------------
def _enc_cmp_byte_reg_off_imm0(reg_code: int, disp: int) -> bytes:
    """Encodes `cmp byte ptr [reg + disp], 0` (reg_code: 1=rcx, 6=rsi)."""
    if not (0 <= disp <= 0x7FFFFFFF):
        raise ValueError(f"Invalid displacement: {disp}")
    if disp < 0x80:
        return bytes([0x80, 0x40 | (7 << 3) | reg_code, disp, 0x00])
    return bytes([0x80, 0x80 | (7 << 3) | reg_code]) + struct.pack("<I", disp) + b"\x00"


def _enc_cmp_dword_reg_off_imm1(reg_code: int, disp: int) -> bytes:
    """Encodes `cmp dword ptr [reg + disp], 1` (reg_code: 1=rcx, 6=rsi)."""
    if disp < 0x80:
        return bytes([0x83, 0x40 | (7 << 3) | reg_code, disp, 0x01])
    return bytes([0x83, 0x80 | (7 << 3) | reg_code]) + struct.pack("<I", disp) + b"\x01"


def _enc_cmp_qword_reg_off_imm0(reg_code: int, disp: int) -> bytes:
    """Encodes `cmp qword ptr [reg + disp], 0` (reg_code: 1=rcx, 6=rsi)."""
    if disp < 0x80:
        return bytes([0x48, 0x83, 0x40 | (7 << 3) | reg_code, disp, 0x00])
    return bytes([0x48, 0x83, 0x80 | (7 << 3) | reg_code]) + struct.pack("<I", disp) + b"\x00"


def _enc_cmp_qword_rcx_off_rax(disp: int) -> bytes:
    """Encodes `cmp qword ptr [rcx + disp], rax`."""
    if disp < 0x80:
        return bytes([0x48, 0x39, 0x41, disp])
    return b"\x48\x39\x81" + struct.pack("<I", disp)


def _enc_mov_byte_rcx_off_imm0(disp: int) -> bytes:
    """Encodes `mov byte ptr [rcx + disp], 0`."""
    if disp < 0x80:
        return bytes([0xC6, 0x41, disp, 0x00])
    return b"\xC6\x81" + struct.pack("<I", disp) + b"\x00"


def build_cave1_from_offsets(
    cave1_va: int,
    orig_prologue_va: int,
    sleep_va: int,
    offsets: dict,
    delay_ms: int = DEFAULT_DELAY_MS,
) -> bytes:
    """
    Assembles Cave #1 dynamically from resolved struct offsets (`off_dcomp`, `off_out`, `off_upd`).
    On Edge `159.0.4402.78` (`off_dcomp=0x70, off_out=0x7C, off_upd=0x84`), produces the EXACT
    88-byte (`0x58`) Cave #1 verified by `verify_companion_patch.py` byte-for-byte!
    """
    off_dcomp = int(offsets["off_dcomp"])
    off_out_w = int(offsets["off_out"])
    off_out_h = off_out_w + 4
    off_upd = int(offsets["off_upd"])

    ins_cmp_dcomp = _enc_cmp_byte_reg_off_imm0(1, off_dcomp)
    ins_cmp_w = _enc_cmp_dword_reg_off_imm1(1, off_out_w)
    ins_cmp_h = _enc_cmp_dword_reg_off_imm1(1, off_out_h)
    ins_cmp_sent = _enc_cmp_qword_rcx_off_rax(off_out_w)
    ins_rearm_upd = _enc_mov_byte_rcx_off_imm0(off_upd)

    sleep_block = bytearray()
    sleep_block += b"\x51"                                              # push rcx
    sleep_block += b"\x48\x83\xEC\x20"                                  # sub rsp, 0x20
    sleep_block += b"\xB9" + struct.pack("<I", int(delay_ms))           # mov ecx, delay_ms
    call_rip_off_in_block = len(sleep_block)
    sleep_block += b"\xFF\x15\x00\x00\x00\x00"                          # call qword ptr [rip + disp32] (patched below)
    sleep_block += b"\x48\x83\xC4\x20"                                  # add rsp, 0x20
    sleep_block += b"\x59"                                              # pop rcx
    sleep_block += b"\x48\x89\xCE"                                      # mov rsi, rcx
    sleep_block += b"\x48\xB8" + struct.pack("<Q", SENTINEL_QWORD)      # movabs rax, (36<<32)|64
    sleep_block += ins_cmp_sent                                         # cmp qword ptr [rcx + off_out], rax
    sleep_block += bytes([0x75, len(ins_rearm_upd)])                    # jne jmp_orig
    sleep_block += ins_rearm_upd                                        # mov byte ptr [rcx + off_upd], 0

    # Calculate exact short-branch offsets before assembling
    off_jne1_end = len(ins_cmp_dcomp) + 2
    off_jle_w_end = off_jne1_end + len(ins_cmp_w) + 2
    off_jle_h_end = off_jle_w_end + len(ins_cmp_h) + 2
    off_jmp_orig = off_jle_h_end + len(sleep_block)
    off_early_ret = off_jmp_orig + 5
    code_end = off_early_ret + 1

    # Place 8-byte `sleep_va` pointer at >= +0x50 (8-byte aligned), preserving exact 88B size when code_end <= 0x50
    ptr_off = max(0x50, (code_end + 7) & ~7)
    call_next_off = off_jle_h_end + call_rip_off_in_block + 6
    struct.pack_into("<i", sleep_block, call_rip_off_in_block + 2, ptr_off - call_next_off)

    rel_prol = orig_prologue_va - (cave1_va + off_early_ret)
    if not (-0x80000000 <= rel_prol <= 0x7FFFFFFF):
        raise ValueError(f"Prologue jump displacement out of rel32 range: 0x{rel_prol:X}")

    code = bytearray()
    code += ins_cmp_dcomp
    code += bytes([0x75, off_jmp_orig - off_jne1_end])
    code += ins_cmp_w
    code += bytes([0x7E, off_early_ret - off_jle_w_end])
    code += ins_cmp_h
    code += bytes([0x7E, off_early_ret - off_jle_h_end])
    code += sleep_block
    assert len(code) == off_jmp_orig
    code += b"\xE9" + struct.pack("<i", rel_prol)
    code += b"\xC3"
    assert len(code) == code_end
    code += b"\xCC" * (ptr_off - len(code))
    code += struct.pack("<Q", int(sleep_va))
    return bytes(code)


def build_cave2_from_offsets(
    cave2_va: int,
    weakptr_dtor_va: int,
    on_output_rect_change_va: int,
    offsets: dict,
    cave2_total_size: int = CAVE2_DEFAULT_SIZE,
) -> bytes:
    """
    Assembles Cave #2 dynamically from resolved struct offsets (`off_ext`, `off_dcomp`, `off_nat`,
    `off_out`, `off_upd`, `subobj_delta`). On Edge `159.0.4402.78`, produces the EXACT 104-byte
    (`91` code bytes + `13` `0xCC`) Cave #2 verified by `verify_companion_patch.py` byte-for-byte!
    """
    delta = int(offsets["subobj_delta"])
    if not (0 < delta <= 0x7F):
        raise ValueError(f"Unsupported secondary base delta: {delta}")
    rsi_dcomp = int(offsets["off_dcomp"]) - delta
    rsi_out = int(offsets["off_out"]) - delta
    rsi_upd = int(offsets["off_upd"]) - delta
    rsi_ext = int(offsets["off_ext"]) - delta
    rsi_nat_w = int(offsets["off_nat"]) - delta
    rsi_nat_h = rsi_nat_w + 4

    guards = [
        (_enc_cmp_byte_reg_off_imm0(6, rsi_dcomp), 0x75),    # jne done
        (_enc_cmp_qword_reg_off_imm0(6, rsi_out), 0x75),     # jne done
        (_enc_cmp_byte_reg_off_imm0(6, rsi_upd), 0x75),      # jne done
        (_enc_cmp_qword_reg_off_imm0(6, rsi_ext), 0x74),     # je  done
        (_enc_cmp_dword_reg_off_imm1(6, rsi_nat_w), 0x7E),   # jle done
        (_enc_cmp_dword_reg_off_imm1(6, rsi_nat_h), 0x7E),   # jle done
    ]

    tail_call_orc = bytearray()
    tail_call_orc += b"\x48\xC7\x44\x24\x20\x00\x00\x00\x00"              # mov qword ptr [rsp + 0x20], 0
    tail_call_orc += b"\xC7\x44\x24\x28" + struct.pack("<I", SENTINEL_W)  # mov dword ptr [rsp + 0x28], 64
    tail_call_orc += b"\xC7\x44\x24\x2C" + struct.pack("<I", SENTINEL_H)  # mov dword ptr [rsp + 0x2c], 36
    tail_call_orc += b"\x48\x8D\x4E" + struct.pack("b", -delta)           # lea rcx, [rsi - subobj_delta]
    tail_call_orc += b"\x48\x8D\x54\x24\x20"                              # lea rdx, [rsp + 0x20]
    tail_call_orc += b"\xE8\x00\x00\x00\x00"                              # call OnOutputRectChange (patched below)

    guards_total_len = sum(len(ins) + 2 for ins, _ in guards)
    off_done = 4 + 5 + guards_total_len + len(tail_call_orc)

    rel_dtor = weakptr_dtor_va - (cave2_va + 9)
    rel_orc = on_output_rect_change_va - (cave2_va + off_done)
    if not (-0x80000000 <= rel_dtor <= 0x7FFFFFFF):
        raise ValueError(f"WeakPtr::~WeakPtr call displacement out of rel32 range: 0x{rel_dtor:X}")
    if not (-0x80000000 <= rel_orc <= 0x7FFFFFFF):
        raise ValueError(f"OnOutputRectChange call displacement out of rel32 range: 0x{rel_orc:X}")
    struct.pack_into("<i", tail_call_orc, len(tail_call_orc) - 4, rel_orc)

    code = bytearray()
    code += b"\x48\x83\xEC\x38"                                           # sub rsp, 0x38
    code += b"\xE8" + struct.pack("<i", rel_dtor)                         # call WeakPtr::~WeakPtr
    for ins, jcc_op in guards:
        code += ins
        jcc_next = len(code) + 2
        disp8 = off_done - jcc_next
        if not (0 <= disp8 <= 0x7F):
            raise ValueError(f"Cave #2 guard branch disp8 overflow: {disp8}")
        code += bytes([jcc_op, disp8])
    code += tail_call_orc
    assert len(code) == off_done
    code += b"\x48\x83\xC4\x38"                                           # add rsp, 0x38
    code += b"\xC3"                                                       # ret
    if len(code) > cave2_total_size:
        raise ValueError(f"Cave #2 code ({len(code)}B) exceeds cave2_total_size ({cave2_total_size}B)")
    code += b"\xCC" * (cave2_total_size - len(code))
    return bytes(code)


def build_cave1(
    cave1_va: int,
    orig_prologue_va: int,
    sleep_va: int,
    delay_ms: int = DEFAULT_DELAY_MS,
) -> bytes:
    return build_cave1_from_offsets(cave1_va, orig_prologue_va, sleep_va, REF_159_EXPECTED, delay_ms=delay_ms)


def build_cave2(
    cave2_va: int,
    weakptr_dtor_va: int,
    on_output_rect_change_va: int,
) -> bytes:
    return build_cave2_from_offsets(
        cave2_va, weakptr_dtor_va, on_output_rect_change_va, REF_159_EXPECTED, CAVE2_DEFAULT_SIZE
    )


def build_combined_caves_for_profile(
    msedge_base: int,
    sleep_va: int,
    profile: dict,
    delay_ms: int = DEFAULT_DELAY_MS,
) -> tuple[bytes, bytes, bytes]:
    c1 = build_cave1_from_offsets(
        msedge_base + profile["rva_cave1"],
        msedge_base + profile["rva_init_dcomp_prologue"],
        sleep_va,
        profile,
        delay_ms=delay_ms,
    )
    c2 = build_cave2_from_offsets(
        msedge_base + profile["rva_cave2"],
        msedge_base + profile["rva_weakptr_dtor"],
        msedge_base + profile["rva_on_output_rect_change"],
        profile,
        cave2_total_size=CAVE_TOTAL_BYTES - len(c1),
    )
    combined = c1 + c2
    assert len(combined) == CAVE_TOTAL_BYTES
    return c1, c2, combined


# ---------------------------------------------------------------------------
# Strict Process Enumeration & Non-LPAC Renderer Classification
# ---------------------------------------------------------------------------
def get_local_kernel32_sleep_offset() -> tuple[int, int]:
    k32_base = kernel32.GetModuleHandleW("kernel32.dll")
    if not k32_base:
        raise RuntimeError("GetModuleHandleW('kernel32.dll') failed")
    sleep_va = kernel32.GetProcAddress(k32_base, b"Sleep")
    if not sleep_va:
        raise RuntimeError("GetProcAddress(kernel32, 'Sleep') failed")
    return int(k32_base), int(sleep_va) - int(k32_base)


def get_process_command_line(h_proc) -> str:
    buf_size = 16384
    buf = ctypes.create_string_buffer(buf_size)
    ret_len = wintypes.ULONG(0)
    status = ntdll.NtQueryInformationProcess(
        h_proc, ProcessCommandLineInformation, buf, buf_size, ctypes.byref(ret_len)
    )
    if status != 0:
        return ""
    us = UNICODE_STRING.from_buffer_copy(buf)
    if not us.Buffer or us.Length == 0:
        return ""
    off = us.Buffer - ctypes.addressof(buf)
    if 0 <= off <= buf_size - us.Length:
        return buf.raw[off : off + us.Length].decode("utf-16le", errors="replace")
    return ""


_EDGE_RENDERER_TYPE_RE = re.compile(r"(?:^|\s)--type=renderer(?:\s|$)")
_EDGE_TYPE_ARG_RE = re.compile(r'--type=([^\s"]+)')
_EDGE_UTILITY_SUB_RE = re.compile(r'--utility-sub-type=([^\s"]+)')
_EDGE_DISABLE_GPU_RE = re.compile(r"(?:^|\s)--disable-gpu(?:\s|$)")
_EDGE_CRASH_COUNT_RE = re.compile(r"--gpu-recent-crash-count=(\d+)")
_EDGE_PROFILE_DIR_RE = re.compile(r'--profile-directory=(?:"([^"]+)"|([^\s"]+))')


def classify_edge_cmdline(cmdline: str) -> tuple[bool, str]:
    if not cmdline:
        return False, "UNKNOWN_NO_CMDLINE"
    has_utility_sub = "--utility-sub-type" in cmdline
    if "--type=renderer" in cmdline and not has_utility_sub:
        if _EDGE_RENDERER_TYPE_RE.search(cmdline):
            if "--extension-process" in cmdline:
                return False, "RENDERER_EXT_SKIPPED"
            return True, "RENDERER_WEB"
    if "MediaFoundationService" in cmdline:
        return False, "MF_CDM_LPAC_SKIPPED"
    if "--type=" not in cmdline:
        return False, "BROWSER_ROOT_SKIPPED"
    m_type = _EDGE_TYPE_ARG_RE.search(cmdline)
    if not m_type:
        return False, "BROWSER_ROOT_SKIPPED"
    t_val = m_type.group(1)
    if t_val == "gpu-process":
        return False, "GPU_PROCESS_SKIPPED"
    if has_utility_sub:
        m_sub = _EDGE_UTILITY_SUB_RE.search(cmdline)
        sub_short = m_sub.group(1).split(".")[-1] if m_sub else "utility"
        return False, f"UTILITY_{sub_short}_SKIPPED"
    return False, f"OTHER_{t_val}_SKIPPED"


def enumerate_edge_processes() -> list[dict]:
    results = []
    h_snap = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if h_snap == INVALID_HANDLE_VALUE or not h_snap:
        return results
    try:
        pe32 = PROCESSENTRY32W()
        pe32.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        if not kernel32.Process32FirstW(h_snap, ctypes.byref(pe32)):
            return results
        while True:
            if pe32.szExeFile.lower() == "msedge.exe":
                pid = int(pe32.th32ProcessID)
                cmdline = ""
                h_lim = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
                if h_lim:
                    try:
                        cmdline = get_process_command_line(h_lim)
                    finally:
                        kernel32.CloseHandle(h_lim)
                is_target, role = classify_edge_cmdline(cmdline)
                results.append(
                    {
                        "pid": pid,
                        "is_target": is_target,
                        "role": role,
                        "cmdline": cmdline,
                    }
                )
            if not kernel32.Process32NextW(h_snap, ctypes.byref(pe32)):
                break
    finally:
        kernel32.CloseHandle(h_snap)
    return results


def find_renderer_modules(pid: int) -> dict:
    mods = {}
    h_snap = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPMODULE, pid)
    if h_snap == INVALID_HANDLE_VALUE or not h_snap:
        return mods
    try:
        me32 = MODULEENTRY32W()
        me32.dwSize = ctypes.sizeof(MODULEENTRY32W)
        if not kernel32.Module32FirstW(h_snap, ctypes.byref(me32)):
            return mods
        while True:
            name = me32.szModule.lower()
            if name in ("msedge.dll", "kernel32.dll"):
                mods[name] = {
                    "base": int(me32.modBaseAddr or 0),
                    "size": int(me32.modBaseSize),
                    "path": me32.szExePath,
                }
            if len(mods) == 2:
                break
            if not kernel32.Module32NextW(h_snap, ctypes.byref(me32)):
                break
    finally:
        kernel32.CloseHandle(h_snap)
    return mods


def discover_installed_msedge_dlls() -> list[str]:
    """
    Locates active and installed `msedge.dll` paths across running Edge renderers,
    Edge `BLBeacon` / `EdgeUpdate` registry keys, and Program Files directories.
    """
    seen_norm = set()
    paths = []

    def _add(p: str):
        if p and os.path.isfile(p):
            np = os.path.normcase(os.path.abspath(p))
            if np not in seen_norm:
                seen_norm.add(np)
                paths.append(os.path.abspath(p))

    for proc in enumerate_edge_processes():
        if proc["is_target"]:
            mods = find_renderer_modules(proc["pid"])
            if "msedge.dll" in mods:
                _add(mods["msedge.dll"].get("path", ""))

    reg_versions = []
    for root, subkey, val_name in (
        (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Edge\BLBeacon", "version"),
        (
            winreg.HKEY_LOCAL_MACHINE,
            r"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{56EB18F8-B008-4CBD-B6D2-8C97FE7E9062}",
            "pv",
        ),
        (
            winreg.HKEY_LOCAL_MACHINE,
            r"SOFTWARE\Microsoft\EdgeUpdate\Clients\{56EB18F8-B008-4CBD-B6D2-8C97FE7E9062}",
            "pv",
        ),
    ):
        try:
            with winreg.OpenKey(root, subkey) as k:
                v, _ = winreg.QueryValueEx(k, val_name)
                if isinstance(v, str) and v:
                    reg_versions.append(v)
        except OSError:
            pass

    app_roots = [
        os.path.expandvars(r"%ProgramFiles(x86)%\Microsoft\Edge\Application"),
        os.path.expandvars(r"%ProgramFiles%\Microsoft\Edge\Application"),
        os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\Edge\Application"),
    ]
    for ver in reg_versions:
        for ar in app_roots:
            _add(os.path.join(ar, ver, "msedge.dll"))

    for ar in app_roots:
        if os.path.isdir(ar):
            for cand in sorted(glob.glob(os.path.join(ar, "*", "msedge.dll")), reverse=True):
                _add(cand)
    return paths


# ---------------------------------------------------------------------------
# Safe Remote Memory Inspection & Patch / Hot-Upgrade / Unpatch Routines
# ---------------------------------------------------------------------------
def rpm_exact(h_proc, addr: int, size: int) -> bytes | None:
    buf = ctypes.create_string_buffer(size)
    n_read = ctypes.c_size_t(0)
    ok = kernel32.ReadProcessMemory(h_proc, ctypes.c_void_p(addr), buf, size, ctypes.byref(n_read))
    if not ok or n_read.value != size:
        return None
    return buf.raw


def query_page_protect(h_proc, addr: int) -> int:
    mbi = MEMORY_BASIC_INFORMATION()
    got = kernel32.VirtualQueryEx(h_proc, ctypes.c_void_p(addr), ctypes.byref(mbi), ctypes.sizeof(mbi))
    if not got:
        return 0
    return int(mbi.Protect)


def write_exec_patch(h_proc, addr: int, payload: bytes) -> tuple[bool, str]:
    size = len(payload)
    old_prot = wintypes.DWORD(0)
    if not kernel32.VirtualProtectEx(
        h_proc, ctypes.c_void_p(addr), size, PAGE_EXECUTE_READWRITE, ctypes.byref(old_prot)
    ):
        return False, f"VirtualProtectEx(RWX) err={ctypes.get_last_error()}"

    src_buf = ctypes.create_string_buffer(payload, size)
    n_written = ctypes.c_size_t(0)
    ok_w = kernel32.WriteProcessMemory(
        h_proc, ctypes.c_void_p(addr), src_buf, size, ctypes.byref(n_written)
    )
    w_err = 0 if (ok_w and n_written.value == size) else ctypes.get_last_error()
    kernel32.FlushInstructionCache(h_proc, ctypes.c_void_p(addr), size)

    dummy_prot = wintypes.DWORD(0)
    ok_r = kernel32.VirtualProtectEx(
        h_proc, ctypes.c_void_p(addr), size, PAGE_EXECUTE_READ, ctypes.byref(dummy_prot)
    )
    r_err = 0 if ok_r else ctypes.get_last_error()

    if not ok_w or n_written.value != size:
        return False, f"WriteProcessMemory err={w_err}"
    if not ok_r:
        return False, f"VirtualProtectEx(restore 0x20) err={r_err}"

    verify_bytes = rpm_exact(h_proc, addr, size)
    if verify_bytes != payload:
        return False, "Read-back mismatch after write"
    return True, "OK"


def verify_and_inspect_renderer(
    h_proc,
    msedge_base: int,
    remote_k32_base: int,
    sleep_offset: int,
    delay_ms: int = DEFAULT_DELAY_MS,
    msedge_path: str | None = None,
    profile: dict | None = None,
) -> dict:
    """
    Dynamically resolves (or reuses cached) RVAs & struct offsets for `msedge_path`,
    then verifies all 7 live anchor byte windows in target Renderer RAM (fail-closed!).
    """
    if profile is None:
        if not msedge_path:
            installed = discover_installed_msedge_dlls()
            if not installed:
                return {"state": "RESOLVE_FAILED", "reason": "Could not locate msedge.dll path"}
            msedge_path = installed[0]
        try:
            profile = get_or_resolve_msedge_profile(msedge_path, use_cache=True)
        except Exception as exc:
            return {"state": "RESOLVE_FAILED", "reason": f"Dynamic PE64 RVA scan failed: {exc}"}

    rva_cave1 = profile["rva_cave1"]
    rva_cave2 = profile["rva_cave2"]
    cave1_size = profile["cave1_size"]
    rva_h1_pre = profile["rva_hook1_prefix"]
    rva_h1_call = profile["rva_hook1_callsite"]
    rva_h2_pre = profile["rva_hook2_prefix"]
    rva_h2_call = profile["rva_hook2_callsite"]

    exp_h1_pre = bytes.fromhex(profile["expected_hook1_prefix_hex"])
    exp_h1_orig = bytes.fromhex(profile["expected_hook1_orig_call_hex"])
    exp_h1_post = bytes.fromhex(profile["expected_hook1_postfix_hex"])
    exp_h2_pre = bytes.fromhex(profile["expected_hook2_prefix_hex"])
    exp_h2_orig = bytes.fromhex(profile["expected_hook2_orig_call_hex"])
    exp_h2_post = bytes.fromhex(profile["expected_hook2_postfix_hex"])
    exp_size_chk = bytes.fromhex(profile["expected_size_check_hex"])
    exp_orc_prol = bytes.fromhex(profile["expected_orc_prologue_hex"])
    exp_idc_prol = bytes.fromhex(profile["expected_init_dcomp_prologue_hex"])
    exp_idc_body = bytes.fromhex(profile["expected_init_dcomp_body_hex"])
    exp_unpatched_cave = bytes.fromhex(profile["expected_unpatched_cave_hex"])

    exp_h1_patched = b"\xE8" + struct.pack("<i", rva_cave2 - (rva_h1_call + 5))
    exp_h2_patched = b"\xE8" + struct.pack("<i", rva_cave1 - (rva_h2_call + 5))

    cave_va = msedge_base + rva_cave1
    hook1_va = msedge_base + rva_h1_call
    hook2_va = msedge_base + rva_h2_call
    sleep_va = remote_k32_base + sleep_offset
    expected_c1, expected_c2, expected_combined = build_combined_caves_for_profile(
        msedge_base, sleep_va, profile, delay_ms=delay_ms
    )

    b_hook1 = rpm_exact(h_proc, msedge_base + rva_h1_pre, 20)
    b_hook2 = rpm_exact(h_proc, msedge_base + rva_h2_pre, 18)
    b_size_chk = rpm_exact(h_proc, msedge_base + profile["rva_size_check"], len(exp_size_chk))
    b_orc = rpm_exact(h_proc, msedge_base + profile["rva_on_output_rect_change"], len(exp_orc_prol))
    b_prol = rpm_exact(h_proc, msedge_base + profile["rva_init_dcomp_prologue"], len(exp_idc_prol))
    b_body = rpm_exact(h_proc, msedge_base + profile["rva_init_dcomp_body"], len(exp_idc_body))
    b_cave = rpm_exact(h_proc, cave_va, CAVE_TOTAL_BYTES)

    prot_hook1 = query_page_protect(h_proc, hook1_va)
    prot_hook2 = query_page_protect(h_proc, hook2_va)
    prot_cave = query_page_protect(h_proc, cave_va)

    if not all((b_hook1, b_hook2, b_size_chk, b_orc, b_prol, b_body, b_cave)):
        return {"state": "RPM_FAILED", "reason": "Failed to read one or more dynamically resolved RVA anchors"}

    if b_hook1[:8] != exp_h1_pre or b_hook1[13:20] != exp_h1_post:
        return {"state": "RVA_MISMATCH", "reason": f"0x{rva_h1_pre:X} Hook #1 prefix/postfix mismatch"}
    if b_hook2[:6] != exp_h2_pre or b_hook2[11:18] != exp_h2_post:
        return {"state": "RVA_MISMATCH", "reason": f"0x{rva_h2_pre:X} Hook #2 prefix/postfix mismatch"}
    if b_size_chk != exp_size_chk:
        return {"state": "RVA_MISMATCH", "reason": f"0x{profile['rva_size_check']:X} size-check mismatch"}
    if b_orc != exp_orc_prol:
        return {"state": "RVA_MISMATCH", "reason": f"0x{profile['rva_on_output_rect_change']:X} ORC prologue mismatch"}
    if b_prol != exp_idc_prol:
        return {"state": "RVA_MISMATCH", "reason": f"0x{profile['rva_init_dcomp_prologue']:X} InitDCOMP prologue mismatch"}
    if b_body != exp_idc_body:
        return {"state": "RVA_MISMATCH", "reason": f"0x{profile['rva_init_dcomp_body']:X} InitDCOMP body mismatch"}

    call1_5b = b_hook1[8:13]
    call2_5b = b_hook2[6:11]

    base_info = {
        "profile": profile,
        "edge_version": profile.get("edge_version", "unknown"),
        "cave_va": cave_va,
        "hook1_va": hook1_va,
        "hook2_va": hook2_va,
        "call1_5b": call1_5b,
        "call2_5b": call2_5b,
        "exp_h1_orig": exp_h1_orig,
        "exp_h2_orig": exp_h2_orig,
        "exp_h1_patched": exp_h1_patched,
        "exp_h2_patched": exp_h2_patched,
        "exp_unpatched_cave": exp_unpatched_cave,
        "prot_hook1": prot_hook1,
        "prot_hook2": prot_hook2,
        "prot_cave": prot_cave,
        "expected_c1": expected_c1,
        "expected_c2": expected_c2,
        "expected_combined": expected_combined,
    }

    if call1_5b == exp_h1_patched and call2_5b == exp_h2_patched and b_cave == expected_combined:
        return {**base_info, "state": "PATCHED_V3"}

    if call1_5b == exp_h1_orig and call2_5b == exp_h2_orig and b_cave == exp_unpatched_cave:
        return {**base_info, "state": "UNPATCHED"}

    if (
        call1_5b == exp_h1_orig
        and call2_5b == exp_h2_patched
        and b_cave[:2] == expected_c1[:2]
        and b_cave[V1_TRAMPOLINE_SIZE:] == exp_unpatched_cave[V1_TRAMPOLINE_SIZE:]
    ):
        return {**base_info, "state": "PATCHED_V1"}

    if (
        call1_5b == exp_h1_patched
        and call2_5b == exp_h2_patched
        and b_cave[:2] == expected_c1[:2]
        and b_cave[cave1_size:] == expected_c2
    ):
        return {**base_info, "state": "PATCHED_DIFF_DELAY"}

    # ARCH-05: Recognize mid-patch / interrupted partial write (`cave` written before `hook2`/`hook1`)
    # so concurrent `--once` + `--daemon` never strands a renderer in unrecoverable `UNKNOWN_BYTES`.
    if (
        call1_5b in (exp_h1_orig, exp_h1_patched)
        and call2_5b in (exp_h2_orig, exp_h2_patched)
        and b_cave in (exp_unpatched_cave, expected_combined)
    ):
        return {**base_info, "state": "PARTIAL_PATCH_V3"}

    return {
        "state": "UNKNOWN_BYTES",
        "reason": (
            f"Unexpected call1={call1_5b.hex()} call2={call2_5b.hex()} "
            f"cave_head={b_cave[:16].hex()}"
        ),
    }


def patch_single_renderer(
    pid: int,
    sleep_offset: int,
    delay_ms: int = DEFAULT_DELAY_MS,
    force_refresh: bool = False,
) -> tuple[str, str]:
    mods = find_renderer_modules(pid)
    if "msedge.dll" not in mods or not mods["msedge.dll"]["base"]:
        return "SKIP_INIT", "msedge.dll not yet loaded"
    if "kernel32.dll" not in mods or not mods["kernel32.dll"]["base"]:
        return "SKIP_INIT", "kernel32.dll not yet loaded"

    h_proc = kernel32.OpenProcess(RENDERER_PATCH_ACCESS, False, pid)
    if not h_proc:
        return "OPEN_ERR", f"OpenProcess err={ctypes.get_last_error()}"

    try:
        info = verify_and_inspect_renderer(
            h_proc,
            mods["msedge.dll"]["base"],
            mods["kernel32.dll"]["base"],
            sleep_offset,
            delay_ms=delay_ms,
            msedge_path=mods["msedge.dll"].get("path"),
        )
        st = info["state"]
        if st == "PATCHED_V3" and not force_refresh:
            rx_ok = (
                info["prot_hook1"] == PAGE_EXECUTE_READ
                and info["prot_hook2"] == PAGE_EXECUTE_READ
                and info["prot_cave"] == PAGE_EXECUTE_READ
            )
            return (
                "ALREADY_PATCHED",
                f"v3_2hook edge={info['edge_version']} "
                f"prot=(0x{info['prot_hook1']:x},0x{info['prot_hook2']:x},0x{info['prot_cave']:x}) rx_ok={rx_ok}",
            )
        if st not in ("UNPATCHED", "PATCHED_V1", "PATCHED_DIFF_DELAY", "PATCHED_V3", "PARTIAL_PATCH_V3"):
            return st, info.get("reason", "")

        # Disarm active callsites FIRST when hot-upgrading or refreshing so no thread executes inside cave!
        if st in ("PATCHED_V1", "PATCHED_DIFF_DELAY", "PATCHED_V3", "PARTIAL_PATCH_V3"):
            if info["call1_5b"] != info["exp_h1_orig"]:
                ok_u1, msg_u1 = write_exec_patch(h_proc, info["hook1_va"], info["exp_h1_orig"])
                if not ok_u1:
                    return "DISARM_HOOK1_ERR", msg_u1
            if info["call2_5b"] != info["exp_h2_orig"]:
                ok_u2, msg_u2 = write_exec_patch(h_proc, info["hook2_va"], info["exp_h2_orig"])
                if not ok_u2:
                    return "DISARM_HOOK2_ERR", msg_u2

        # Step 1: Write & flush 192B combined caves, restoring PAGE_EXECUTE_READ (0x20)
        ok_c, msg_c = write_exec_patch(h_proc, info["cave_va"], info["expected_combined"])
        if not ok_c:
            return "WRITE_CAVE_ERR", msg_c

        # Step 2: Arm Hook #2 (Cave #1) FIRST so 200ms deferral + [+0x84]=0 re-arm is live before Hook #1!
        ok_h2, msg_h2 = write_exec_patch(h_proc, info["hook2_va"], info["exp_h2_patched"])
        if not ok_h2:
            write_exec_patch(h_proc, info["cave_va"], info["exp_unpatched_cave"])
            return "WRITE_HOOK2_ERR", msg_h2

        # Step 3: Arm Hook #1 (Cave #2), restoring PAGE_EXECUTE_READ (0x20)
        ok_h1, msg_h1 = write_exec_patch(h_proc, info["hook1_va"], info["exp_h1_patched"])
        if not ok_h1:
            write_exec_patch(h_proc, info["hook2_va"], info["exp_h2_orig"])
            write_exec_patch(h_proc, info["cave_va"], info["exp_unpatched_cave"])
            return "WRITE_HOOK1_ERR", msg_h1

        p_h1 = query_page_protect(h_proc, info["hook1_va"])
        p_h2 = query_page_protect(h_proc, info["hook2_va"])
        p_cv = query_page_protect(h_proc, info["cave_va"])
        prof = info["profile"]
        tag = "hot_upgraded_to_v3" if st != "UNPATCHED" else "v3_2hook"
        return (
            "PATCHED_NOW",
            f"{tag} edge={info['edge_version']} h1=0x{prof['rva_hook1_callsite']:X} "
            f"h2=0x{prof['rva_hook2_callsite']:X} cave=0x{prof['rva_cave1']:X} "
            f"delay={delay_ms}ms prot=(0x{p_h1:x},0x{p_h2:x},0x{p_cv:x})",
        )
    finally:
        kernel32.CloseHandle(h_proc)


def unpatch_single_renderer(pid: int, sleep_offset: int, delay_ms: int = DEFAULT_DELAY_MS) -> tuple[str, str]:
    mods = find_renderer_modules(pid)
    if "msedge.dll" not in mods or not mods["msedge.dll"]["base"]:
        return "SKIP_NO_MSEDGE", "msedge.dll not loaded"
    if "kernel32.dll" not in mods or not mods["kernel32.dll"]["base"]:
        return "SKIP_NO_K32", "kernel32.dll not loaded"

    h_proc = kernel32.OpenProcess(RENDERER_PATCH_ACCESS, False, pid)
    if not h_proc:
        return "OPEN_ERR", f"OpenProcess err={ctypes.get_last_error()}"

    try:
        info = verify_and_inspect_renderer(
            h_proc,
            mods["msedge.dll"]["base"],
            mods["kernel32.dll"]["base"],
            sleep_offset,
            delay_ms=delay_ms,
            msedge_path=mods["msedge.dll"].get("path"),
        )
        st = info["state"]
        if st == "UNPATCHED":
            return "ALREADY_UNPATCHED", "clean original bytes"
        if st not in ("PATCHED_V3", "PATCHED_V1", "PATCHED_DIFF_DELAY", "PARTIAL_PATCH_V3"):
            return st, info.get("reason", "")

        if info["call1_5b"] != info["exp_h1_orig"]:
            ok1, msg1 = write_exec_patch(h_proc, info["hook1_va"], info["exp_h1_orig"])
            if not ok1:
                return "RESTORE_HOOK1_ERR", msg1
        if info["call2_5b"] != info["exp_h2_orig"]:
            ok2, msg2 = write_exec_patch(h_proc, info["hook2_va"], info["exp_h2_orig"])
            if not ok2:
                return "RESTORE_HOOK2_ERR", msg2

        ok3, msg3 = write_exec_patch(h_proc, info["cave_va"], info["exp_unpatched_cave"])
        if not ok3:
            return "RESTORE_CAVE_ERR", msg3

        p_h1 = query_page_protect(h_proc, info["hook1_va"])
        p_h2 = query_page_protect(h_proc, info["hook2_va"])
        p_cv = query_page_protect(h_proc, info["cave_va"])
        return "UNPATCHED_NOW", f"restored original bytes (from {st}) prot=(0x{p_h1:x},0x{p_h2:x},0x{p_cv:x})"
    finally:
        kernel32.CloseHandle(h_proc)


# ---------------------------------------------------------------------------
# Zero-UAC 1-Click HDR<->SDR CCD Control, Edge GPU Probe & Secure Loopback API (`127.0.0.1:18924`)
# ---------------------------------------------------------------------------
QDC_ONLY_ACTIVE_PATHS = 0x00000002
DISPLAYCONFIG_DEVICE_INFO_GET_TARGET_NAME = 2
DISPLAYCONFIG_DEVICE_INFO_GET_ADAPTER_NAME = 4
DISPLAYCONFIG_DEVICE_INFO_GET_ADVANCED_COLOR_INFO = 9
DISPLAYCONFIG_DEVICE_INFO_SET_ADVANCED_COLOR_STATE = 10
DISPLAYCONFIG_DEVICE_INFO_GET_SDR_WHITE_LEVEL = 11

_HDR_TOGGLE_LOCK = threading.Lock()
_LAST_HDR_TOGGLE_TS = 0.0
_RESTART_EDGE_LOCK = threading.Lock()
_LAST_RESTART_EDGE_TS = 0.0
_DAEMON_PATCHED_COUNT_REF = [0]
_DAEMON_GPU_STATE_REF: list[dict | None] = [None]
_DAEMON_TRAY_REF: list = [None]
_VDISP_CACHE_LOCK = threading.Lock()
_VDISP_CACHE_TTL_SEC = 15.0
_VDISP_CACHE_STATE: dict = {"ts": 0.0, "enabled_count": 0, "attached_desktop_outputs": 0}
_NETFLIX_RETURN_URL_RE = re.compile(r"^https://www\.netflix\.com(?:/[A-Za-z0-9_\-/?=&%#.]*)?$")


def invalidate_vdisp_status_cache() -> None:
    with _VDISP_CACHE_LOCK:
        _VDISP_CACHE_STATE["ts"] = 0.0


def _get_cached_vdisp_counts(fallback_outputs: int) -> tuple[int, int]:
    now_m = time.monotonic()
    with _VDISP_CACHE_LOCK:
        if _VDISP_CACHE_STATE["ts"] > 0.0 and (now_m - _VDISP_CACHE_STATE["ts"]) < _VDISP_CACHE_TTL_SEC:
            return (
                int(_VDISP_CACHE_STATE["enabled_count"]),
                max(fallback_outputs, int(_VDISP_CACHE_STATE["attached_desktop_outputs"])),
            )
    enabled_virt_count = fallback_outputs
    attached_virt_outputs = fallback_outputs
    try:
        script_dir = os.path.dirname(os.path.abspath(__file__))
        if script_dir not in sys.path:
            sys.path.insert(0, script_dir)
        import toggle_virtual_displays as _vdisp

        vsnap = _vdisp.build_status_snapshot()
        topo = vsnap.get("topology", {})
        enabled_virt_count = int(topo.get("n_virtual_enabled", fallback_outputs))
        attached_virt_outputs = max(
            fallback_outputs, int(topo.get("n_virtual_attached_outputs", fallback_outputs))
        )
        with _VDISP_CACHE_LOCK:
            _VDISP_CACHE_STATE["ts"] = time.monotonic()
            _VDISP_CACHE_STATE["enabled_count"] = enabled_virt_count
            _VDISP_CACHE_STATE["attached_desktop_outputs"] = attached_virt_outputs
    except Exception:
        pass
    return enabled_virt_count, attached_virt_outputs


def probe_edge_gpu_process(procs: list[dict] | None = None) -> dict:
    """
    Inspects active `msedge.exe` process command lines (via `PROCESS_QUERY_LIMITED_INFORMATION` only,
    `0` VM handles opened) to detect mid-session GPU crash fallback (`--use-gl=disabled` /
    `--gpu-recent-crash-count=N` / `--disable-gpu-compositing`, #149) and root Browser
    `--disable-gpu-process-crash-limit` protection (#178).
    """
    edge_procs = procs if procs is not None else enumerate_edge_processes()
    gpu_pid = None
    browser_pid = None
    gl_disabled = False
    crash_count = 0
    disable_gpu_compositing = False
    crash_limit_disabled = False

    for p in edge_procs:
        cmd = p.get("cmdline") or ""
        role = p.get("role")
        if role == "GPU_PROCESS_SKIPPED":
            gpu_pid = int(p["pid"])
            if "--use-gl=disabled" in cmd or ("--disable-gpu" in cmd and _EDGE_DISABLE_GPU_RE.search(cmd)):
                gl_disabled = True
            if "--gpu-recent-crash-count=" in cmd:
                m_cr = _EDGE_CRASH_COUNT_RE.search(cmd)
                if m_cr:
                    crash_count = max(crash_count, int(m_cr.group(1)))
        elif role in ("BROWSER_ROOT_SKIPPED", "BROWSER_SKIPPED"):
            if browser_pid is None or "--disable-gpu-process-crash-limit" in cmd:
                browser_pid = int(p["pid"])
            if "--disable-gpu-process-crash-limit" in cmd:
                crash_limit_disabled = True
        elif p.get("is_target") and "--disable-gpu-compositing" in cmd:
            disable_gpu_compositing = True

    return {
        "running": gpu_pid is not None,
        "pid": gpu_pid,
        "browser_pid": browser_pid,
        "gl_disabled": bool(gl_disabled or disable_gpu_compositing),
        "disable_gpu_compositing": bool(disable_gpu_compositing),
        "crash_count": int(crash_count),
        "crash_limit_disabled": bool(crash_limit_disabled),
    }


def query_ccd_hdr_targets_and_virtual_outputs(
    include_vdisp_setupapi: bool = True,
) -> tuple[list[dict], dict]:
    """
    Queries active Windows CCD paths (`QueryDisplayConfig(QDC_ONLY_ACTIVE_PATHS)`) for monitor
    HDR10 capabilities/state (`DISPLAYCONFIG_GET_ADVANCED_COLOR_INFO`) and virtual display output
    attachment (`attached_desktop_outputs`, `< 0.3 ms` pure CCD check when `include_vdisp_setupapi=False`).
    """
    targets: list[dict] = []
    virt_ccd_outputs = 0
    num_paths = wintypes.UINT(0)
    num_modes = wintypes.UINT(0)
    if (
        user32.GetDisplayConfigBufferSizes(
            QDC_ONLY_ACTIVE_PATHS, ctypes.byref(num_paths), ctypes.byref(num_modes)
        )
        != 0
        or num_paths.value == 0
    ):
        return targets, {"enabled_count": 0, "attached_desktop_outputs": 0}

    paths = (DISPLAYCONFIG_PATH_INFO * num_paths.value)()
    modes = (DISPLAYCONFIG_MODE_INFO * max(1, num_modes.value))()
    if (
        user32.QueryDisplayConfig(
            QDC_ONLY_ACTIVE_PATHS,
            ctypes.byref(num_paths),
            paths,
            ctypes.byref(num_modes),
            modes,
            None,
        )
        != 0
    ):
        return targets, {"enabled_count": 0, "attached_desktop_outputs": 0}

    seen_targets: set[tuple[int, int, int]] = set()
    for i in range(num_paths.value):
        p = paths[i]
        ad_luid = p.targetInfo.adapterId
        tid = int(p.targetInfo.id)
        t_key = (int(ad_luid.HighPart), int(ad_luid.LowPart), tid)
        if t_key in seen_targets:
            continue
        seen_targets.add(t_key)

        aname = DISPLAYCONFIG_ADAPTER_NAME()
        aname.header.type = DISPLAYCONFIG_DEVICE_INFO_GET_ADAPTER_NAME
        aname.header.size = ctypes.sizeof(aname)
        aname.header.adapterId = ad_luid
        aname.header.id = tid
        norm_inst = ""
        if user32.DisplayConfigGetDeviceInfo(ctypes.byref(aname)) == 0 and aname.adapterDevicePath:
            raw = aname.adapterDevicePath.strip()
            idx_guid = raw.rfind("#{")
            if idx_guid != -1:
                raw = raw[:idx_guid]
            idx_q = raw.find("?\\")
            if idx_q != -1:
                raw = raw[idx_q + 2 :]
            norm_inst = raw.replace("#", "\\").upper()

        is_virtual_bus = norm_inst.startswith(("ROOT\\", "SWD\\", "UMB\\")) and not norm_inst.startswith(
            ("ROOT\\BASICDISPLAY", "ROOT\\BASICRENDER")
        )
        if is_virtual_bus:
            virt_ccd_outputs += 1

        tname = DISPLAYCONFIG_TARGET_DEVICE_NAME()
        tname.header.type = DISPLAYCONFIG_DEVICE_INFO_GET_TARGET_NAME
        tname.header.size = ctypes.sizeof(tname)
        tname.header.adapterId = ad_luid
        tname.header.id = tid
        mon_name = "Display"
        if user32.DisplayConfigGetDeviceInfo(ctypes.byref(tname)) == 0 and tname.monitorFriendlyDeviceName:
            mon_name = tname.monitorFriendlyDeviceName

        adv = DISPLAYCONFIG_GET_ADVANCED_COLOR_INFO()
        adv.header.type = DISPLAYCONFIG_DEVICE_INFO_GET_ADVANCED_COLOR_INFO
        adv.header.size = ctypes.sizeof(adv)
        adv.header.adapterId = ad_luid
        adv.header.id = tid
        hdr_supported = False
        hdr_enabled = False
        bpc = 8
        if user32.DisplayConfigGetDeviceInfo(ctypes.byref(adv)) == 0:
            hdr_supported = bool(adv.value & 0x1)
            hdr_enabled = bool((adv.value >> 1) & 0x1)
            bpc = int(adv.bitsPerColorChannel) or 8

        wl = DISPLAYCONFIG_SDR_WHITE_LEVEL()
        wl.header.type = DISPLAYCONFIG_DEVICE_INFO_GET_SDR_WHITE_LEVEL
        wl.header.size = ctypes.sizeof(wl)
        wl.header.adapterId = ad_luid
        wl.header.id = tid
        sdr_white_nits = 80.0
        if user32.DisplayConfigGetDeviceInfo(ctypes.byref(wl)) == 0 and wl.SDRWhiteLevel > 0:
            sdr_white_nits = round((float(wl.SDRWhiteLevel) / 1000.0) * 80.0, 1)

        hz = (
            round(p.targetInfo.refreshRate.Numerator / p.targetInfo.refreshRate.Denominator, 2)
            if p.targetInfo.refreshRate.Denominator
            else 0.0
        )
        targets.append(
            {
                "monitor_name": mon_name,
                "target_id": tid,
                "adapter_luid": LUID(ad_luid.LowPart, ad_luid.HighPart),
                "is_virtual_bus": is_virtual_bus,
                "refresh_hz": hz,
                "bpc": bpc,
                "hdr_supported": hdr_supported,
                "hdr_enabled": hdr_enabled,
                "sdr_white_nits": sdr_white_nits,
            }
        )

    if include_vdisp_setupapi:
        enabled_virt_count, attached_virt_outputs = _get_cached_vdisp_counts(virt_ccd_outputs)
    else:
        with _VDISP_CACHE_LOCK:
            if _VDISP_CACHE_STATE["ts"] > 0.0:
                enabled_virt_count = max(virt_ccd_outputs, int(_VDISP_CACHE_STATE["enabled_count"]))
                attached_virt_outputs = max(
                    virt_ccd_outputs, int(_VDISP_CACHE_STATE["attached_desktop_outputs"])
                )
            else:
                enabled_virt_count = virt_ccd_outputs
                attached_virt_outputs = virt_ccd_outputs

    return targets, {
        "enabled_count": int(enabled_virt_count),
        "attached_desktop_outputs": int(attached_virt_outputs),
    }


def _select_primary_display_target(targets: list[dict]) -> dict | None:
    if not targets:
        return None
    hdr_phys = [t for t in targets if t["hdr_supported"] and not t["is_virtual_bus"]]
    if hdr_phys:
        return hdr_phys[0]
    hdr_any = [t for t in targets if t["hdr_supported"]]
    if hdr_any:
        return hdr_any[0]
    phys_any = [t for t in targets if not t["is_virtual_bus"]]
    return phys_any[0] if phys_any else targets[0]


def _is_mf_cdm_process_present() -> bool:
    """Checks via Toolhelp32 process names ONLY (`0` handles opened to MF_CDM!) whether MF_CDM is active."""
    h_snap = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if not h_snap or h_snap == INVALID_HANDLE_VALUE:
        return False
    try:
        pe32 = PROCESSENTRY32W()
        pe32.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        if kernel32.Process32FirstW(h_snap, ctypes.byref(pe32)):
            while True:
                nm = pe32.szExeFile.lower()
                if nm in ("mediafoundationservice.exe", "mfpmp.exe"):
                    return True
                if not kernel32.Process32NextW(h_snap, ctypes.byref(pe32)):
                    break
    finally:
        kernel32.CloseHandle(h_snap)
    return False


def probe_playready_hdcp22_ready(require_hdr10: bool = False) -> dict:
    """
    Pure-WinRT (`combase.dll`) hardware DRM & DisplayPort/HDMI HDCP 2.2 Type 1 readiness probe via
    `Windows.Media.Protection.ProtectionCapabilities.IsTypeSupported` on
    `com.microsoft.playready.recommendation.3000` (`0` subprocesses, paired `RoInitialize`/`RoUninitialize`).
    """
    t0 = time.perf_counter()
    out = {
        "ok": False,
        "hdcp22": "Error",
        "hdr10": "Error" if require_hdr10 else "Skipped",
        "require_hdr10": bool(require_hdr10),
        "elapsed_ms": 0.0,
    }
    try:
        combase = ctypes.WinDLL("combase")
        combase.RoInitialize.argtypes = [ctypes.c_int]
        combase.RoInitialize.restype = ctypes.c_int32
        combase.RoUninitialize.argtypes = []
        combase.RoUninitialize.restype = None
        combase.WindowsCreateString.argtypes = [
            wintypes.LPCWSTR,
            ctypes.c_uint32,
            ctypes.POINTER(ctypes.c_void_p),
        ]
        combase.WindowsCreateString.restype = ctypes.c_int32
        combase.WindowsDeleteString.argtypes = [ctypes.c_void_p]
        combase.WindowsDeleteString.restype = ctypes.c_int32
        combase.RoActivateInstance.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
        combase.RoActivateInstance.restype = ctypes.c_int32

        # S_OK=0, S_FALSE=1, RPC_E_CHANGED_MODE=-2147417850 (0x80010106: STA already initialized on thread)
        hr_ro = int(combase.RoInitialize(1))
        if hr_ro not in (0, 1, -2147417850):
            out["elapsed_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)
            return out

        try:
            def _mk_hstring(text: str) -> ctypes.c_void_p:
                hs = ctypes.c_void_p()
                combase.WindowsCreateString(text, len(text), ctypes.byref(hs))
                return hs

            cls_h = _mk_hstring("Windows.Media.Protection.ProtectionCapabilities")
            insp = ctypes.c_void_p()
            try:
                hr_act = int(combase.RoActivateInstance(cls_h, ctypes.byref(insp)))
            finally:
                if cls_h.value:
                    combase.WindowsDeleteString(cls_h)
            if hr_act != 0 or not insp.value:
                out["elapsed_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)
                return out

            vt_i = ctypes.cast(insp, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
            qi_fn = ctypes.WINFUNCTYPE(
                ctypes.c_int32, ctypes.c_void_p, ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p)
            )(vt_i[0])
            rel_i = ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p)(vt_i[2])
            iid_pc = _make_guid("c7ac5d7e-7480-4d29-a464-7bcd913dd8e4")
            pc = ctypes.c_void_p()
            try:
                if qi_fn(insp, ctypes.byref(iid_pc), ctypes.byref(pc)) != 0 or not pc.value:
                    out["elapsed_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)
                    return out

                vt_pc = ctypes.cast(pc, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
                is_supp = ctypes.WINFUNCTYPE(
                    ctypes.c_int32,
                    ctypes.c_void_p,
                    ctypes.c_void_p,
                    ctypes.c_void_p,
                    ctypes.POINTER(ctypes.c_int),
                )(vt_pc[6])
                rel_pc = ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p)(vt_pc[2])

                ks_h = _mk_hstring("com.microsoft.playready.recommendation.3000")
                try:
                    def _query_cap(type_str: str) -> str:
                        th = _mk_hstring(type_str)
                        rv = ctypes.c_int(-1)
                        try:
                            for _ in range(10):
                                hr_q = int(is_supp(pc, th, ks_h, ctypes.byref(rv)))
                                if hr_q != 0 or rv.value != 1:
                                    break
                                time.sleep(0.03)
                        finally:
                            if th.value:
                                combase.WindowsDeleteString(th)
                        return {0: "NotSupported", 1: "Maybe", 2: "Probably"}.get(
                            rv.value, f"Code({rv.value})"
                        )

                    out["hdcp22"] = _query_cap(
                        'video/mp4; codecs="hvc1,mp4a"; '
                        'features="decode-res-x=3840,decode-res-y=2160,decode-bpc=10,hdcp=2"'
                    )
                    if require_hdr10:
                        out["hdr10"] = _query_cap(
                            'video/mp4; codecs="hvc1,mp4a"; '
                            'features="decode-res-x=3840,decode-res-y=2160,decode-bitrate=20000000,decode-fps=60,decode-bpc=10,hdr=1"'
                        )
                finally:
                    if ks_h.value:
                        combase.WindowsDeleteString(ks_h)
                    rel_pc(pc)
            finally:
                rel_i(insp)
        finally:
            if hr_ro in (0, 1):
                combase.RoUninitialize()
    except Exception:
        pass

    out["ok"] = bool(
        out["hdcp22"] == "Probably" and (not require_hdr10 or out["hdr10"] == "Probably")
    )
    out["elapsed_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)
    return out


def set_windows_hdr_state(
    enable: bool | None = None,
    toggle: bool = False,
    hdcp_settle_max_sec: float = 5.5,
) -> dict:
    """
    User-mode (`Medium` integrity, ZERO UAC) Windows 10 HDR10 <-> SDR switcher via
    `user32!DisplayConfigSetDeviceInfo(DISPLAYCONFIG_SET_ADVANCED_COLOR_STATE, type=10, size=24)`.
    Includes pre-flip MF_CDM settle + post-flip DisplayPort/HDMI HDCP 2.2 Type 1 re-authentication
    settle barrier (`2` consecutive WinRT PlayReady SL3000 `hdcp=2` `Probably` probes, up to `5.5s`)
    so browser reloads never request `.3000` 4K manifests mid-DisplayPort-handshake (`D7111-1331` / `E100`).
    """
    global _LAST_HDR_TOGGLE_TS
    t0 = time.perf_counter()
    with _HDR_TOGGLE_LOCK:
        targets, _ = query_ccd_hdr_targets_and_virtual_outputs(include_vdisp_setupapi=False)
        hdr_targets = [t for t in targets if t["hdr_supported"] and not t["is_virtual_bus"]]
        if not hdr_targets:
            hdr_targets = [t for t in targets if t["hdr_supported"]]
        if not hdr_targets:
            return {
                "ok": False,
                "error": "hdr_not_supported",
                "hdr_enabled": False,
                "hdcp22_settled": False,
                "hdcp_settle_ms": 0.0,
                "edge_gpu": probe_edge_gpu_process(),
                "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2),
            }

        primary = hdr_targets[0]
        desired = (not primary["hdr_enabled"]) if (toggle or enable is None) else bool(enable)

        now_mono = time.monotonic()
        if all(t["hdr_enabled"] == desired for t in hdr_targets):
            return {
                "ok": True,
                "changed": False,
                "hdr_enabled": desired,
                "hdcp22_settled": True,
                "hdcp_settle_ms": 0.0,
                "monitor_name": primary["monitor_name"],
                "edge_gpu": probe_edge_gpu_process(),
                "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2),
            }

        if now_mono - _LAST_HDR_TOGGLE_TS < 0.45:
            time.sleep(max(0.0, 0.45 - (now_mono - _LAST_HDR_TOGGLE_TS)))

        # If MF_CDM (`MediaFoundationService.exe`) is active, allow 220ms settle for closing HW_PROTECTED swapchains
        if _is_mf_cdm_process_present():
            time.sleep(0.22)

        last_rc = 0
        for tgt in hdr_targets:
            if tgt["hdr_enabled"] == desired:
                continue
            req = DISPLAYCONFIG_SET_ADVANCED_COLOR_STATE()
            req.header.type = DISPLAYCONFIG_DEVICE_INFO_SET_ADVANCED_COLOR_STATE
            req.header.size = ctypes.sizeof(DISPLAYCONFIG_SET_ADVANCED_COLOR_STATE)
            req.header.adapterId = tgt["adapter_luid"]
            req.header.id = int(tgt["target_id"])
            req.value = 1 if desired else 0
            rc = int(user32.DisplayConfigSetDeviceInfo(ctypes.byref(req)))
            if rc != 0:
                last_rc = rc

        t_flip_done = time.perf_counter()
        _LAST_HDR_TOGGLE_TS = time.monotonic()
        invalidate_vdisp_status_cache()
        time.sleep(0.25)

        settle_ceiling = max(0.25, float(hdcp_settle_max_sec))
        settle_deadline = t_flip_done + settle_ceiling
        consec_ready = 0
        hdcp22_settled = False
        prim_after = primary
        actual_hdr = False
        last_hdcp_probe: dict = {"hdcp22": "Unknown", "hdr10": "Skipped"}

        while True:
            targets_after, _ = query_ccd_hdr_targets_and_virtual_outputs(
                include_vdisp_setupapi=False
            )
            prim_after = _select_primary_display_target(targets_after) or primary
            actual_hdr = bool(prim_after["hdr_enabled"])
            if actual_hdr == desired:
                last_hdcp_probe = probe_playready_hdcp22_ready(require_hdr10=desired)
                if last_hdcp_probe.get("ok"):
                    consec_ready += 1
                    if consec_ready >= 2:
                        hdcp22_settled = True
                        break
                else:
                    consec_ready = 0
            else:
                consec_ready = 0

            now_p = time.perf_counter()
            if now_p >= settle_deadline:
                break
            time.sleep(min(0.12, max(0.01, settle_deadline - now_p)))

        hdcp_settle_ms = round((time.perf_counter() - t_flip_done) * 1000.0, 2)
        gpu_after = probe_edge_gpu_process()
        _DAEMON_GPU_STATE_REF[0] = gpu_after
        return {
            "ok": last_rc == 0 and actual_hdr == desired,
            "rc": last_rc,
            "changed": True,
            "hdr_enabled": actual_hdr,
            "hdcp22_settled": hdcp22_settled,
            "hdcp_settle_ms": hdcp_settle_ms,
            "hdcp22": last_hdcp_probe.get("hdcp22", "Unknown"),
            "monitor_name": prim_after["monitor_name"],
            "edge_gpu": gpu_after,
            "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2),
        }


def sanitize_netflix_return_url(raw_url: str | None) -> str:
    cand = (raw_url or "").strip() if isinstance(raw_url, str) else ""
    if cand and len(cand) <= 512 and _NETFLIX_RETURN_URL_RE.match(cand):
        return cand
    return "https://www.netflix.com/browse"


def discover_msedge_exe_path() -> str | None:
    for dll_p in discover_installed_msedge_dlls():
        ver_dir = os.path.dirname(dll_p)
        for cand in (
            os.path.join(os.path.dirname(ver_dir), "msedge.exe"),
            os.path.join(ver_dir, "msedge.exe"),
        ):
            if os.path.isfile(cand):
                return os.path.abspath(cand)
    for fallback in (
        os.path.expandvars(r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"),
        os.path.expandvars(r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"),
        os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\Edge\Application\msedge.exe"),
    ):
        if os.path.isfile(fallback):
            return os.path.abspath(fallback)
    return None


def inspect_edge_top_windows(edge_pids: set[int]) -> dict:
    hwnds: list[int] = []
    netflix_windows = 0
    other_windows = 0
    if not edge_pids:
        return {"hwnds": hwnds, "netflix_windows": 0, "other_windows": 0}

    cls_buf = ctypes.create_unicode_buffer(64)
    title_buf = ctypes.create_unicode_buffer(256)

    def _enum_cb(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        pid_dw = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid_dw))
        if int(pid_dw.value) not in edge_pids:
            return True
        n_cls = user32.GetClassNameW(hwnd, cls_buf, 63)
        if n_cls <= 0 or cls_buf.value != "Chrome_WidgetWin_1":
            return True
        n_txt = user32.GetWindowTextW(hwnd, title_buf, 255)
        title = title_buf.value if n_txt > 0 else ""
        if not title.strip():
            return True
        hwnds.append(int(hwnd))
        if "netflix" in title.lower():
            nonlocal netflix_windows
            netflix_windows += 1
        else:
            nonlocal other_windows
            other_windows += 1
        return True

    cb_ref = WNDENUMPROC(_enum_cb)
    user32.EnumWindows(cb_ref, 0)
    return {"hwnds": hwnds, "netflix_windows": netflix_windows, "other_windows": other_windows}


def restart_edge_with_gpu_recovery(
    return_url: str | None = None,
    prefer_pwa: bool = True,
    dry_run: bool = False,
) -> dict:
    """
    Zero-Address-Bar 1-Click Edge / Netflix PWA Hardware-Acceleration Recovery (#177 §3.1, #178 §1.3, #179 §2.2):
      1) Validates `return_url` strictly against `^https://www\\.netflix\\.com(?:/...)?$`.
      2) Sends graceful `WM_CLOSE` (`0x0010`) to visible `Chrome_WidgetWin_1` windows so Edge flushes profile state.
      3) Terminates any lingering `--no-startup-window` Startup Boost `msedge.exe` root PID (`PROCESS_TERMINATE` ONLY,
         `0` VM handles opened!) so `GpuDataManager` `crash_count=3` (`--use-gl=disabled`) resets to `0`.
      4) Relaunches fresh `msedge.exe` outside any Job Object WITH `--disable-gpu-process-crash-limit`
         (`msedge.dll` `GpuProcessHost::RecordProcessCrash` `RVA 0x05786D19` verified bypass) directly back onto
         `--app=<return_url>` (plus `--restore-last-session` if regular browser windows were also open).
    """
    global _LAST_RESTART_EDGE_TS
    t0 = time.perf_counter()
    clean_url = sanitize_netflix_return_url(return_url)
    msedge_exe = discover_msedge_exe_path()
    if not msedge_exe:
        return {"ok": False, "error": "msedge_not_found", "return_url": clean_url}

    with _RESTART_EDGE_LOCK:
        procs_before = enumerate_edge_processes()
        edge_pids_before = {int(p["pid"]) for p in procs_before}
        win_info = inspect_edge_top_windows(edge_pids_before)

        profile_dir = "Default"
        for p in procs_before:
            cmd = p.get("cmdline") or ""
            if "--profile-directory=" in cmd:
                m_prof = _EDGE_PROFILE_DIR_RE.search(cmd)
                if m_prof:
                    cand_prof = (m_prof.group(1) or m_prof.group(2) or "").strip()
                    if cand_prof and re.match(r"^[A-Za-z0-9 _.\-]+$", cand_prof):
                        profile_dir = cand_prof
                        break

        if dry_run:
            return {
                "ok": True,
                "dry_run": True,
                "msedge_exe": msedge_exe,
                "return_url": clean_url,
                "profile_dir": profile_dir,
                "old_edge_count": len(edge_pids_before),
                "windows": {
                    "netflix_windows": win_info["netflix_windows"],
                    "other_windows": win_info["other_windows"],
                },
                "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2),
            }

        now_m = time.monotonic()
        if _LAST_RESTART_EDGE_TS > 0.0 and (now_m - _LAST_RESTART_EDGE_TS) < 4.0:
            return {
                "ok": True,
                "restarted": False,
                "cooldown": True,
                "return_url": clean_url,
                "edge_gpu": probe_edge_gpu_process(),
                "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2),
            }
        _LAST_RESTART_EDGE_TS = now_m

        # Step 1: Graceful WM_CLOSE to all visible Edge top-level windows for clean session/cookie flush
        for hwnd in win_info["hwnds"]:
            try:
                user32.PostMessageW(wintypes.HWND(hwnd), WM_CLOSE, 0, 0)
            except Exception:
                pass

        deadline_grace = time.monotonic() + 2.2
        remaining = enumerate_edge_processes()
        while remaining and time.monotonic() < deadline_grace:
            time.sleep(0.08)
            remaining = enumerate_edge_processes()

        # Step 2: Ensure lingering `--no-startup-window` Startup Boost root Browser PID exits completely
        # (Uses PROCESS_TERMINATE | SYNCHRONIZE ONLY — zero VM handles opened!)
        if remaining:
            for p in remaining:
                pid = int(p["pid"])
                h_term = kernel32.OpenProcess(PROCESS_TERMINATE_ONLY | SYNCHRONIZE_ACCESS, False, pid)
                if h_term:
                    try:
                        kernel32.TerminateProcess(h_term, 0)
                    finally:
                        kernel32.CloseHandle(h_term)
            deadline_term = time.monotonic() + 1.5
            while enumerate_edge_processes() and time.monotonic() < deadline_term:
                time.sleep(0.06)

        # Step 3: Relaunch fresh hardware-accelerated Edge with `--disable-gpu-process-crash-limit`
        def _spawn_detached_edge(argv: list[str]) -> bool:
            si = subprocess.STARTUPINFO()
            si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            si.wShowWindow = 4  # SW_SHOWNOACTIVATE (avoids stealing foreground keyboard focus)
            edge_cwd = os.path.dirname(msedge_exe)
            for cflags in (
                CREATE_BREAKAWAY_FROM_JOB_FLAG | DETACHED_PROCESS_FLAG | CREATE_NEW_PROCESS_GROUP_FLAG,
                DETACHED_PROCESS_FLAG | CREATE_NEW_PROCESS_GROUP_FLAG,
            ):
                try:
                    subprocess.Popen(
                        argv,
                        cwd=edge_cwd,
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        close_fds=True,
                        creationflags=cflags,
                        startupinfo=si,
                    )
                    return True
                except OSError:
                    continue
            return False

        had_other_windows = win_info["other_windows"] > 0
        launched_ok = False
        if had_other_windows:
            launched_ok = _spawn_detached_edge(
                [
                    msedge_exe,
                    "--disable-gpu-process-crash-limit",
                    f"--profile-directory={profile_dir}",
                    "--restore-last-session",
                ]
            )
            time.sleep(0.35)
            if prefer_pwa:
                _spawn_detached_edge(
                    [
                        msedge_exe,
                        "--disable-gpu-process-crash-limit",
                        f"--profile-directory={profile_dir}",
                        f"--app={clean_url}",
                    ]
                )
        else:
            launch_args = [
                msedge_exe,
                "--disable-gpu-process-crash-limit",
                f"--profile-directory={profile_dir}",
            ]
            if prefer_pwa:
                launch_args.append(f"--app={clean_url}")
            else:
                launch_args.append(clean_url)
            launched_ok = _spawn_detached_edge(launch_args)

        # Wait up to 3.0s for new Browser + hardware-accelerated gpu-process + RENDERER_WEB to come online
        gpu_after = probe_edge_gpu_process()
        deadline_boot = time.monotonic() + 3.0
        while time.monotonic() < deadline_boot:
            procs_now = enumerate_edge_processes()
            gpu_after = probe_edge_gpu_process(procs_now)
            has_web_renderer = any(p.get("role") == "RENDERER_WEB" for p in procs_now)
            if gpu_after.get("running") and gpu_after.get("browser_pid") and has_web_renderer:
                break
            time.sleep(0.08)

        # Give the 25ms daemon poll loop 2 ticks to patch newly spawned RENDERER_WEB PIDs
        time.sleep(0.08)
        gpu_after = probe_edge_gpu_process()
        _DAEMON_GPU_STATE_REF[0] = gpu_after
        return {
            "ok": bool(launched_ok and gpu_after.get("browser_pid")),
            "restarted": True,
            "return_url": clean_url,
            "profile_dir": profile_dir,
            "old_edge_count": len(edge_pids_before),
            "had_other_windows": had_other_windows,
            "edge_gpu": gpu_after,
            "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2),
        }


def build_companion_http_status_payload(patched_renderers: int = 0) -> dict:
    targets, vdisp_info = query_ccd_hdr_targets_and_virtual_outputs()
    prim = _select_primary_display_target(targets)
    disp_obj = (
        {
            "monitor_name": prim["monitor_name"],
            "target_id": prim["target_id"],
            "refresh_hz": prim["refresh_hz"],
            "bpc": prim["bpc"],
            "hdr_supported": prim["hdr_supported"],
            "hdr_enabled": prim["hdr_enabled"],
            "sdr_white_nits": prim["sdr_white_nits"],
        }
        if prim
        else {
            "monitor_name": "None",
            "target_id": 0,
            "refresh_hz": 0.0,
            "bpc": 8,
            "hdr_supported": False,
            "hdr_enabled": False,
            "sdr_white_nits": 80.0,
        }
    )
    cached_gpu = _DAEMON_GPU_STATE_REF[0]
    gpu_obj = cached_gpu if cached_gpu is not None else probe_edge_gpu_process()
    return {
        "ok": True,
        "version": COMPANION_VERSION,
        "patched_renderers": int(patched_renderers),
        "display": disp_obj,
        "virtual_displays": vdisp_info,
        "edge_gpu": gpu_obj,
        "hdr_lease": _GLOBAL_HDR_LEASE_MGR.snapshot(),
        "desktop_media": _GLOBAL_DESKTOP_WATCHER.snapshot(),
    }


# ---------------------------------------------------------------------------
# Companion Preferences, HDR Session Lease Auto-Restore, Media Container HDR Sniffer & Win32 System Tray
# ---------------------------------------------------------------------------
def _prefs_file_path() -> str:
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "companion_prefs.json")


_COMPANION_PREF_KEYS = (
    "auto_enable_hdr",
    "auto_restore_sdr",
    "hotkey_enabled",
    "desktop_notify_hdr",
)


def load_companion_prefs() -> dict:
    defaults = {
        "auto_enable_hdr": False,
        "auto_restore_sdr": True,
        "hotkey_enabled": True,
        "desktop_notify_hdr": True,
    }
    p = _prefs_file_path()
    try:
        if os.path.isfile(p):
            with open(p, "r", encoding="utf-8") as fh:
                raw = json.load(fh)
            if isinstance(raw, dict):
                for k in defaults:
                    if k in raw and isinstance(raw[k], bool):
                        defaults[k] = raw[k]
    except Exception:
        pass
    return defaults


def save_companion_prefs(prefs: dict) -> bool:
    clean = {
        "auto_enable_hdr": bool(prefs.get("auto_enable_hdr", False)),
        "auto_restore_sdr": bool(prefs.get("auto_restore_sdr", True)),
        "hotkey_enabled": bool(prefs.get("hotkey_enabled", True)),
        "desktop_notify_hdr": bool(prefs.get("desktop_notify_hdr", True)),
    }
    p = _prefs_file_path()
    tmp = p + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(clean, fh, indent=2, ensure_ascii=False)
        os.replace(tmp, p)
        return True
    except Exception:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass
        return False


ALLOWED_EXTENSION_ORIGIN_PREFIXES = ("chrome-extension://", "extension://", "moz-extension://")


def is_allowed_streaming_origin(origin: str) -> bool:
    return bool(origin and origin in ALLOWED_STREAMING_ORIGINS)


def is_allowed_extension_origin(origin: str) -> bool:
    if not origin:
        return False
    return origin.strip().lower().startswith(ALLOWED_EXTENSION_ORIGIN_PREFIXES)


class HdrLeaseManager:
    """
    Thread-safe Conservative Semi-Automatic HDR Lease & Auto-Restore Engine (`v4.0`):
      - Never automatically turns ON physical HDR without user initiation (zero unexpected monitor blackouts).
      - Tracks viewing-initiated HDR leases across web streaming tabs (Netflix, YouTube, Bilibili, Tencent, Quark)
        and local desktop media players (Media Player, PotPlayer, MPV, VLC, MPC).
      - Maintains an episode-transition & page-reload grace window (`18s` post-watch, `90s` pre-watch warmup)
        so binge-watching next episodes or `F5` reloads never flicker back to SDR.
      - Automatically restores pure native SDR desktop when playback ends or when foreground switches to an
        SDR-only stream (`sdr_override`) while no HDR session remains active.
      - Respects manual OS `Win+Alt+B` HDR when `active == False`.
    """

    def __init__(
        self,
        hdr_setter=None,
        grace_sec: float = DEFAULT_LEASE_GRACE_SEC,
        prewatch_ttl_sec: float = DEFAULT_PREWATCH_TTL_SEC,
        heartbeat_ttl_sec: float = DEFAULT_ACTIVE_HEARTBEAT_TTL_SEC,
        sdr_override_grace_sec: float = DEFAULT_SDR_OVERRIDE_GRACE_SEC,
        persist_prefs: bool | None = None,
    ):
        self._lock = threading.RLock()
        self._hdr_setter = hdr_setter
        self.grace_sec = float(grace_sec)
        self.prewatch_ttl_sec = float(prewatch_ttl_sec)
        self.heartbeat_ttl_sec = float(heartbeat_ttl_sec)
        self.sdr_override_grace_sec = float(sdr_override_grace_sec)
        self._active = False
        self._sessions: dict[str, dict] = {}
        self._grace_deadline: float | None = None
        self._grace_reason: str = ""
        self._persist_prefs = (hdr_setter is None) if persist_prefs is None else bool(persist_prefs)
        if self._persist_prefs:
            self._prefs = load_companion_prefs()
        else:
            self._prefs = {
                "auto_enable_hdr": False,
                "auto_restore_sdr": True,
                "hotkey_enabled": True,
                "desktop_notify_hdr": True,
            }

    def _evict_manual_tray_placeholders(self) -> None:
        for k in list(self._sessions.keys()):
            s = self._sessions[k]
            if k == "manual_tray" or s.get("platform") == "manual_tray":
                self._sessions.pop(k, None)

    def set_hdr_callback(self, fn) -> None:
        with self._lock:
            self._hdr_setter = fn

    def get_prefs(self) -> dict:
        with self._lock:
            return dict(self._prefs)

    def update_pref(self, key: str, val: bool) -> dict:
        with self._lock:
            if key in _COMPANION_PREF_KEYS:
                self._prefs[key] = bool(val)
                if self._persist_prefs:
                    save_companion_prefs(self._prefs)
                if key == "auto_restore_sdr" and not val:
                    self._grace_deadline = None
            return dict(self._prefs)

    def acquire(
        self,
        session_id: str,
        platform: str = "manual",
        pre_watch: bool = False,
        pid: int | None = None,
        now_mono: float | None = None,
    ) -> dict:
        now = time.monotonic() if now_mono is None else float(now_mono)
        sid = (session_id or "default").strip()[:128] or "default"
        plat = (platform or "manual").strip()[:32] or "manual"
        with self._lock:
            self._active = True
            if sid != "manual_tray" and plat != "manual_tray":
                self._evict_manual_tray_placeholders()
            self._sessions[sid] = {
                "session_id": sid,
                "platform": plat,
                "pre_watch": bool(pre_watch),
                "pid": int(pid) if isinstance(pid, int) and pid > 0 else None,
                "acquired_at": now,
                "last_seen": now,
                "content_range": "hdr",
            }
            self._grace_deadline = None
            self._grace_reason = ""
            return self.snapshot(now_mono=now)

    def heartbeat(
        self,
        session_id: str,
        platform: str = "web",
        content_range: str = "hdr",
        active: bool = True,
        pid: int | None = None,
        now_mono: float | None = None,
    ) -> dict:
        now = time.monotonic() if now_mono is None else float(now_mono)
        sid = (session_id or "default").strip()[:128] or "default"
        plat = (platform or "web").strip()[:32] or "web"
        cr = "sdr" if str(content_range or "").lower() == "sdr" else "hdr"
        with self._lock:
            if not active or cr == "sdr":
                if sid in self._sessions:
                    self._sessions.pop(sid, None)
                if self._active and not self._sessions:
                    target_dl = now + (self.sdr_override_grace_sec if cr == "sdr" else self.grace_sec)
                    if self._grace_deadline is None or target_dl < self._grace_deadline:
                        self._grace_deadline = target_dl
                        self._grace_reason = "sdr_content" if cr == "sdr" else "inactive_heartbeat"
                return self.snapshot(now_mono=now)

            if self._active:
                if sid != "manual_tray" and plat != "manual_tray":
                    self._evict_manual_tray_placeholders()
                prev = self._sessions.get(sid)
                self._sessions[sid] = {
                    "session_id": sid,
                    "platform": plat,
                    "pre_watch": False,
                    "pid": int(pid) if isinstance(pid, int) and pid > 0 else (prev.get("pid") if prev else None),
                    "acquired_at": prev["acquired_at"] if prev else now,
                    "last_seen": now,
                    "content_range": "hdr",
                }
                self._grace_deadline = None
                self._grace_reason = ""
            return self.snapshot(now_mono=now)

    def release(
        self,
        session_id: str,
        reason: str = "exit",
        now_mono: float | None = None,
        grace_override_sec: float | None = None,
    ) -> dict:
        now = time.monotonic() if now_mono is None else float(now_mono)
        sid = (session_id or "").strip()[:128]
        wait_sec = self.grace_sec if grace_override_sec is None else max(0.0, float(grace_override_sec))
        with self._lock:
            if sid:
                self._sessions.pop(sid, None)
            if self._active and not self._sessions:
                dl = now + wait_sec
                if self._grace_deadline is None or dl < self._grace_deadline:
                    self._grace_deadline = dl
                    self._grace_reason = (reason or "exit")[:48]
            return self.snapshot(now_mono=now)

    def get_bound_app_sessions(self) -> list[dict]:
        with self._lock:
            return [
                dict(s)
                for s in self._sessions.values()
                if s.get("pid") is not None or str(s.get("session_id", "")).startswith("app:pid:")
            ]

    def sdr_override(self, session_id: str = "", platform: str = "sdr_app", now_mono: float | None = None) -> dict:
        now = time.monotonic() if now_mono is None else float(now_mono)
        sid = (session_id or "").strip()[:128]
        with self._lock:
            if sid:
                self._sessions.pop(sid, None)
            # Also drop stale pre-watch / manual idle placeholders that have no live PID or recent watch heartbeat
            for k in list(self._sessions.keys()):
                s = self._sessions[k]
                if s.get("pre_watch") or s.get("platform") == "manual_tray":
                    if (now - float(s.get("last_seen", 0.0))) > 5.0 and not s.get("pid"):
                        self._sessions.pop(k, None)
            if self._active and not self._sessions:
                dl = now + self.sdr_override_grace_sec
                if self._grace_deadline is None or dl < self._grace_deadline:
                    self._grace_deadline = dl
                    self._grace_reason = f"sdr_override:{platform}"[:48]
            return self.snapshot(now_mono=now)

    def clear_all(self) -> dict:
        with self._lock:
            self._active = False
            self._sessions.clear()
            self._grace_deadline = None
            self._grace_reason = ""
            return self.snapshot()

    def snapshot(self, now_mono: float | None = None) -> dict:
        now = time.monotonic() if now_mono is None else float(now_mono)
        with self._lock:
            rem = None
            if self._active and self._grace_deadline is not None:
                rem = round(max(0.0, self._grace_deadline - now), 2)
            plats = sorted({s["platform"] for s in self._sessions.values()})
            return {
                "active": bool(self._active),
                "auto_enable_hdr": bool(self._prefs.get("auto_enable_hdr", False)),
                "auto_restore_sdr": bool(self._prefs.get("auto_restore_sdr", True)),
                "hotkey_enabled": bool(self._prefs.get("hotkey_enabled", True)),
                "desktop_notify_hdr": bool(self._prefs.get("desktop_notify_hdr", True)),
                "session_count": len(self._sessions),
                "platforms": plats,
                "grace_remaining_sec": rem,
                "grace_reason": self._grace_reason,
            }

    def tick(
        self,
        current_hdr_enabled: bool,
        live_pids: set[int] | None = None,
        now_mono: float | None = None,
    ) -> dict | None:
        now = time.monotonic() if now_mono is None else float(now_mono)
        do_restore = False
        restore_reason = ""
        setter = None

        with self._lock:
            if not self._active:
                return None

            if not current_hdr_enabled:
                self.clear_all()
                return None

            expired_app = False
            for sid in list(self._sessions.keys()):
                s = self._sessions[sid]
                spid = s.get("pid")
                if spid is not None and live_pids is not None:
                    if spid not in live_pids:
                        self._sessions.pop(sid, None)
                        expired_app = True
                        continue
                    # Process-bound desktop player session remains alive as long as PID lives
                    s["last_seen"] = now
                    continue

                if s.get("platform") == "manual_tray" and spid is None:
                    # Manual tray lease without web/app takeover expires only if a web/app session takes over and exits;
                    # keep manual_tray placeholder alive up to 4 hours unless a web/app session joins
                    if len(self._sessions) > 1 or (now - float(s["last_seen"])) > 14400.0:
                        self._sessions.pop(sid, None)
                    continue

                ttl = self.prewatch_ttl_sec if s.get("pre_watch") else self.heartbeat_ttl_sec
                if (now - float(s["last_seen"])) > ttl:
                    self._sessions.pop(sid, None)

            if not self._sessions:
                if self._grace_deadline is None:
                    wait_s = 2.5 if expired_app else self.grace_sec
                    self._grace_deadline = now + wait_s
                    self._grace_reason = "player_closed" if expired_app else "lease_expired"

                if not self._prefs.get("auto_restore_sdr", True):
                    return None

                if now >= self._grace_deadline:
                    restore_reason = self._grace_reason or "lease_completed"
                    self.clear_all()
                    setter = self._hdr_setter or set_windows_hdr_state
                    do_restore = True

        if do_restore and setter is not None:
            res = setter(enable=False)
            ts = time.strftime("%H:%M:%S")
            print(
                f"[{ts}] [HDR-Lease] Auto-restored native SDR desktop "
                f"(reason={restore_reason}, ok={res.get('ok')}, hdr_enabled={res.get('hdr_enabled')})"
            )
            return res
        return None


_EBML_MASTER_IDS = frozenset(
    {
        0x18538067,  # Segment
        0x1654AE6B,  # Tracks
        0xAE,        # TrackEntry
        0xE0,        # Video
        0x55B0,      # Colour
        0x55D0,      # MasteringMetadata
    }
)

_HDR_FILENAME_TOKEN_RE = re.compile(
    r"(?:(?:^|[\s._\-\[\]()])(HDR10\+|HDR10|HDR|DoVi|DV|Dolby[\s._\-]?Vision|HLG|SMPTE2084|BT\.?2020)(?:$|[\s._\-\[\]()]))"
    r"|(杜比视界|杜比視界|真彩\s*HDR|臻彩\s*HDR)",
    re.IGNORECASE,
)


def _read_ebml_vint(data: bytes, pos: int, keep_marker: bool) -> tuple[int, int] | None:
    if pos >= len(data):
        return None
    b0 = data[pos]
    if b0 == 0:
        return None
    width = 1
    mask = 0x80
    while width <= 8 and not (b0 & mask):
        width += 1
        mask >>= 1
    if width > 8 or pos + width > len(data):
        return None
    val = b0 if keep_marker else (b0 & (mask - 1))
    for i in range(1, width):
        val = (val << 8) | data[pos + i]
    if not keep_marker and val == ((1 << (7 * width)) - 1):
        return -1, pos + width  # Unknown / streaming size
    return val, pos + width


def _sniff_ebml_mkv_hdr(head: bytes) -> dict | None:
    transfer = None
    primaries = None
    has_mastering = False
    has_dovi = b"dvcC" in head or b"dvvC" in head

    def _walk(start: int, end: int, depth: int) -> None:
        nonlocal transfer, primaries, has_mastering
        if depth > 7:
            return
        pos = start
        limit = min(end, len(head))
        while pos + 2 <= limit:
            id_res = _read_ebml_vint(head, pos, keep_marker=True)
            if id_res is None:
                break
            eid, pos_sz = id_res
            sz_res = _read_ebml_vint(head, pos_sz, keep_marker=False)
            if sz_res is None:
                break
            esz, payload_pos = sz_res
            if eid == 0x1F43B675:  # Cluster -> media packets start, stop header walk
                return
            child_end = limit if esz < 0 else min(limit, payload_pos + esz)
            if eid in _EBML_MASTER_IDS:
                if eid == 0x55D0:
                    has_mastering = True
                _walk(payload_pos, child_end, depth + 1)
            elif eid == 0x55BA and esz > 0 and payload_pos + esz <= limit:  # TransferCharacteristics
                v = 0
                for b in head[payload_pos : payload_pos + min(esz, 4)]:
                    v = (v << 8) | b
                transfer = v
            elif eid == 0x55BB and esz > 0 and payload_pos + esz <= limit:  # Primaries
                v = 0
                for b in head[payload_pos : payload_pos + min(esz, 4)]:
                    v = (v << 8) | b
                primaries = v
            if esz < 0:
                break
            pos = payload_pos + esz

    _walk(0, len(head), 0)
    if has_dovi:
        return {"is_hdr": True, "format": "Dolby Vision", "source": "mkv_ebml"}
    if transfer == 16 or (has_mastering and primaries == 9):
        return {"is_hdr": True, "format": "HDR10", "source": "mkv_ebml"}
    if transfer == 18:
        return {"is_hdr": True, "format": "HLG", "source": "mkv_ebml"}
    if transfer in (1, 6, 7) or primaries == 1:
        return {"is_hdr": False, "format": "SDR", "source": "mkv_ebml"}
    return None


def _sniff_mp4_moov_bytes(moov_buf: bytes) -> dict | None:
    transfer = None
    primaries = None
    has_dovi = False
    has_hdr10_static = False

    container_boxes = frozenset({b"moov", b"trak", b"mdia", b"minf", b"stbl", b"edts", b"mvex"})
    visual_entries = frozenset({b"hev1", b"hvc1", b"dvhe", b"dvh1", b"av01", b"vp09", b"avc1"})

    def _walk_boxes(buf: bytes, start: int, end: int, depth: int) -> None:
        nonlocal transfer, primaries, has_dovi, has_hdr10_static
        if depth > 9:
            return
        pos = start
        limit = min(end, len(buf))
        while pos + 8 <= limit:
            sz32, btype = struct.unpack_from(">I4s", buf, pos)
            hdr_len = 8
            if sz32 == 1:
                if pos + 16 > limit:
                    break
                box_sz = struct.unpack_from(">Q", buf, pos + 8)[0]
                hdr_len = 16
            elif sz32 == 0:
                box_sz = limit - pos
            else:
                box_sz = sz32
            if box_sz < hdr_len:
                break
            box_end = min(limit, pos + box_sz)
            body_pos = pos + hdr_len

            if btype in container_boxes:
                _walk_boxes(buf, body_pos, box_end, depth + 1)
            elif btype == b"stsd":
                if body_pos + 8 <= box_end:
                    _walk_boxes(buf, body_pos + 8, box_end, depth + 1)
            elif btype in visual_entries:
                if btype in (b"dvhe", b"dvh1"):
                    has_dovi = True
                if body_pos + 78 <= box_end:
                    _walk_boxes(buf, body_pos + 78, box_end, depth + 1)
            elif btype in (b"dvcC", b"dvvC"):
                has_dovi = True
            elif btype in (b"mdcv", b"clli"):
                has_hdr10_static = True
            elif btype == b"colr" and body_pos + 10 <= box_end:
                ctype = buf[body_pos : body_pos + 4]
                if ctype in (b"nclx", b"nclc"):
                    primaries, transfer, _ = struct.unpack_from(">HHH", buf, body_pos + 4)
            elif btype == b"vpcC" and body_pos + 8 <= box_end:
                # VP9 CodecConfigurationBox fullbox (version+flags = 4B, profile=1B, level=1B, bitDepth/chroma=1B, colourPrimaries=1B, transfer=1B)
                if body_pos + 10 <= box_end:
                    primaries = buf[body_pos + 7]
                    transfer = buf[body_pos + 8]
            pos += box_sz

    _walk_boxes(moov_buf, 0, len(moov_buf), 0)
    if has_dovi:
        return {"is_hdr": True, "format": "Dolby Vision", "source": "mp4_box"}
    if transfer == 16 or has_hdr10_static:
        return {"is_hdr": True, "format": "HDR10", "source": "mp4_box"}
    if transfer == 18:
        return {"is_hdr": True, "format": "HLG", "source": "mp4_box"}
    if transfer in (1, 6, 7) or primaries == 1:
        return {"is_hdr": False, "format": "SDR", "source": "mp4_box"}
    return None


def sniff_media_hdr_bytes(head: bytes, filename_hint: str = "") -> dict:
    if len(head) >= 4 and head[:4] == b"\x1A\x45\xDF\xA3":
        res = _sniff_ebml_mkv_hdr(head)
        if res is not None:
            return res
    elif len(head) >= 8 and head[4:8] in (b"ftyp", b"moov", b"styp"):
        res = _sniff_mp4_moov_bytes(head)
        if res is not None:
            return res

    if filename_hint:
        m = _HDR_FILENAME_TOKEN_RE.search(filename_hint)
        if m:
            tok = (m.group(1) or m.group(2) or "").upper()
            if "DOVI" in tok or "VISION" in tok or tok == "DV" or "杜比" in tok:
                fmt = "Dolby Vision"
            elif "HLG" in tok:
                fmt = "HLG"
            else:
                fmt = "HDR10"
            return {"is_hdr": True, "format": fmt, "source": "title_token"}
    return {"is_hdr": False, "format": "SDR", "source": "default_sdr"}


def sniff_media_file_hdr_info(filepath: str | None = None, title_hint: str = "") -> dict:
    if filepath and os.path.isfile(filepath):
        try:
            fsize = os.path.getsize(filepath)
            with open(filepath, "rb") as fh:
                head = fh.read(min(262144, fsize))
                if len(head) >= 8 and head[4:8] == b"ftyp":
                    res_head = _sniff_mp4_moov_bytes(head)
                    if res_head is not None:
                        return res_head
                    # O(1) top-level MP4 atom jump in case `moov` is stored after `mdat` at end of file
                    pos = 0
                    hops = 0
                    while pos + 8 <= fsize and hops < 32:
                        hops += 1
                        fh.seek(pos)
                        hdr8 = fh.read(16)
                        if len(hdr8) < 8:
                            break
                        sz32, btype = struct.unpack_from(">I4s", hdr8, 0)
                        if sz32 == 1 and len(hdr8) >= 16:
                            bsz = struct.unpack_from(">Q", hdr8, 8)[0]
                        elif sz32 == 0:
                            bsz = fsize - pos
                        else:
                            bsz = sz32
                        if bsz < 8:
                            break
                        if btype == b"moov":
                            fh.seek(pos)
                            moov_chunk = fh.read(min(int(bsz), 4 * 1024 * 1024))
                            res_moov = _sniff_mp4_moov_bytes(moov_chunk)
                            if res_moov is not None:
                                return res_moov
                            break
                        pos += int(bsz)
            return sniff_media_hdr_bytes(head, filename_hint=os.path.basename(filepath) + " " + title_hint)
        except OSError:
            pass
    return sniff_media_hdr_bytes(b"", filename_hint=(filepath or "") + " " + title_hint)


_LOCAL_PLAYER_EXES = frozenset(
    {
        "microsoft.media.player.exe",
        "video.ui.exe",
        "potplayermini64.exe",
        "potplayermini.exe",
        "potplayer64.exe",
        "potplayer.exe",
        "mpv.exe",
        "mpvnet.exe",
        "vlc.exe",
        "mpc-hc64.exe",
        "mpc-hc.exe",
        "mpc-be64.exe",
        "mpc-be.exe",
    }
)
_DESKTOP_STREAMING_CLIENT_EXES = frozenset(
    {
        "bilibili.exe",
        "哔哩哔哩.exe",
        "qqlive.exe",
        "qqlivex.exe",
        "quark.exe",
        "quarkclouddrive.exe",
    }
)
_SDR_CLIENT_EXES = _DESKTOP_STREAMING_CLIENT_EXES
_DESKTOP_CLIENT_LABELS = {
    "bilibili.exe": "B站桌面端",
    "哔哩哔哩.exe": "B站桌面端",
    "qqlive.exe": "腾讯视频桌面端",
    "qqlivex.exe": "腾讯视频桌面端",
    "quark.exe": "夸克网盘桌面端",
    "quarkclouddrive.exe": "夸克网盘桌面端",
}
_MEDIA_PATH_ARG_RE = re.compile(
    r'(?:"([A-Za-z]:\\[^"]+\.(?:mkv|mp4|m2ts|ts|mov|webm|avi))"|([A-Za-z]:\\[^\s"]+\.(?:mkv|mp4|m2ts|ts|mov|webm|avi)))',
    re.IGNORECASE,
)

user32.GetForegroundWindow.argtypes = []
user32.GetForegroundWindow.restype = wintypes.HWND


class DesktopMediaWatcher:
    """
    Non-intrusive desktop media player & Bilibili/Tencent/Quark PC client observer (`0` VM handles, `< 1 ms` per tick).
      - Detects HDR10 / Dolby Vision MKV & MP4 containers in local media players and HDR title badges in desktop clients.
      - Supports PID + visible-window-bound Viewing HDR leases for Bilibili (`bilibili.exe`/`哔哩哔哩.exe`),
        Tencent Video (`QQLive.exe`), and Quark Cloud Drive (`quark.exe`) desktop clients — automatically restoring
        native SDR desktop in `2.5s` even when the client minimizes/hides to System Tray (`SW_HIDE`) on `×` close,
        while preserving HDR across normal Taskbar minimize (`SW_MINIMIZE`, `WS_VISIBLE` retained).
      - Protects `10-bit SDR` (`臻彩MAX` etc.) desktop playback from orphaned web HDR lease washout (`sdr_override`).
    """

    def __init__(self, lease_mgr: HdrLeaseManager, hdr_setter=None):
        self._lease_mgr = lease_mgr
        self._hdr_setter = hdr_setter
        self._lock = threading.Lock()
        self._notified_keys: set[tuple[int, str]] = set()
        self._auto_switched_keys: set[tuple[int, str]] = set()
        # Per-PID cache: pid -> {"pid", "exe", "cmdline", "last_fpath", "last_wtitle", "cached_hdr_info"}
        self._player_cache: dict[int, dict] = {}
        self._last_state: dict = {
            "active_player_pid": None,
            "active_player_exe": "",
            "media_label": "",
            "is_hdr_media": False,
            "hdr_format": "SDR",
            "sdr_client_foreground": "",
            "active_client_pid": None,
            "active_client_exe": "",
            "active_client_label": "",
        }

    def snapshot(self) -> dict:
        with self._lock:
            return dict(self._last_state)

    def _collect_visible_titles_for_pids(self, target_pids: set[int]) -> dict[int, str]:
        titles: dict[int, str] = {}
        if not target_pids:
            return titles
        tbuf = ctypes.create_unicode_buffer(260)

        def _cb(hwnd, _lp):
            if not user32.IsWindowVisible(hwnd):
                return True
            pid_dw = wintypes.DWORD(0)
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid_dw))
            wpid = int(pid_dw.value)
            if wpid not in target_pids:
                return True
            n = user32.GetWindowTextW(hwnd, tbuf, 259)
            if n > 0:
                txt = tbuf.value.strip()
                if txt and len(txt) > len(titles.get(wpid, "")):
                    titles[wpid] = txt
            return True

        cb_ref = WNDENUMPROC(_cb)
        user32.EnumWindows(cb_ref, 0)
        return titles

    def _release_closed_desktop_client_windows(
        self,
        client_procs: list[tuple[int, str]],
        titles: dict[int, str],
    ) -> None:
        bound_sessions = self._lease_mgr.get_bound_app_sessions()
        if not bound_sessions:
            return
        visible_client_exes = {
            cexe for cpid, cexe in client_procs if titles.get(cpid)
        }
        visible_client_pids = {
            cpid for cpid, _ in client_procs if titles.get(cpid)
        }
        for sess in bound_sessions:
            plat_low = str(sess.get("platform") or "").strip().lower()
            if plat_low not in _DESKTOP_STREAMING_CLIENT_EXES:
                continue
            spid = sess.get("pid")
            # Keep lease alive while either the bound PID or another window-owning process of the same
            # multi-process Electron/CEF desktop client still has a visible window (including Taskbar-minimized).
            if (spid is not None and spid in visible_client_pids) or (plat_low in visible_client_exes):
                continue
            self._lease_mgr.release(
                str(sess.get("session_id") or ""),
                reason="desktop_client_window_closed",
                grace_override_sec=2.5,
            )

    def poll(
        self,
        proc_entries: list[tuple[int, str]],
        current_hdr_enabled: bool,
        notify_cb=None,
    ) -> dict:
        player_procs: list[tuple[int, str]] = []
        client_procs: list[tuple[int, str]] = []
        for pid, exe_low in proc_entries:
            if exe_low in _LOCAL_PLAYER_EXES:
                player_procs.append((pid, exe_low))
            elif exe_low in _DESKTOP_STREAMING_CLIENT_EXES:
                client_procs.append((pid, exe_low))

        if not player_procs and not client_procs:
            self._release_closed_desktop_client_windows([], {})
            if self._notified_keys:
                self._notified_keys.clear()
            if self._auto_switched_keys:
                self._auto_switched_keys.clear()
            if self._player_cache:
                self._player_cache.clear()
            idle_state = {
                "active_player_pid": None,
                "active_player_exe": "",
                "media_label": "",
                "is_hdr_media": False,
                "hdr_format": "SDR",
                "sdr_client_foreground": "",
                "active_client_pid": None,
                "active_client_exe": "",
                "active_client_label": "",
            }
            with self._lock:
                self._last_state = idle_state
            return idle_state

        live_player_pids = {p[0] for p in player_procs}
        live_client_pids = {p[0] for p in client_procs}
        live_watch_pids = live_player_pids | live_client_pids
        if self._notified_keys:
            self._notified_keys = {k for k in self._notified_keys if k[0] in live_watch_pids}
        if self._auto_switched_keys:
            self._auto_switched_keys = {k for k in self._auto_switched_keys if k[0] in live_watch_pids}
        for cached_pid in [k for k in self._player_cache if k not in live_player_pids]:
            self._player_cache.pop(cached_pid, None)

        fg_pid = 0
        fg_hwnd = user32.GetForegroundWindow()
        if fg_hwnd:
            pdw = wintypes.DWORD(0)
            user32.GetWindowThreadProcessId(fg_hwnd, ctypes.byref(pdw))
            fg_pid = int(pdw.value)

        titles = self._collect_visible_titles_for_pids(live_watch_pids)

        # If a Bilibili / Tencent / Quark desktop client had an HDR lease bound and its visible window was
        # closed to the System Tray (`×` -> SW_HIDE, 0 visible windows while background tray PID remains),
        # automatically release the lease with a 2.5s SDR restore grace!
        self._release_closed_desktop_client_windows(client_procs, titles)

        sdr_fg_name = ""
        best_client: dict | None = None
        best_player = None

        for cpid, cexe in client_procs:
            ctitle = titles.get(cpid, "")
            if not ctitle:
                continue
            c_hdr = sniff_media_hdr_bytes(b"", filename_hint=ctitle)
            c_cand = {
                "pid": cpid,
                "exe": cexe,
                "filepath": "",
                "label": ctitle[:80],
                "is_hdr": bool(c_hdr["is_hdr"]),
                "hdr_format": c_hdr["format"],
                "is_fg": cpid == fg_pid,
            }
            if best_client is None or c_cand["is_fg"] or (
                not best_client["is_fg"] and len(c_cand["label"]) > len(best_client["label"])
            ):
                best_client = c_cand
            if c_cand["is_fg"] and not c_cand["is_hdr"]:
                sdr_fg_name = cexe
            if c_cand["is_hdr"]:
                if best_player is None or (not best_player["is_hdr"]) or c_cand["is_fg"]:
                    best_player = c_cand

        for ppid, pexe in player_procs:
            wtitle = titles.get(ppid, "")
            cached = self._player_cache.get(ppid)
            if cached is not None and cached.get("exe") == pexe and (
                cached.get("cmdline") or wtitle == cached.get("last_wtitle", "")
            ):
                cmdline = cached["cmdline"]
                fpath = cached["last_fpath"]
            else:
                cmdline = ""
                h_lim = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, ppid)
                if h_lim:
                    try:
                        cmdline = get_process_command_line(h_lim)
                    finally:
                        kernel32.CloseHandle(h_lim)
                m_path = _MEDIA_PATH_ARG_RE.search(cmdline)
                fpath = (m_path.group(1) or m_path.group(2)) if m_path else None

            if not fpath and not wtitle:
                self._player_cache[ppid] = {
                    "pid": ppid,
                    "exe": pexe,
                    "cmdline": cmdline,
                    "last_fpath": None,
                    "last_wtitle": "",
                    "cached_hdr_info": None,
                }
                continue

            if (
                cached is not None
                and cached.get("exe") == pexe
                and cached.get("cached_hdr_info") is not None
                and cached.get("last_fpath") == fpath
                and cached.get("last_wtitle") == wtitle
            ):
                hdr_inf = cached["cached_hdr_info"]
            else:
                hdr_inf = sniff_media_file_hdr_info(fpath, title_hint=wtitle)
                self._player_cache[ppid] = {
                    "pid": ppid,
                    "exe": pexe,
                    "cmdline": cmdline,
                    "last_fpath": fpath,
                    "last_wtitle": wtitle,
                    "cached_hdr_info": hdr_inf,
                }

            label = os.path.basename(fpath) if fpath else wtitle[:80]
            cand = {
                "pid": ppid,
                "exe": pexe,
                "filepath": fpath or "",
                "label": label,
                "is_hdr": bool(hdr_inf["is_hdr"]),
                "hdr_format": hdr_inf["format"],
                "is_fg": ppid == fg_pid,
            }
            if best_player is None or (cand["is_hdr"] and not best_player["is_hdr"]) or cand["is_fg"]:
                best_player = cand

        # SDR washout protection when switching foreground to Bilibili / QQLive / Quark playing non-HDR content
        # while ONLY an orphaned (`session_count == 0`) HDR lease remains active
        if sdr_fg_name and (best_player is None or not best_player["is_hdr"]):
            snap_lease = self._lease_mgr.snapshot()
            if snap_lease["active"] and current_hdr_enabled and snap_lease["session_count"] == 0:
                self._lease_mgr.sdr_override(platform=sdr_fg_name)

        auto_hdr_triggered = False
        if best_player and best_player["is_hdr"]:
            nkey = (best_player["pid"], best_player["label"])
            prefs = self._lease_mgr.get_prefs()
            src_name = _DESKTOP_CLIENT_LABELS.get(best_player["exe"], "本地")
            if not current_hdr_enabled:
                if prefs.get("auto_enable_hdr", False) and nkey not in self._auto_switched_keys:
                    self._auto_switched_keys.add(nkey)
                    self._notified_keys.add(nkey)
                    self._lease_mgr.acquire(
                        session_id=f"app:pid:{best_player['pid']}",
                        platform=best_player["exe"],
                        pid=best_player["pid"],
                    )
                    setter = (
                        self._hdr_setter
                        or getattr(self._lease_mgr, "_hdr_setter", None)
                        or set_windows_hdr_state
                    )
                    try:
                        hdr_res = setter(enable=True)
                    except Exception as exc:
                        hdr_res = {"ok": False, "error": str(exc)}
                    if hdr_res.get("ok") and hdr_res.get("hdr_enabled", True):
                        auto_hdr_triggered = True
                        if notify_cb is not None and prefs.get("desktop_notify_hdr", True):
                            notify_cb(
                                f"🤖 已為{src_name} HDR 片源自動開啟 HDR10（關閉視窗自動還原 SDR）",
                                f"{best_player['label'][:48]}",
                            )
                    else:
                        self._lease_mgr.release(
                            f"app:pid:{best_player['pid']}",
                            reason="autopilot_hdr_unavailable",
                        )
                elif not prefs.get("auto_enable_hdr", False) and nkey not in self._notified_keys:
                    self._notified_keys.add(nkey)
                    if notify_cb is not None and prefs.get("desktop_notify_hdr", True):
                        notify_cb(
                            f"檢測到{src_name} {best_player['hdr_format']} 片源播放",
                            f"{best_player['label'][:48]}\n點擊此通知、雙擊托盤或按 Ctrl+Alt+H 開啟 HDR10（關閉視窗自動回 SDR）",
                        )
            elif current_hdr_enabled and self._lease_mgr.snapshot()["active"]:
                self._lease_mgr.heartbeat(
                    session_id=f"app:pid:{best_player['pid']}",
                    platform=best_player["exe"],
                    content_range="hdr",
                    active=True,
                    pid=best_player["pid"],
                )

        new_state = {
            "active_player_pid": best_player["pid"] if best_player else None,
            "active_player_exe": best_player["exe"] if best_player else "",
            "media_label": best_player["label"] if best_player else "",
            "is_hdr_media": bool(best_player["is_hdr"]) if best_player else False,
            "hdr_format": best_player["hdr_format"] if best_player else "SDR",
            "sdr_client_foreground": sdr_fg_name,
            "active_client_pid": best_client["pid"] if best_client else None,
            "active_client_exe": best_client["exe"] if best_client else "",
            "active_client_label": best_client["label"] if best_client else "",
            "auto_hdr_triggered": auto_hdr_triggered,
        }
        with self._lock:
            self._last_state = new_state
        return new_state


_GLOBAL_HDR_LEASE_MGR = HdrLeaseManager()
_GLOBAL_DESKTOP_WATCHER = DesktopMediaWatcher(_GLOBAL_HDR_LEASE_MGR)


# ---------------------------------------------------------------------------
# Pure-Win32 Zero-Dependency System Tray & Ctrl+Alt+H Global Hotkey (`Shell_NotifyIconW`)
# ---------------------------------------------------------------------------
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)

WM_DESTROY = 0x0002
WM_COMMAND = 0x0111
WM_HOTKEY = 0x0312
WM_USER = 0x0400
WM_TRAY_CALLBACK = WM_USER + 20
WM_TRAY_REFRESH = WM_USER + 21
WM_TRAY_BALLOON = WM_USER + 22

WM_LBUTTONUP = 0x0202
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONUP = 0x0205
NIN_BALLOONUSERCLICK = WM_USER + 5

NIM_ADD = 0x00000000
NIM_MODIFY = 0x00000001
NIM_DELETE = 0x00000002
NIF_MESSAGE = 0x00000001
NIF_ICON = 0x00000002
NIF_TIP = 0x00000004
NIF_INFO = 0x00000010
NIIF_INFO = 0x00000001

MF_STRING = 0x0000
MF_GRAYED = 0x0001
MF_DISABLED = 0x0002
MF_CHECKED = 0x0008
MF_POPUP = 0x0010
MF_SEPARATOR = 0x0800
TPM_RIGHTBUTTON = 0x0002
TPM_BOTTOMALIGN = 0x0020
TPM_RETURNCMD = 0x0100

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_NOREPEAT = 0x4000
VK_H = 0x48
HOTKEY_ID_HDR_LEASE = 1

IDM_TOGGLE_LEASE_HDR = 1001
IDM_TOGGLE_MANUAL_HDR = 1002
IDM_PREF_AUTO_RESTORE = 1003
IDM_PREF_HOTKEY = 1004
IDM_NETFLIX_MODE = 1005
IDM_REMOTE_MODE = 1006
IDM_INSTALL_USERSCRIPTS = 1007
IDM_RESTART_EDGE = 1008
IDM_RUN_DOCTOR = 1009
IDM_OPEN_CONTROL_CENTER = 1010
IDM_OPEN_PROJECT_DIR = 1011
IDM_QUIT_DAEMON = 1012
IDM_PREF_AUTO_ENABLE = 1013
IDM_INSTALL_BROWSER_BASE = 1020
_TRAY_BROWSER_ID_ORDER = ("edge", "chrome", "firefox", "brave", "vivaldi")

WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


class WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
    ]


class POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


class MSG(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("message", wintypes.UINT),
        ("wParam", wintypes.WPARAM),
        ("lParam", wintypes.LPARAM),
        ("time", wintypes.DWORD),
        ("pt", POINT),
    ]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class ICONINFO(ctypes.Structure):
    _fields_ = [
        ("fIcon", wintypes.BOOL),
        ("xHotspot", wintypes.DWORD),
        ("yHotspot", wintypes.DWORD),
        ("hbmMask", wintypes.HBITMAP),
        ("hbmColor", wintypes.HBITMAP),
    ]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("hWnd", wintypes.HWND),
        ("uID", wintypes.UINT),
        ("uFlags", wintypes.UINT),
        ("uCallbackMessage", wintypes.UINT),
        ("hIcon", wintypes.HICON),
        ("szTip", wintypes.WCHAR * 128),
        ("dwState", wintypes.DWORD),
        ("dwStateMask", wintypes.DWORD),
        ("szInfo", wintypes.WCHAR * 256),
        ("uTimeoutOrVersion", wintypes.UINT),
        ("szInfoTitle", wintypes.WCHAR * 64),
        ("dwInfoFlags", wintypes.DWORD),
        ("guidItem", ctypes.c_byte * 16),
        ("hBalloonIcon", wintypes.HICON),
    ]


user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.DefWindowProcW.restype = ctypes.c_ssize_t
user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
user32.RegisterClassW.restype = wintypes.ATOM
user32.UnregisterClassW.argtypes = [wintypes.LPCWSTR, wintypes.HINSTANCE]
user32.UnregisterClassW.restype = wintypes.BOOL
user32.CreateWindowExW.argtypes = [
    wintypes.DWORD,
    wintypes.LPCWSTR,
    wintypes.LPCWSTR,
    wintypes.DWORD,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    wintypes.HWND,
    wintypes.HMENU,
    wintypes.HINSTANCE,
    ctypes.c_void_p,
]
user32.CreateWindowExW.restype = wintypes.HWND
user32.DestroyWindow.argtypes = [wintypes.HWND]
user32.DestroyWindow.restype = wintypes.BOOL
user32.GetMessageW.argtypes = [ctypes.POINTER(MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
user32.GetMessageW.restype = wintypes.BOOL
user32.TranslateMessage.argtypes = [ctypes.POINTER(MSG)]
user32.TranslateMessage.restype = wintypes.BOOL
user32.DispatchMessageW.argtypes = [ctypes.POINTER(MSG)]
user32.DispatchMessageW.restype = ctypes.c_ssize_t
user32.PostQuitMessage.argtypes = [ctypes.c_int]
user32.PostQuitMessage.restype = None
user32.RegisterWindowMessageW.argtypes = [wintypes.LPCWSTR]
user32.RegisterWindowMessageW.restype = wintypes.UINT
user32.CreatePopupMenu.argtypes = []
user32.CreatePopupMenu.restype = wintypes.HMENU
user32.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR]
user32.AppendMenuW.restype = wintypes.BOOL
user32.TrackPopupMenu.argtypes = [
    wintypes.HMENU,
    wintypes.UINT,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    wintypes.HWND,
    ctypes.c_void_p,
]
user32.TrackPopupMenu.restype = wintypes.BOOL
user32.DestroyMenu.argtypes = [wintypes.HMENU]
user32.DestroyMenu.restype = wintypes.BOOL
user32.GetCursorPos.argtypes = [ctypes.POINTER(POINT)]
user32.GetCursorPos.restype = wintypes.BOOL
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.SetForegroundWindow.restype = wintypes.BOOL
user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
user32.RegisterHotKey.restype = wintypes.BOOL
user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
user32.UnregisterHotKey.restype = wintypes.BOOL
user32.CreateIconIndirect.argtypes = [ctypes.POINTER(ICONINFO)]
user32.CreateIconIndirect.restype = wintypes.HICON
user32.DestroyIcon.argtypes = [wintypes.HICON]
user32.DestroyIcon.restype = wintypes.BOOL
user32.MessageBoxW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.UINT]
user32.MessageBoxW.restype = ctypes.c_int

gdi32.CreateDIBSection.argtypes = [
    wintypes.HDC,
    ctypes.POINTER(BITMAPINFOHEADER),
    wintypes.UINT,
    ctypes.POINTER(ctypes.c_void_p),
    wintypes.HANDLE,
    wintypes.DWORD,
]
gdi32.CreateDIBSection.restype = wintypes.HBITMAP
gdi32.CreateBitmap.argtypes = [ctypes.c_int, ctypes.c_int, wintypes.UINT, wintypes.UINT, ctypes.c_void_p]
gdi32.CreateBitmap.restype = wintypes.HBITMAP
gdi32.DeleteObject.argtypes = [ctypes.c_void_p]
gdi32.DeleteObject.restype = wintypes.BOOL

shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
shell32.Shell_NotifyIconW.restype = wintypes.BOOL
shell32.ShellExecuteW.argtypes = [
    wintypes.HWND,
    wintypes.LPCWSTR,
    wintypes.LPCWSTR,
    wintypes.LPCWSTR,
    wintypes.LPCWSTR,
    ctypes.c_int,
]
shell32.ShellExecuteW.restype = wintypes.HINSTANCE

_GLYPH_5X7 = {
    "4": [0b10010, 0b10010, 0b10010, 0b11111, 0b00010, 0b00010, 0b00010],
    "K": [0b10001, 0b10010, 0b10100, 0b11000, 0b10100, 0b10010, 0b10001],
    "H": [0b10001, 0b10001, 0b10001, 0b11111, 0b10001, 0b10001, 0b10001],
    "D": [0b11110, 0b10001, 0b10001, 0b10001, 0b10001, 0b10001, 0b11110],
    "!": [0b00100, 0b00100, 0b00100, 0b00100, 0b00100, 0b00000, 0b00100],
}


def _create_badge_hicon(bg_rgb: tuple[int, int, int], text2: str, accent_dot_rgb: tuple[int, int, int] | None = None) -> int:
    w, h = 32, 32
    bmi = BITMAPINFOHEADER()
    bmi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bmi.biWidth = w
    bmi.biHeight = -h  # top-down DIB
    bmi.biPlanes = 1
    bmi.biBitCount = 32
    bmi.biCompression = 0
    bits_ptr = ctypes.c_void_p()
    hbm_color = gdi32.CreateDIBSection(None, ctypes.byref(bmi), 0, ctypes.byref(bits_ptr), None, 0)
    if not hbm_color or not bits_ptr.value:
        if hbm_color:
            gdi32.DeleteObject(hbm_color)
        return 0

    pixels = (ctypes.c_uint32 * (w * h))()
    r_bg, g_bg, b_bg = bg_rgb
    bg_argb = (0xFF << 24) | (r_bg << 16) | (g_bg << 8) | b_bg
    border_argb = (0xFF << 24) | (min(255, r_bg + 45) << 16) | (min(255, g_bg + 45) << 8) | min(255, b_bg + 45)
    fg_argb = 0xFFFFFFFF

    for y in range(2, h - 2):
        for x in range(2, w - 2):
            # Rounded corner cut
            dx = min(x - 2, (w - 3) - x)
            dy = min(y - 2, (h - 3) - y)
            if dx + dy < 2:
                continue
            is_edge = x in (2, w - 3) or y in (2, h - 3) or (dx + dy == 2)
            pixels[y * w + x] = border_argb if is_edge else bg_argb

    # Draw 2-character 5x7 glyph scaled 2x (each char 10x14, total 22x14 centered at x=5, y=9)
    chars = (text2 or "4K")[:2]
    start_x = 5 if len(chars) == 2 else 11
    for ci, ch in enumerate(chars):
        rows = _GLYPH_5X7.get(ch, _GLYPH_5X7["4"])
        ox = start_x + ci * 12
        oy = 9
        for ry, row_bits in enumerate(rows):
            for rx in range(5):
                if (row_bits >> (4 - rx)) & 1:
                    for sy in range(2):
                        for sx in range(2):
                            px = ox + rx * 2 + sx
                            py = oy + ry * 2 + sy
                            if 0 <= px < w and 0 <= py < h:
                                pixels[py * w + px] = fg_argb

    if accent_dot_rgb is not None:
        dr, dg, db = accent_dot_rgb
        dot_argb = (0xFF << 24) | (dr << 16) | (dg << 8) | db
        for y in range(2, 10):
            for x in range(w - 10, w - 2):
                if (x - (w - 6)) ** 2 + (y - 6) ** 2 <= 14:
                    pixels[y * w + x] = dot_argb

    ctypes.memmove(bits_ptr.value, ctypes.byref(pixels), ctypes.sizeof(pixels))
    mask_bytes = (ctypes.c_ubyte * ((w * h) // 8))()
    hbm_mask = gdi32.CreateBitmap(w, h, 1, 1, ctypes.byref(mask_bytes))
    if not hbm_mask:
        gdi32.DeleteObject(hbm_color)
        return 0
    try:
        ii = ICONINFO()
        ii.fIcon = True
        ii.hbmMask = hbm_mask
        ii.hbmColor = hbm_color
        hicon = user32.CreateIconIndirect(ctypes.byref(ii))
        return int(hicon or 0)
    finally:
        gdi32.DeleteObject(hbm_mask)
        gdi32.DeleteObject(hbm_color)


_CHROMIUM_USERSCRIPT_EXT_IDS = (
    "dhdgffkkebhmkfjojejmpbldmpobfkfo",  # Tampermonkey (Chrome Web Store)
    "iikmkjmpaadaobahmlepeloendndfphd",  # Tampermonkey (Edge Add-ons)
    "gcalenpjmijncebpfijmoaglllgpjagf",  # Tampermonkey Beta
    "hdokiejnpimakedhajhdlcegeplioahd",  # Violentmonkey
    "jinjaccalgkegednnccohejagnlnfdag",  # Violentmonkey (Chrome Web Store)
)
_FIREFOX_USERSCRIPT_XPI_NAMES = (
    "firefox@tampermonkey.net.xpi",
    "{aecec67f-0d10-4fa7-b7c7-609a2db280cf}.xpi",  # Violentmonkey
    "{e4a8a97b-f2ed-450b-b12d-ee082ba24781}.xpi",  # Greasemonkey
)


def _resolve_browser_exe_path(exe_name: str, fallback_paths: tuple[str, ...]) -> str | None:
    for root_hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for subkey in (
            rf"Software\Microsoft\Windows\CurrentVersion\App Paths\{exe_name}",
            rf"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\App Paths\{exe_name}",
        ):
            try:
                with winreg.OpenKey(root_hive, subkey) as k:
                    val, _ = winreg.QueryValueEx(k, "")
                    cand = str(val or "").strip().strip('"')
                    if cand and os.path.isfile(cand):
                        return os.path.abspath(cand)
            except OSError:
                continue
    for raw_p in fallback_paths:
        cand = os.path.expandvars(raw_p)
        if os.path.isfile(cand):
            return os.path.abspath(cand)
    return None


def _chromium_user_data_has_userscript_ext(user_data_dir: str) -> bool:
    base = os.path.expandvars(user_data_dir)
    if not os.path.isdir(base):
        return False
    for ext_id in _CHROMIUM_USERSCRIPT_EXT_IDS:
        if glob.glob(os.path.join(base, "*", "Extensions", ext_id)):
            return True
    return False


def _firefox_profiles_have_userscript_ext() -> bool:
    ff_profiles = os.path.expandvars(r"%APPDATA%\Mozilla\Firefox\Profiles")
    if not os.path.isdir(ff_profiles):
        return False
    for xpi_name in _FIREFOX_USERSCRIPT_XPI_NAMES:
        if glob.glob(os.path.join(ff_profiles, "*", "extensions", xpi_name)):
            return True
    return False


def discover_userscript_browsers() -> dict:
    """
    Discovers installed browsers for user-selectable single-browser script installation:
      - Microsoft Edge: supports BOTH `Netflix_Win10_4K_HDR_Fix.user.js` + `Streaming_HDR_Assistant.user.js`
      - Chrome / Firefox / Brave / Vivaldi: supports `Streaming_HDR_Assistant.user.js` (cross-platform HDR10 / SDR-protect).
    """
    installed: list[dict] = []
    targets: list[dict] = []
    skipped_no_ext: list[dict] = []

    msedge = discover_msedge_exe_path()
    if msedge:
        edge_has_ext = _chromium_user_data_has_userscript_ext(
            r"%LOCALAPPDATA%\Microsoft\Edge\User Data"
        )
        edge_entry = {
            "id": "edge",
            "name": "Microsoft Edge",
            "exe": msedge,
            "scripts": list(SERVABLE_USERSCRIPTS),
            "has_userscript_ext": edge_has_ext,
            "role_desc": "Netflix 4K HDR10 + 跨平台 HDR 双脚本 [推荐]",
        }
        installed.append(edge_entry)
        targets.append(edge_entry)

    secondary_specs = (
        (
            "chrome",
            "Google Chrome",
            "chrome.exe",
            (
                r"%ProgramFiles%\Google\Chrome\Application\chrome.exe",
                r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe",
                r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe",
            ),
            "chromium",
            r"%LOCALAPPDATA%\Google\Chrome\User Data",
        ),
        (
            "firefox",
            "Mozilla Firefox",
            "firefox.exe",
            (
                r"%ProgramFiles%\Mozilla Firefox\firefox.exe",
                r"%ProgramFiles(x86)%\Mozilla Firefox\firefox.exe",
            ),
            "firefox",
            "",
        ),
        (
            "brave",
            "Brave",
            "brave.exe",
            (
                r"%ProgramFiles%\BraveSoftware\Brave-Browser\Application\brave.exe",
                r"%LOCALAPPDATA%\BraveSoftware\Brave-Browser\Application\brave.exe",
            ),
            "chromium",
            r"%LOCALAPPDATA%\BraveSoftware\Brave-Browser\User Data",
        ),
        (
            "vivaldi",
            "Vivaldi",
            "vivaldi.exe",
            (
                r"%LOCALAPPDATA%\Vivaldi\Application\vivaldi.exe",
                r"%ProgramFiles%\Vivaldi\Application\vivaldi.exe",
            ),
            "chromium",
            r"%LOCALAPPDATA%\Vivaldi\User Data",
        ),
    )

    cross_platform_only = ["Streaming_HDR_Assistant.user.js"]
    for bid, bname, exe_nm, fb_paths, engine, ud_dir in secondary_specs:
        exe_p = _resolve_browser_exe_path(exe_nm, fb_paths)
        if not exe_p:
            continue
        has_ext = (
            _firefox_profiles_have_userscript_ext()
            if engine == "firefox"
            else _chromium_user_data_has_userscript_ext(ud_dir)
        )
        entry = {
            "id": bid,
            "name": bname,
            "exe": exe_p,
            "scripts": list(cross_platform_only),
            "has_userscript_ext": has_ext,
            "role_desc": "YouTube / B站 / 腾讯视频 / 夸克网盘 跨平台 HDR 助手",
        }
        installed.append(entry)
        if has_ext:
            targets.append(entry)
        else:
            skipped_no_ext.append(entry)

    return {
        "installed": installed,
        "targets": targets,
        "skipped_no_tampermonkey": skipped_no_ext,
    }


def _read_userscript_version_badge(fname: str) -> str:
    fpath = os.path.join(os.path.dirname(os.path.abspath(__file__)), fname)
    try:
        with open(fpath, "r", encoding="utf-8", errors="ignore") as fh:
            head = fh.read(2048)
        m = re.search(r"(?m)^\s*//\s*@version\s+([^\s]+)", head)
        if m:
            return "v" + m.group(1).lstrip("vV")
    except OSError:
        pass
    return "latest"


def build_userscript_installer_html(port: int = DEFAULT_HTTP_PORT, target_browser: str = "") -> bytes:
    """
    Renders the local Loopback Visual Userscript Installer Hub (`http://127.0.0.1:<port>/install`).
    Eliminates cold-start raw JavaScript source walls in Chrome MV3 (sleeping DNR service worker or
    non-Tampermonkey browser profile) and Firefox MV2 (pre-`_.late` startup tab race).
    """
    nf_ver = _read_userscript_version_badge("Netflix_Win10_4K_HDR_Fix.user.js")
    sh_ver = _read_userscript_version_badge("Streaming_HDR_Assistant.user.js")
    hint_b = re.sub(r"[^a-z]", "", (target_browser or "").lower())[:16]

    html_doc = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>油猴脚本本地安装与更新中心 ({COMPANION_VERSION})</title>
<style>
  :root {{
    color-scheme: dark;
    --bg: #0d1117;
    --card: #161b22;
    --border: #30363d;
    --text: #e6edf3;
    --muted: #8b949e;
    --accent: #2f81f7;
    --accent-hover: #388bfd;
    --green: #238636;
    --green-hover: #2ea043;
    --amber: #d29922;
    --warn-bg: rgba(210, 153, 34, 0.14);
    --ok-bg: rgba(46, 160, 67, 0.15);
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    padding: 32px 18px 48px;
    font-family: "Segoe UI", "Microsoft YaHei UI", system-ui, -apple-system, sans-serif;
    background: var(--bg);
    color: var(--text);
    line-height: 1.55;
  }}
  .wrap {{ max-width: 760px; margin: 0 auto; }}
  .hdr {{
    display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap;
    gap: 12px; margin-bottom: 18px; padding-bottom: 14px; border-bottom: 1px solid var(--border);
  }}
  .hdr h1 {{ margin: 0; font-size: 21px; font-weight: 650; }}
  .badge {{
    display: inline-block; padding: 3px 10px; border-radius: 999px; font-size: 12px;
    background: rgba(47, 129, 247, 0.18); color: #79c0ff; border: 1px solid rgba(56, 139, 253, 0.4);
  }}
  .sub {{ margin: 0 0 18px; color: var(--muted); font-size: 14px; }}
  #statusBox {{
    display: none; margin-bottom: 16px; padding: 13px 16px; border-radius: 10px;
    border: 1px solid var(--border); font-size: 14px;
  }}
  #statusBox.info {{ display: block; background: rgba(47,129,247,0.12); border-color: rgba(56,139,253,0.45); }}
  #statusBox.ok {{ display: block; background: var(--ok-bg); border-color: rgba(46,160,67,0.5); color: #7ee787; }}
  #statusBox.warn {{ display: block; background: var(--warn-bg); border-color: rgba(210,153,34,0.55); color: #f2cc60; }}
  #permGuideCard {{
    margin-bottom: 18px; padding: 16px 18px; border-radius: 11px;
    background: rgba(210, 153, 34, 0.12); border: 1px solid rgba(210, 153, 34, 0.6); font-size: 13.5px;
  }}
  #permGuideCard.verified {{
    background: rgba(46, 160, 67, 0.13); border-color: rgba(46, 160, 67, 0.55);
  }}
  #permGuideCard h3 {{ margin: 0 0 8px; font-size: 15px; color: #f2cc60; }}
  #permGuideCard.verified h3 {{ color: #7ee787; margin-bottom: 4px; }}
  #permGuideCard ol {{ margin: 6px 0 12px; padding-left: 20px; color: var(--text); }}
  #permGuideCard li {{ margin-bottom: 5px; }}
  .code-pill {{
    display: inline-block; padding: 1px 7px; border-radius: 5px; font-family: Consolas, monospace;
    font-size: 12.5px; background: rgba(110,118,129,0.25); color: #79c0ff; user-select: all;
  }}
  .pill-group {{ display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }}
  .live-pill {{
    font-size: 12px; padding: 2px 10px; border-radius: 999px;
    background: rgba(139,148,158,0.18); color: var(--muted); border: 1px solid rgba(139,148,158,0.35);
  }}
  .live-pill.active {{
    background: rgba(46,160,67,0.2); color: #7ee787; border-color: rgba(46,160,67,0.6); font-weight: 600;
  }}
  #helpBox {{
    display: none; margin-bottom: 20px; padding: 16px 18px; border-radius: 10px;
    background: rgba(210, 153, 34, 0.11); border: 1px solid rgba(210, 153, 34, 0.55); font-size: 13.5px;
  }}
  #helpBox h3 {{ margin: 0 0 8px; font-size: 15px; color: #f2cc60; }}
  #helpBox ol {{ margin: 6px 0 12px; padding-left: 20px; color: var(--text); }}
  #helpBox li {{ margin-bottom: 5px; }}
  .card {{
    background: var(--card); border: 1px solid var(--border); border-radius: 12px;
    padding: 18px 20px; margin-bottom: 16px;
  }}
  .card.recommended {{ border-color: rgba(56, 139, 253, 0.65); }}
  .card-top {{ display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; }}
  .card h2 {{ margin: 0; font-size: 16.5px; font-weight: 650; }}
  .ver {{ font-size: 12px; color: #7ee787; background: rgba(46,160,67,0.16); padding: 2px 9px; border-radius: 999px; }}
  .desc {{ margin: 9px 0 14px; font-size: 13.5px; color: var(--muted); }}
  .btns {{ display: flex; flex-wrap: wrap; gap: 10px; align-items: center; }}
  .btn {{
    display: inline-flex; align-items: center; gap: 6px; padding: 8px 16px; border-radius: 8px;
    font-size: 13.5px; font-weight: 600; text-decoration: none; cursor: pointer;
    border: 1px solid var(--border); background: #21262d; color: var(--text);
    transition: background 0.12s ease, border-color 0.12s ease;
  }}
  .btn:hover {{ background: #30363d; }}
  .btn-primary {{ background: var(--green); border-color: rgba(240,246,252,0.15); color: #fff; }}
  .btn-primary:hover {{ background: var(--green-hover); }}
  .btn-accent {{ background: var(--accent); border-color: rgba(240,246,252,0.15); color: #fff; }}
  .btn-accent:hover {{ background: var(--accent-hover); }}
  .note-muted {{ font-size: 12.5px; color: var(--muted); margin-top: 10px; }}
  .footer {{ margin-top: 22px; font-size: 12.5px; color: var(--muted); text-align: center; }}
</style>
</head>
<body data-browser-hint="{hint_b}" data-port="{int(port)}">
<div class="wrap">
  <div class="hdr">
    <h1>⚡ 油猴脚本本地安装 / 更新中心</h1>
    <span class="badge" id="browserBadge">正在检测当前浏览器…</span>
  </div>
  <p class="sub" id="leadText">点击下方「安装 / 更新此脚本」即可唤起当前浏览器的 Tampermonkey（篡改猴）确认页，不会直接打开乱码或源码页。</p>

  <div id="statusBox"></div>

  <div id="permGuideCard">
    <h3 id="permGuideTitle">🔔 必看关键一步：Chrome / Edge 必须开启「允许运行用户脚本」，否则装完脚本也不会生效！</h3>
    <div id="permGuideBody">
      <div style="color:var(--muted);margin-bottom:6px;">新版 Chrome / Edge 默认关闭了篡改猴（Tampermonkey）运行脚本的权限，哪怕脚本显示「已安装」，不打开该开关打开视频网页也毫无反应。只需设置一次：</div>
      <ol>
        <li>先点击下方卡片的 <strong>「⚡ 安装 / 更新此脚本」</strong>，在弹出的篡改猴页面点「安装」，并确认篡改猴面板里脚本开关为开启状态。</li>
        <li>点击下方 <strong>「📋 一键复制篡改猴权限设置地址」</strong>，按 <code>Ctrl+T</code> 新建标签页粘贴到地址栏回车（或点右上角扩展图标 → 管理扩展程序 → 篡改猴「详情」）。</li>
        <li>确保扩展页右上角 <strong>「开发者模式」</strong> 已开启，然后在篡改猴详情页中间找到并打开 <strong>「允许运行用户脚本」</strong> 开关，最后回来点「🔄 检测脚本是否真正生效」！</li>
      </ol>
      <div class="btns">
        <button class="btn btn-accent" type="button" id="copyExtUrlBtn">📋 一键复制「篡改猴权限设置」地址</button>
        <button class="btn" type="button" id="recheckLiveBtn">🔄 我已开启，检测脚本是否真正生效</button>
        <span class="code-pill" id="extUrlDisplay">chrome://extensions/?id=dhdgffkkebhmkfjojejmpbldmpobfkfo</span>
      </div>
    </div>
  </div>

  <div id="helpBox">
    <h3>⚠️ 当前打开的浏览器账号分身未自动拦截油猴脚本</h3>
    <ol>
      <li><strong>请确认当前窗口已安装并启用 Tampermonkey（篡改猴）</strong>：如果您在 Chrome 使用了多个账号分身（Profile），请先在当前分身安装 Tampermonkey。</li>
      <li><strong>安装后必开权限</strong>：打开扩展管理页（<code id="helpExtCode">chrome://extensions</code>），开启右上角 <strong>「开发者模式」</strong>，并点进篡改猴「详情」开启 <strong>「允许运行用户脚本」</strong>。</li>
    </ol>
    <div class="btns">
      <a class="btn btn-accent" id="storeLink" href="https://www.tampermonkey.net/" target="_blank" rel="noopener noreferrer">🧩 前往安装 Tampermonkey 扩展</a>
      <button class="btn" type="button" id="helpCopyBtn">📋 一键复制刚才所选脚本代码（可手动新建粘贴）</button>
      <a class="btn" id="helpDlLink" href="#">💾 下载 .user.js 文件（直接拖入篡改猴面板）</a>
    </div>
  </div>

  <div id="cardsContainer">
    <div class="card recommended" id="cardNetflix">
      <div class="card-top">
        <h2>🎬 Netflix Windows 10/11 PlayReady 4K HDR Fix</h2>
        <div class="pill-group">
          <span class="live-pill" id="liveStateNetflix">⚪ 待检测生效状态</span>
          <span class="ver">{nf_ver} · Microsoft Edge 必装</span>
        </div>
      </div>
      <p class="desc">解锁 Edge / Netflix 应用 4K HDR10 与杜比全景声硬件直通，内置切屏 HDCP 2.2 防 E100 等待屏障、画面右上角一键开 HDR 及看完自动切回 SDR。</p>
      <div class="btns">
        <button class="btn btn-primary" type="button" data-install="Netflix_Win10_4K_HDR_Fix.user.js">⚡ 安装 / 更新此脚本</button>
        <button class="btn" type="button" data-copy="Netflix_Win10_4K_HDR_Fix.user.js">📋 复制代码</button>
        <a class="btn" href="/userscripts/Netflix_Win10_4K_HDR_Fix.user.js?download=1">💾 下载 .user.js</a>
      </div>
      <div class="note-muted" id="nfEdgeOnlyNote" style="display:none;">提示：Netflix 4K 硬件级 PlayReady SL3000 仅 Microsoft Edge 内置支持，Chrome / Firefox 无需安装此项，仅装下方跨平台助手即可。</div>
    </div>

    <div class="card recommended" id="cardStreaming">
      <div class="card-top">
        <h2>🌈 Streaming 4K HDR &amp; SDR-Protect Assistant（跨平台流媒体 HDR 助手）</h2>
        <div class="pill-group">
          <span class="live-pill" id="liveStateStreaming">⚪ 待检测生效状态</span>
          <span class="ver">{sh_ver} · Edge / Chrome / Firefox 通用</span>
        </div>
      </div>
      <p class="desc">支持 YouTube、B站（Bilibili）、腾讯视频网页版、夸克网盘网页版：检测 HDR10 / 杜比视界片源浮现鼠标一键开 HDR 按钮，看完退出或切回普通 SDR 视频自动还原 SDR 桌面防发灰。</p>
      <div class="btns">
        <button class="btn btn-primary" type="button" data-install="Streaming_HDR_Assistant.user.js">⚡ 安装 / 更新此脚本</button>
        <button class="btn" type="button" data-copy="Streaming_HDR_Assistant.user.js">📋 复制代码</button>
        <a class="btn" href="/userscripts/Streaming_HDR_Assistant.user.js?download=1">💾 下载 .user.js</a>
      </div>
    </div>
  </div>

  <div class="footer">本地安全回环服务 <code>127.0.0.1:{int(port)}</code> · 零外网依赖 · 安装完成后可直接关闭此页面</div>
</div>
<script>
(function () {{
  "use strict";
  var ua = navigator.userAgent || "";
  var hint = document.body.getAttribute("data-browser-hint") || "";
  var isFirefox = /Firefox\\//i.test(ua) || hint === "firefox";
  var isEdge = /Edg\\//i.test(ua) || (!isFirefox && hint === "edge" && !/Chrome\\//i.test(ua));
  var bLabel = isEdge ? "当前浏览器：Microsoft Edge（推荐安装以下 2 个脚本）"
    : (isFirefox ? "当前浏览器：Mozilla Firefox（推荐安装跨平台 HDR 助手）"
    : "当前浏览器：Chromium / Chrome（推荐安装跨平台 HDR 助手）");
  document.getElementById("browserBadge").textContent = bLabel;

  var storeUrl = isEdge
    ? "https://microsoftedge.microsoft.com/addons/detail/tampermonkey/iikmkjmpaadaobahmlepeloendndfphd"
    : (isFirefox
      ? "https://addons.mozilla.org/zh-CN/firefox/addon/tampermonkey/"
      : "https://chromewebstore.google.com/detail/tampermonkey/dhdgffkkebhmkfjojejmpbldmpobfkfo");
  document.getElementById("storeLink").href = storeUrl;

  var extManageUrl = isEdge
    ? "edge://extensions/?id=iikmkjmpaadaobahmlepeloendndfphd"
    : "chrome://extensions/?id=dhdgffkkebhmkfjojejmpbldmpobfkfo";
  document.getElementById("extUrlDisplay").textContent = extManageUrl;
  document.getElementById("helpExtCode").textContent = isEdge ? "edge://extensions" : "chrome://extensions";
  var permGuideCard = document.getElementById("permGuideCard");
  if (isFirefox) {{
    permGuideCard.style.display = "none";
  }}

  if (!isEdge) {{
    var container = document.getElementById("cardsContainer");
    var cStream = document.getElementById("cardStreaming");
    var cNf = document.getElementById("cardNetflix");
    container.insertBefore(cStream, cNf);
    cNf.classList.remove("recommended");
    cNf.style.opacity = "0.78";
    document.getElementById("nfEdgeOnlyNote").style.display = "block";
  }}

  var statusBox = document.getElementById("statusBox");
  var helpBox = document.getElementById("helpBox");
  var lastScript = "Streaming_HDR_Assistant.user.js";

  function setStatus(msg, cls) {{
    statusBox.className = cls || "info";
    statusBox.textContent = msg;
  }}

  function readLiveScriptVersions() {{
    var root = document.documentElement;
    var probe = window.__NF4K_INSTALL_ACTIVE__ || {{}};
    return {{
      netflix: (root && root.getAttribute("data-nf4k-netflix-active")) || probe.netflix || "",
      streaming: (root && root.getAttribute("data-nf4k-streaming-active")) || probe.streaming || ""
    }};
  }}

  function refreshLiveProbeState(fromRecheck) {{
    var live = readLiveScriptVersions();
    var nfPill = document.getElementById("liveStateNetflix");
    var shPill = document.getElementById("liveStateStreaming");
    if (live.netflix) {{
      nfPill.className = "live-pill active";
      nfPill.textContent = "🟢 已真正运行生效 (" + live.netflix + ")";
    }} else {{
      nfPill.className = "live-pill";
      nfPill.textContent = isEdge ? "⚪ 待生效（需安装并开启允许运行用户脚本）" : "⚪ 当前浏览器无需安装";
    }}
    if (live.streaming) {{
      shPill.className = "live-pill active";
      shPill.textContent = "🟢 已真正运行生效 (" + live.streaming + ")";
    }} else {{
      shPill.className = "live-pill";
      shPill.textContent = "⚪ 待生效（需安装并开启允许运行用户脚本）";
    }}

    var requiredReady = isEdge ? Boolean(live.netflix && live.streaming) : Boolean(live.streaming);
    var anyReady = Boolean(live.netflix || live.streaming);
    if (anyReady && !isFirefox) {{
      permGuideCard.className = "verified";
      document.getElementById("permGuideTitle").textContent = requiredReady
        ? "✅ 实测通过：篡改猴「允许运行用户脚本」权限已开启，推荐脚本已在当前浏览器真正运行生效！"
        : "✅ 篡改猴「允许运行用户脚本」权限已开启！（您还可以继续安装另一项推荐脚本）";
      if (requiredReady) {{
        document.getElementById("permGuideBody").innerHTML =
          '<div style="color:var(--text);">现在可直接打开视频网站体验右上角一键 HDR 胶囊了（<strong>若视频网页在装脚本前就已打开，请按一次 F5 刷新该网页</strong>）。</div>';
      }}
    }}
    if (fromRecheck) {{
      if (requiredReady) {{
        setStatus("🎉 检测成功！脚本已在当前浏览器真正运行生效，现在去打开或刷新视频网页即可使用！", "ok");
      }} else if (anyReady) {{
        setStatus("✅ 已检测到脚本运行权限正常！当前浏览器还差另一个推荐脚本未安装/启用。", "info");
      }} else {{
        setStatus(
          "⚠️ 实测脚本仍未运行！请确认：① 已在篡改猴详情页打开「允许运行用户脚本」（及右上角「开发者模式」）；② 篡改猴面板「已安装脚本」里的开关已打开。",
          "warn"
        );
      }}
    }}
  }}

  refreshLiveProbeState(false);
  setTimeout(function () {{
    var manualRecheck = false;
    try {{
      if (sessionStorage.getItem("nf4k_manual_recheck") === "1") {{
        sessionStorage.removeItem("nf4k_manual_recheck");
        manualRecheck = true;
      }}
    }} catch (_e) {{}}
    refreshLiveProbeState(manualRecheck);
  }}, 320);

  if (typeof MutationObserver === "function" && document.documentElement) {{
    new MutationObserver(function () {{
      refreshLiveProbeState(false);
    }}).observe(document.documentElement, {{
      attributes: true,
      attributeFilter: ["data-nf4k-netflix-active", "data-nf4k-streaming-active"]
    }});
  }}

  window.addEventListener("focus", function () {{
    try {{
      if (sessionStorage.getItem("nf4k_auto_recheck_on_focus") === "1") {{
        sessionStorage.removeItem("nf4k_auto_recheck_on_focus");
        sessionStorage.setItem("nf4k_manual_recheck", "1");
        window.location.reload();
      }}
    }} catch (_e) {{}}
  }});

  function copyExtSettingsUrl() {{
    navigator.clipboard.writeText(extManageUrl).then(function () {{
      setStatus(
        "✅ 已复制 " + extManageUrl + " ！请按 Ctrl+T 新建标签页，在地址栏 Ctrl+V 粘贴并回车，打开「允许运行用户脚本」（及右上角「开发者模式」）。",
        "ok"
      );
    }}).catch(function () {{
      setStatus("请手动选中并复制此地址到浏览器地址栏打开：" + extManageUrl, "info");
    }});
  }}

  function showHelpFor(fname) {{
    lastScript = fname;
    document.getElementById("helpDlLink").href = "/userscripts/" + encodeURIComponent(fname) + "?download=1";
    helpBox.style.display = "block";
    setStatus("检测到当前浏览器窗口未自动唤起 Tampermonkey，已自动为您关闭源码标签页，请按下方两步引导完成安装。", "warn");
  }}

  function copyScriptSource(fname) {{
    setStatus("正在读取本地脚本源码…", "info");
    fetch("/userscripts/" + encodeURIComponent(fname), {{ cache: "no-store" }})
      .then(function (r) {{
        if (!r.ok) throw new Error("HTTP " + r.status);
        return r.text();
      }})
      .then(function (txt) {{
        return navigator.clipboard.writeText(txt);
      }})
      .then(function () {{
        setStatus("✅ 已复制 " + fname + " 完整代码！请打开 Tampermonkey 面板点击「+ 新建脚本」，全选粘贴并按 Ctrl+S 保存即可。", "ok");
      }})
      .catch(function (err) {{
        setStatus("复制失败（" + err + "），请点击「下载 .user.js」后将文件拖入 Tampermonkey 面板。", "warn");
      }});
  }}

  function triggerInstall(fname) {{
    lastScript = fname;
    helpBox.style.display = "none";
    try {{ sessionStorage.setItem("nf4k_auto_recheck_on_focus", "1"); }} catch (_e0) {{}}
    var targetUrl = "/userscripts/" + encodeURIComponent(fname);
    setStatus("⏳ 正在唤起 Tampermonkey 安装 / 更新确认页…", "info");
    var popup = window.open(targetUrl, "_blank");
    if (!popup) {{
      window.location.href = targetUrl;
      return;
    }}
    var ticks = 0;
    var timer = setInterval(function () {{
      ticks++;
      if (popup.closed) {{
        clearInterval(timer);
        setStatus("✅ 已唤起 Tampermonkey！点完「安装 / 更新」后，切回本页会自动检测「允许运行用户脚本」是否已真正生效。", "ok");
        return;
      }}
      var href = "";
      var ctype = "";
      var childCount = -1;
      try {{
        href = String((popup.location && popup.location.href) || "");
        ctype = String((popup.document && popup.document.contentType) || "");
        childCount = (popup.document && popup.document.body) ? popup.document.body.children.length : -1;
      }} catch (crossOriginRedirect) {{
        clearInterval(timer);
        setStatus("✅ 已成功跳转至 Tampermonkey 安装页！点完「安装 / 更新」后切回本页，将自动检测脚本是否已真正运行生效。", "ok");
        return;
      }}
      if (ticks >= 3 && (href === "about:blank" || href === "")) {{
        clearInterval(timer);
        try {{ popup.close(); }} catch (_e) {{}}
        setStatus("✅ 已唤起 Tampermonkey！请在弹出的「安装用户脚本」标签页点击「安装 / 更新」。", "ok");
        return;
      }}
      if (ticks >= 4 && href.indexOf("/userscripts/") !== -1 && ctype.toLowerCase().indexOf("javascript") !== -1 && childCount >= 0 && childCount <= 2) {{
        clearInterval(timer);
        try {{ sessionStorage.removeItem("nf4k_auto_recheck_on_focus"); }} catch (_e1) {{}}
        try {{ popup.close(); }} catch (_e2) {{}}
        showHelpFor(fname);
        return;
      }}
      if (ticks >= 14) {{
        clearInterval(timer);
      }}
    }}, 260);
  }}

  document.addEventListener("click", function (ev) {{
    var t = ev.target && ev.target.closest ? ev.target.closest("button") : null;
    if (!t) return;
    if (t.id === "copyExtUrlBtn") {{
      copyExtSettingsUrl();
      return;
    }}
    if (t.id === "recheckLiveBtn") {{
      try {{ sessionStorage.setItem("nf4k_manual_recheck", "1"); }} catch (_e3) {{}}
      window.location.reload();
      return;
    }}
    var inst = t.getAttribute("data-install");
    if (inst) {{
      triggerInstall(inst);
      return;
    }}
    var cp = t.getAttribute("data-copy");
    if (cp) {{
      copyScriptSource(cp);
      return;
    }}
    if (t.id === "helpCopyBtn") {{
      copyScriptSource(lastScript);
    }}
  }});
}})();
</script>
</body>
</html>
"""
    return html_doc.encode("utf-8")


def open_userscript_installer_for_browser(
    browser_id: str = "edge",
    port: int = DEFAULT_HTTP_PORT,
) -> dict:
    """
    Opens the local Visual Userscript Installer Hub (`http://127.0.0.1:<port>/install?browser=<id>`)
    in ONLY the single user-selected browser (never opening multiple browsers simultaneously, and
    never cold-loading raw `.user.js` text).
    """
    disc = discover_userscript_browsers()
    installed = disc["installed"]
    req_id = (browser_id or "edge").strip().lower()

    chosen = None
    for b in installed:
        if b["id"] == req_id:
            chosen = b
            break
    if chosen is None and req_id != "default" and installed:
        chosen = installed[0]

    launched: list[dict] = []
    if chosen is not None and chosen.get("exe"):
        install_url = f"http://127.0.0.1:{port}/install?browser={chosen['id']}"
        try:
            subprocess.Popen(
                [chosen["exe"], install_url],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                close_fds=True,
                creationflags=DETACHED_PROCESS_FLAG | CREATE_NEW_PROCESS_GROUP_FLAG,
            )
            launched.append({**chosen, "urls": [install_url]})
        except Exception:
            pass

    if not launched:
        install_url = f"http://127.0.0.1:{port}/install"
        try:
            shell32.ShellExecuteW(None, "open", install_url, None, None, 1)
            launched.append(
                {
                    "id": "default",
                    "name": "系统默认浏览器",
                    "exe": "",
                    "scripts": list(SERVABLE_USERSCRIPTS),
                    "has_userscript_ext": True,
                    "urls": [install_url],
                }
            )
        except Exception:
            pass

    return {
        "ok": len(launched) > 0,
        "launched": launched,
        "installed": installed,
        "skipped_no_tampermonkey": disc["skipped_no_tampermonkey"],
    }


def open_userscript_install_tabs_detailed(
    port: int = DEFAULT_HTTP_PORT,
    browser_id: str = "edge",
) -> dict:
    return open_userscript_installer_for_browser(browser_id=browser_id, port=port)


def open_userscript_install_tabs(port: int = DEFAULT_HTTP_PORT, browser_id: str = "edge") -> bool:
    return bool(open_userscript_installer_for_browser(browser_id=browser_id, port=port).get("ok"))


class CompanionSystemTray:
    """
    Embedded pure-Win32 System Tray icon, popup menu, balloon notifier, and `Ctrl+Alt+H` hotkey listener.
    """

    def __init__(self, lease_mgr: HdrLeaseManager, desktop_watcher: DesktopMediaWatcher, http_port: int, stop_cb=None):
        self._lease_mgr = lease_mgr
        self._watcher = desktop_watcher
        self._http_port = int(http_port or DEFAULT_HTTP_PORT)
        self._stop_cb = stop_cb
        self._hwnd: int = 0
        self._icons: dict[str, int] = {}
        self._cur_mode_key: str = ""
        self._cur_tip: str = ""
        self._pending_balloons: list[tuple[str, str]] = []
        self._balloon_lock = threading.Lock()
        self._wm_taskbar_created: int = 0
        self._hotkey_registered: bool = False
        self._menu_open: bool = False
        self._wndproc_ref = WNDPROC(self._wnd_proc)
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._run_ui_loop, name="CompanionSystemTray", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        hwnd = self._hwnd
        if hwnd:
            try:
                user32.PostMessageW(wintypes.HWND(hwnd), WM_CLOSE, 0, 0)
            except Exception:
                pass

    def notify_balloon(self, title: str, body: str) -> None:
        hwnd = self._hwnd
        if not hwnd:
            return
        with self._balloon_lock:
            self._pending_balloons.append((title[:60], body[:240]))
        try:
            user32.PostMessageW(wintypes.HWND(hwnd), WM_TRAY_BALLOON, 0, 0)
        except Exception:
            pass

    def request_refresh(self) -> None:
        hwnd = self._hwnd
        if hwnd:
            try:
                user32.PostMessageW(wintypes.HWND(hwnd), WM_TRAY_REFRESH, 0, 0)
            except Exception:
                pass

    def _compute_visual_state(self) -> tuple[str, str]:
        targets, vdisp = query_ccd_hdr_targets_and_virtual_outputs()
        prim = _select_primary_display_target(targets)
        hdr_on = bool(prim and prim["hdr_enabled"])
        mon = prim["monitor_name"] if prim else "Display"
        gpu = _DAEMON_GPU_STATE_REF[0] or {}
        lease = self._lease_mgr.snapshot()
        has_warn = bool(gpu.get("gl_disabled") or vdisp.get("enabled_count", 0) > 0)

        if has_warn:
            key = "warn"
        elif hdr_on and lease["active"]:
            key = "hdr_lease"
        elif hdr_on:
            key = "hdr_manual"
        else:
            key = "sdr"

        auto_tag = "全自動HDR=開" if lease.get("auto_enable_hdr", False) else "一鍵HDR模式"
        mode_txt = "HDR10 (觀影租約·結束自動回SDR)" if (hdr_on and lease["active"]) else ("HDR10 (常駐)" if hdr_on else "原生 SDR")
        tip = f"Netflix & 流媒體 4K HDR 守護 {COMPANION_VERSION} ({auto_tag})\n{mon}: {mode_txt}\n雙擊托盤一鍵切換觀影 HDR"
        return key, tip[:127]

    def _apply_hotkey_pref(self) -> None:
        if not self._hwnd:
            return
        want = bool(self._lease_mgr.get_prefs().get("hotkey_enabled", True))
        if want and not self._hotkey_registered:
            if user32.RegisterHotKey(wintypes.HWND(self._hwnd), HOTKEY_ID_HDR_LEASE, MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, VK_H):
                self._hotkey_registered = True
        elif not want and self._hotkey_registered:
            user32.UnregisterHotKey(wintypes.HWND(self._hwnd), HOTKEY_ID_HDR_LEASE)
            self._hotkey_registered = False

    def _add_or_modify_icon(self, force_add: bool = False) -> None:
        if not self._hwnd:
            return
        key, tip = self._compute_visual_state()
        if not force_add and key == self._cur_mode_key and tip == self._cur_tip:
            return
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = wintypes.HWND(self._hwnd)
        nid.uID = 1
        nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        nid.uCallbackMessage = WM_TRAY_CALLBACK
        nid.hIcon = wintypes.HICON(self._icons.get(key) or self._icons["sdr"])
        nid.szTip = tip
        ok = shell32.Shell_NotifyIconW(NIM_ADD if force_add else NIM_MODIFY, ctypes.byref(nid))
        if not ok and not force_add:
            shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid))
        self._cur_mode_key = key
        self._cur_tip = tip

    def _toggle_lease_hdr_async(self) -> None:
        def _worker():
            targets, _ = query_ccd_hdr_targets_and_virtual_outputs(include_vdisp_setupapi=False)
            prim = _select_primary_display_target(targets)
            cur_hdr = bool(prim and prim["hdr_enabled"])
            if not cur_hdr:
                dstate = self._watcher.snapshot()
                bound_exe = ""
                if dstate.get("active_player_pid"):
                    ppid = int(dstate["active_player_pid"])
                    bound_exe = dstate.get("active_player_exe") or "desktop_player"
                    self._lease_mgr.acquire(
                        session_id=f"app:pid:{ppid}",
                        platform=bound_exe,
                        pid=ppid,
                    )
                elif dstate.get("active_client_pid"):
                    cpid = int(dstate["active_client_pid"])
                    bound_exe = dstate.get("active_client_exe") or "desktop_client"
                    self._lease_mgr.acquire(
                        session_id=f"app:pid:{cpid}",
                        platform=bound_exe,
                        pid=cpid,
                    )
                else:
                    self._lease_mgr.acquire(session_id="manual_tray", platform="manual_tray", pre_watch=True)
                res = set_windows_hdr_state(enable=True)
                if (
                    res.get("ok")
                    and bound_exe
                    and self._lease_mgr.get_prefs().get("desktop_notify_hdr", True)
                ):
                    app_lbl = _DESKTOP_CLIENT_LABELS.get(bound_exe.lower(), bound_exe)
                    self.notify_balloon(
                        f"⚡ 已為 {app_lbl} 開啟觀影 HDR10",
                        "已綁定此桌面端視窗，關閉播放視窗後將自動還原原生 SDR 桌面。",
                    )
            else:
                self._lease_mgr.clear_all()
                set_windows_hdr_state(enable=False)
            self.request_refresh()

        threading.Thread(target=_worker, daemon=True).start()

    def _toggle_manual_hdr_async(self) -> None:
        def _worker():
            self._lease_mgr.clear_all()
            set_windows_hdr_state(toggle=True)
            self.request_refresh()

        threading.Thread(target=_worker, daemon=True).start()

    def _run_ctl_subcommand_async(self, args_list: list[str], show_doctor_box: bool = False) -> None:
        def _worker():
            script_dir = os.path.dirname(os.path.abspath(__file__))
            ctl_py = os.path.join(script_dir, "netflix_4k_ctl.py")
            py_exe = sys.executable
            if py_exe.lower().endswith("pythonw.exe"):
                cand_py = os.path.join(os.path.dirname(py_exe), "python.exe")
                if os.path.isfile(cand_py):
                    py_exe = cand_py
            try:
                res = subprocess.run(
                    [py_exe, "-B", ctl_py, *args_list],
                    cwd=script_dir,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    creationflags=0x08000000,  # CREATE_NO_WINDOW
                )
                if show_doctor_box:
                    out_txt = (res.stdout or res.stderr or "體檢執行完成").strip()
                    user32.MessageBoxW(
                        None,
                        out_txt[:3500],
                        f"Netflix & 流媒體 4K HDR 深度體檢 ({COMPANION_VERSION})",
                        0x00000040,  # MB_ICONINFORMATION
                    )
            except Exception:
                pass
            self.request_refresh()

        threading.Thread(target=_worker, daemon=True).start()

    def _show_context_menu(self) -> None:
        if self._menu_open or not self._hwnd:
            return
        self._menu_open = True
        cmd = 0
        hmenu = user32.CreatePopupMenu()
        if not hmenu:
            self._menu_open = False
            return
        try:
            targets, vdisp = query_ccd_hdr_targets_and_virtual_outputs()
            prim = _select_primary_display_target(targets)
            hdr_on = bool(prim and prim["hdr_enabled"])
            mon = prim["monitor_name"] if prim else "未檢測到顯示器"
            lease = self._lease_mgr.snapshot()
            dstate = self._watcher.snapshot()
            prefs = self._lease_mgr.get_prefs()

            hdr_desc = "HDR10 (觀影租約·結束自動回SDR)" if (hdr_on and lease["active"]) else ("HDR10 (常駐)" if hdr_on else "原生 SDR")
            user32.AppendMenuW(hmenu, MF_STRING | MF_GRAYED, 0, f"📺 {mon} · {hdr_desc}")
            user32.AppendMenuW(
                hmenu,
                MF_STRING | MF_GRAYED,
                0,
                f"🛡️ Edge 網頁渲染補丁: {_DAEMON_PATCHED_COUNT_REF[0]} 個在線 (擴充進程已靜默過濾)",
            )
            if dstate.get("active_player_exe"):
                p_lbl = _DESKTOP_CLIENT_LABELS.get(dstate["active_player_exe"].lower(), dstate["active_player_exe"])
                user32.AppendMenuW(
                    hmenu,
                    MF_STRING | MF_GRAYED,
                    0,
                    f"🎞️ 桌面播放: {p_lbl} ({dstate['hdr_format']})",
                )
            elif dstate.get("active_client_exe"):
                c_lbl = _DESKTOP_CLIENT_LABELS.get(dstate["active_client_exe"].lower(), dstate["active_client_exe"])
                user32.AppendMenuW(
                    hmenu,
                    MF_STRING | MF_GRAYED,
                    0,
                    f"🎞️ 桌面客戶端在線: {c_lbl} (雙擊托盤可綁定觀影 HDR·關視窗自動回 SDR)",
                )
            user32.AppendMenuW(hmenu, MF_SEPARATOR, 0, None)

            if not hdr_on:
                user32.AppendMenuW(hmenu, MF_STRING, IDM_TOGGLE_LEASE_HDR, "⚡ 開啟觀影 HDR10 (結束自動還原 SDR)  [雙擊 / Ctrl+Alt+H]")
            else:
                user32.AppendMenuW(hmenu, MF_STRING, IDM_TOGGLE_LEASE_HDR, "⚡ 立即切回原生 SDR 桌面  [雙擊 / Ctrl+Alt+H]")
            user32.AppendMenuW(hmenu, MF_STRING, IDM_TOGGLE_MANUAL_HDR, "🔒 手動常駐切換 HDR10 / SDR (不綁定自動還原)")
            user32.AppendMenuW(
                hmenu,
                MF_STRING | (MF_CHECKED if prefs.get("auto_enable_hdr", False) else 0),
                IDM_PREF_AUTO_ENABLE,
                "🤖 可選：看 HDR 片全自動開啟 HDR (預設關閉·提供一鍵按鈕防閃黑)",
            )
            user32.AppendMenuW(
                hmenu,
                MF_STRING | (MF_CHECKED if prefs.get("auto_restore_sdr", True) else 0),
                IDM_PREF_AUTO_RESTORE,
                "觀影結束自動還原原生 SDR 桌面",
            )
            user32.AppendMenuW(
                hmenu,
                MF_STRING | (MF_CHECKED if prefs.get("hotkey_enabled", True) else 0),
                IDM_PREF_HOTKEY,
                "啟用全局熱鍵 Ctrl+Alt+H 切換觀影 HDR",
            )
            user32.AppendMenuW(hmenu, MF_SEPARATOR, 0, None)

            v_en = int(vdisp.get("enabled_count", 0))
            user32.AppendMenuW(
                hmenu,
                MF_STRING | (MF_CHECKED if v_en == 0 else 0),
                IDM_NETFLIX_MODE,
                "🎬 切換至：Netflix 4K 觀影模式 (停用虛擬顯卡)",
            )
            user32.AppendMenuW(
                hmenu,
                MF_STRING | (MF_CHECKED if v_en > 0 else 0),
                IDM_REMOTE_MODE,
                "🖥️ 切換至：虛擬顯示器 / 模擬器模式",
            )
            user32.AppendMenuW(hmenu, MF_SEPARATOR, 0, None)

            hsub_us = user32.CreatePopupMenu()
            installed_browsers = discover_userscript_browsers().get("installed", [])
            if hsub_us and installed_browsers:
                for b in installed_browsers:
                    bid = b.get("id", "")
                    if bid in _TRAY_BROWSER_ID_ORDER:
                        b_idx = _TRAY_BROWSER_ID_ORDER.index(bid)
                        role_short = "Netflix 4K + 跨平台 HDR 雙腳本 [推薦]" if bid == "edge" else "跨平台 HDR 助手"
                        user32.AppendMenuW(
                            hsub_us,
                            MF_STRING,
                            IDM_INSTALL_BROWSER_BASE + b_idx,
                            f"{b.get('name', bid)}  ({role_short})",
                        )
                if not user32.AppendMenuW(
                    hmenu,
                    MF_STRING | MF_POPUP,
                    int(hsub_us),
                    "🌐 安裝 / 更新瀏覽器油猴腳本 (自選單個瀏覽器)",
                ):
                    user32.DestroyMenu(hsub_us)
                    user32.AppendMenuW(hmenu, MF_STRING, IDM_INSTALL_USERSCRIPTS, "🌐 安裝 / 更新 Edge 油猴腳本")
            else:
                if hsub_us:
                    user32.DestroyMenu(hsub_us)
                user32.AppendMenuW(hmenu, MF_STRING, IDM_INSTALL_USERSCRIPTS, "🌐 安裝 / 更新 Edge 油猴腳本")
            user32.AppendMenuW(hmenu, MF_STRING, IDM_RESTART_EDGE, "🚀 滿血重啟 Netflix / Edge (恢復硬體加速)")
            user32.AppendMenuW(hmenu, MF_STRING, IDM_RUN_DOCTOR, "🩺 執行 8 層全棧深度體檢 (--doctor)")
            user32.AppendMenuW(hmenu, MF_STRING, IDM_OPEN_CONTROL_CENTER, "🎛️ 打開控制中心交互面板")
            user32.AppendMenuW(hmenu, MF_STRING, IDM_OPEN_PROJECT_DIR, "📂 打開專案資料夾")
            user32.AppendMenuW(hmenu, MF_SEPARATOR, 0, None)
            user32.AppendMenuW(hmenu, MF_STRING, IDM_QUIT_DAEMON, "❌ 退出後台守護進程")

            pt = POINT()
            user32.GetCursorPos(ctypes.byref(pt))
            user32.SetForegroundWindow(wintypes.HWND(self._hwnd))
            cmd = int(
                user32.TrackPopupMenu(
                    hmenu,
                    TPM_RIGHTBUTTON | TPM_BOTTOMALIGN | TPM_RETURNCMD,
                    pt.x,
                    pt.y,
                    0,
                    wintypes.HWND(self._hwnd),
                    None,
                )
                or 0
            )
            user32.PostMessageW(wintypes.HWND(self._hwnd), 0, 0, 0)
        finally:
            try:
                user32.DestroyMenu(hmenu)
            finally:
                self._menu_open = False
        if cmd:
            self._dispatch_menu_cmd(cmd)

    def _dispatch_menu_cmd(self, cmd: int) -> None:
        script_dir = os.path.dirname(os.path.abspath(__file__))
        if cmd == IDM_TOGGLE_LEASE_HDR:
            self._toggle_lease_hdr_async()
        elif cmd == IDM_TOGGLE_MANUAL_HDR:
            self._toggle_manual_hdr_async()
        elif cmd == IDM_PREF_AUTO_ENABLE:
            cur = bool(self._lease_mgr.get_prefs().get("auto_enable_hdr", False))
            self._lease_mgr.update_pref("auto_enable_hdr", not cur)
            self.request_refresh()
        elif cmd == IDM_PREF_AUTO_RESTORE:
            cur = bool(self._lease_mgr.get_prefs().get("auto_restore_sdr", True))
            self._lease_mgr.update_pref("auto_restore_sdr", not cur)
        elif cmd == IDM_PREF_HOTKEY:
            cur = bool(self._lease_mgr.get_prefs().get("hotkey_enabled", True))
            self._lease_mgr.update_pref("hotkey_enabled", not cur)
            self._apply_hotkey_pref()
        elif cmd == IDM_NETFLIX_MODE:
            self._run_ctl_subcommand_async(["--netflix-mode"])
        elif cmd == IDM_REMOTE_MODE:
            self._run_ctl_subcommand_async(["--remote-mode"])
        elif cmd == IDM_INSTALL_USERSCRIPTS:
            open_userscript_installer_for_browser("edge", self._http_port)
        elif IDM_INSTALL_BROWSER_BASE <= cmd < IDM_INSTALL_BROWSER_BASE + len(_TRAY_BROWSER_ID_ORDER):
            sel_bid = _TRAY_BROWSER_ID_ORDER[cmd - IDM_INSTALL_BROWSER_BASE]
            open_userscript_installer_for_browser(sel_bid, self._http_port)
        elif cmd == IDM_RESTART_EDGE:
            threading.Thread(target=lambda: restart_edge_with_gpu_recovery(prefer_pwa=True), daemon=True).start()
        elif cmd == IDM_RUN_DOCTOR:
            self._run_ctl_subcommand_async(["--doctor"], show_doctor_box=True)
        elif cmd == IDM_OPEN_CONTROL_CENTER:
            cmd_file = os.path.join(script_dir, "Netflix_4K_控制中心.cmd")
            if os.path.isfile(cmd_file):
                shell32.ShellExecuteW(None, "open", cmd_file, None, script_dir, 1)
        elif cmd == IDM_OPEN_PROJECT_DIR:
            shell32.ShellExecuteW(None, "open", script_dir, None, None, 1)
        elif cmd == IDM_QUIT_DAEMON:
            user32.PostMessageW(wintypes.HWND(self._hwnd), WM_CLOSE, 0, 0)
            if self._stop_cb is not None:
                self._stop_cb()

    def _flush_pending_balloons(self) -> None:
        if not self._hwnd:
            return
        with self._balloon_lock:
            items = list(self._pending_balloons)
            self._pending_balloons.clear()
        for title, body in items[-1:]:
            nid = NOTIFYICONDATAW()
            nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
            nid.hWnd = wintypes.HWND(self._hwnd)
            nid.uID = 1
            nid.uFlags = NIF_INFO
            nid.szInfoTitle = title
            nid.szInfo = body
            nid.dwInfoFlags = NIIF_INFO
            shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid))

    def _wnd_proc(self, hwnd, msg, wparam, lparam) -> int:
        if msg == WM_TRAY_CALLBACK:
            ev = int(lparam) & 0xFFFF
            if ev == WM_LBUTTONDBLCLK:
                self._toggle_lease_hdr_async()
                return 0
            if ev in (WM_RBUTTONUP, WM_LBUTTONUP):
                self._show_context_menu()
                return 0
            if ev == NIN_BALLOONUSERCLICK:
                self._toggle_lease_hdr_async()
                return 0
        elif msg == WM_HOTKEY and int(wparam) == HOTKEY_ID_HDR_LEASE:
            self._toggle_lease_hdr_async()
            return 0
        elif msg == WM_TRAY_REFRESH:
            self._apply_hotkey_pref()
            self._add_or_modify_icon(force_add=False)
            return 0
        elif msg == WM_TRAY_BALLOON:
            self._flush_pending_balloons()
            return 0
        elif self._wm_taskbar_created and msg == self._wm_taskbar_created:
            self._add_or_modify_icon(force_add=True)
            return 0
        elif msg == WM_CLOSE:
            if self._hotkey_registered:
                user32.UnregisterHotKey(wintypes.HWND(hwnd), HOTKEY_ID_HDR_LEASE)
                self._hotkey_registered = False
            nid = NOTIFYICONDATAW()
            nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
            nid.hWnd = wintypes.HWND(hwnd)
            nid.uID = 1
            shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))
            user32.DestroyWindow(wintypes.HWND(hwnd))
            return 0
        elif msg == WM_DESTROY:
            self._hwnd = 0
            user32.PostQuitMessage(0)
            return 0
        return int(user32.DefWindowProcW(hwnd, msg, wparam, lparam))

    def _run_ui_loop(self) -> None:
        hinst = kernel32.GetModuleHandleW(None)
        cls_name = f"Netflix4KCompanionTrayWnd_{os.getpid()}"
        cls_registered = False
        try:
            self._icons["sdr"] = _create_badge_hicon((20, 118, 178), "4K")
            self._icons["hdr_lease"] = _create_badge_hicon((204, 122, 16), "HD", accent_dot_rgb=(64, 232, 128))
            self._icons["hdr_manual"] = _create_badge_hicon((112, 68, 196), "HD")
            self._icons["warn"] = _create_badge_hicon((64, 82, 104), "4K", accent_dot_rgb=(242, 64, 64))

            self._wm_taskbar_created = int(user32.RegisterWindowMessageW("TaskbarCreated") or 0)

            wc = WNDCLASSW()
            wc.lpfnWndProc = self._wndproc_ref
            wc.hInstance = wintypes.HINSTANCE(hinst)
            wc.lpszClassName = cls_name
            if user32.RegisterClassW(ctypes.byref(wc)):
                cls_registered = True

            hwnd = user32.CreateWindowExW(
                0,
                cls_name,
                "Netflix4KCompanionTray",
                0,
                0,
                0,
                0,
                0,
                None,
                None,
                wintypes.HINSTANCE(hinst),
                None,
            )
            if not hwnd:
                return
            self._hwnd = int(hwnd)
            self._add_or_modify_icon(force_add=True)
            self._apply_hotkey_pref()

            msg = MSG()
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        except Exception as exc:
            print(f"[WARN] System tray thread exited cleanly: {exc}")
        finally:
            if self._hwnd:
                if self._hotkey_registered:
                    try:
                        user32.UnregisterHotKey(wintypes.HWND(self._hwnd), HOTKEY_ID_HDR_LEASE)
                    except Exception:
                        pass
                    self._hotkey_registered = False
                try:
                    nid = NOTIFYICONDATAW()
                    nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
                    nid.hWnd = wintypes.HWND(self._hwnd)
                    nid.uID = 1
                    shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))
                except Exception:
                    pass
                try:
                    user32.DestroyWindow(wintypes.HWND(self._hwnd))
                except Exception:
                    pass
                self._hwnd = 0
            for hic in self._icons.values():
                if hic:
                    try:
                        user32.DestroyIcon(wintypes.HICON(hic))
                    except Exception:
                        pass
            self._icons.clear()
            if cls_registered:
                try:
                    user32.UnregisterClassW(cls_name, wintypes.HINSTANCE(hinst))
                except Exception:
                    pass


class CompanionLoopbackHttpHandler(BaseHTTPRequestHandler):
    """
    5-Layer Anti-CSRF + Chromium Private Network Access (PNA) Loopback Control Handler (`#147` §2.2, `#179` §2.2):
      1. Strict `127.0.0.1` client check
      2. Strict `Host == 127.0.0.1:<port>` check (blocks DNS rebinding)
      3. Strict `Origin == https://www.netflix.com` allowlist
      4. Mandatory `X-Netflix-4K-Companion: v3` custom header on GET/POST (forces CORS+PNA preflight)
      5. `OPTIONS` preflight echoes `Access-Control-Allow-Private-Network: true` (`Max-Age: 7200`)
      6. `timeout = 5.0` per-connection socket timeout prevents half-open thread leaks over unlimited uptime
    """

    server_version = f"Netflix4KCompanion/{COMPANION_VERSION}"
    timeout = 10.0

    def handle(self) -> None:
        try:
            super().handle()
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError, ConnectionError, TimeoutError, OSError):
            pass

    def log_message(self, format: str, *args) -> None:
        return

    @staticmethod
    def _clean_request_path(raw_path: str) -> str:
        target = (raw_path or "").split("?", 1)[0].split("#", 1)[0]
        if not target.startswith("/") or any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in target):
            return ""
        return target

    def _send_json(self, status_code: int, obj: dict, include_cors: bool = False, cors_origin: str = "") -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        allow_orig = cors_origin if (cors_origin and is_allowed_streaming_origin(cors_origin)) else ALLOWED_NETFLIX_ORIGIN
        try:
            self.send_response(status_code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            if self.close_connection:
                self.send_header("Connection", "close")
            if include_cors:
                self.send_header("Access-Control-Allow-Origin", allow_orig)
                self.send_header("Vary", "Origin")
                self.send_header("Access-Control-Allow-Private-Network", "true")
            self.end_headers()
            self.wfile.write(body)
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError, ConnectionError, TimeoutError, OSError):
            pass

    def _validate_security_gates(self, require_custom_header: bool = True) -> str | None:
        if self.client_address[0] != "127.0.0.1":
            self._send_json(403, {"ok": False, "error": "non_loopback_client"})
            return None
        expected_host = f"127.0.0.1:{self.server.server_address[1]}"
        host_hdr = (self.headers.get("Host") or "").strip().lower()
        if host_hdr != expected_host:
            self._send_json(403, {"ok": False, "error": "invalid_host"})
            return None
        origin_hdr = (self.headers.get("Origin") or "").strip()
        if not is_allowed_streaming_origin(origin_hdr):
            self._send_json(403, {"ok": False, "error": "invalid_origin"})
            return None
        if require_custom_header:
            comp_hdr = (
                self.headers.get("X-Netflix-4K-Companion")
                or self.headers.get("X-Streaming-HDR-Companion")
                or ""
            ).strip()
            if comp_hdr not in ACCEPTED_COMPANION_HEADERS:
                self._send_json(403, {"ok": False, "error": "missing_companion_header"}, include_cors=True, cors_origin=origin_hdr)
                return None
        return origin_hdr

    def do_OPTIONS(self) -> None:
        path_clean = self._clean_request_path(self.path)
        if path_clean == "/userscripts" or path_clean.startswith("/userscripts/"):
            if self.client_address[0] != "127.0.0.1":
                self._send_json(403, {"ok": False, "error": "non_loopback_client"})
                return
            expected_host = f"127.0.0.1:{self.server.server_address[1]}"
            host_hdr = (self.headers.get("Host") or "").strip().lower()
            if host_hdr != expected_host:
                self._send_json(403, {"ok": False, "error": "invalid_host"})
                return
            origin_hdr = (self.headers.get("Origin") or "").strip()
            if not is_allowed_extension_origin(origin_hdr):
                self._send_json(403, {"ok": False, "error": "cross_origin_userscript_blocked"})
                return
            try:
                self.send_response(204)
                self.send_header("Access-Control-Allow-Origin", origin_hdr)
                self.send_header("Vary", "Origin")
                self.send_header("Access-Control-Allow-Methods", "GET, HEAD, OPTIONS")
                self.send_header(
                    "Access-Control-Allow-Headers",
                    "Content-Type, If-Modified-Since, Cache-Control, Pragma, X-Netflix-4K-Companion, X-Streaming-HDR-Companion",
                )
                self.send_header("Access-Control-Max-Age", "7200")
                self.send_header("Access-Control-Allow-Private-Network", "true")
                self.send_header("Content-Length", "0")
                self.end_headers()
            except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError, ConnectionError, TimeoutError, OSError):
                pass
            return

        origin_hdr = self._validate_security_gates(require_custom_header=False)
        if not origin_hdr:
            return
        try:
            self.send_response(204)
            self.send_header("Access-Control-Allow-Origin", origin_hdr)
            self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header(
                "Access-Control-Allow-Headers",
                "Content-Type, X-Netflix-4K-Companion, X-Streaming-HDR-Companion",
            )
            self.send_header("Access-Control-Max-Age", "7200")
            self.send_header("Access-Control-Allow-Private-Network", "true")
            self.send_header("Content-Length", "0")
            self.end_headers()
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError, ConnectionError, TimeoutError, OSError):
            pass

    def _try_serve_local_installer_hub(self, path_clean: str, head_only: bool = False) -> bool:
        if path_clean != "/install":
            return False
        if self.client_address[0] != "127.0.0.1":
            self._send_json(403, {"ok": False, "error": "non_loopback_client"})
            return True
        port = int(self.server.server_address[1])
        expected_host = f"127.0.0.1:{port}"
        host_hdr = (self.headers.get("Host") or "").strip().lower()
        if host_hdr != expected_host:
            self._send_json(403, {"ok": False, "error": "invalid_host"})
            return True
        origin_hdr = (self.headers.get("Origin") or "").strip()
        if origin_hdr and origin_hdr.lower() != f"http://{expected_host}" and not is_allowed_extension_origin(origin_hdr):
            self._send_json(403, {"ok": False, "error": "cross_origin_installer_blocked"})
            return True
        target_browser = ""
        raw_q = (self.path or "").split("?", 1)
        if len(raw_q) > 1:
            m_b = re.search(r"(?:^|&)browser=([a-zA-Z0-9_\-]{1,16})", raw_q[1])
            if m_b:
                target_browser = m_b.group(1).lower()
        html_bytes = build_userscript_installer_html(port=port, target_browser=target_browser)
        csp = (
            "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline' 'unsafe-eval' blob:; "
            f"connect-src 'self' http://{expected_host}; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
        )
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html_bytes)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", csp)
            self.end_headers()
            if not head_only:
                self.wfile.write(html_bytes)
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError, ConnectionError, TimeoutError, OSError):
            pass
        return True

    def _try_serve_top_level_userscript(self, path_clean: str, head_only: bool = False) -> bool:
        if path_clean != "/userscripts" and not path_clean.startswith("/userscripts/"):
            return False
        if self.client_address[0] != "127.0.0.1":
            self._send_json(403, {"ok": False, "error": "non_loopback_client"})
            return True
        expected_host = f"127.0.0.1:{self.server.server_address[1]}"
        host_hdr = (self.headers.get("Host") or "").strip().lower()
        if host_hdr != expected_host:
            self._send_json(403, {"ok": False, "error": "invalid_host"})
            return True
        fname = path_clean[len("/userscripts/") :] if path_clean.startswith("/userscripts/") else ""
        if (
            not fname
            or "/" in fname
            or "\\" in fname
            or ".." in fname
            or "%" in fname
            or fname not in SERVABLE_USERSCRIPTS
        ):
            self._send_json(404, {"ok": False, "error": "unknown_userscript"})
            return True
        # Only serve on direct browser navigation / local /install fetch / Tampermonkey internal fetch (no untrusted cross-site Origin)
        origin_hdr = (self.headers.get("Origin") or "").strip()
        is_self_loopback_origin = origin_hdr.lower() == f"http://{expected_host}"
        if origin_hdr and not is_self_loopback_origin and not is_allowed_extension_origin(origin_hdr):
            self._send_json(403, {"ok": False, "error": "cross_origin_userscript_blocked"})
            return True
        base_dir = os.path.dirname(os.path.abspath(__file__))
        fpath = os.path.abspath(os.path.join(base_dir, fname))
        if os.path.normcase(os.path.dirname(fpath)) != os.path.normcase(base_dir) or not os.path.isfile(fpath):
            self._send_json(404, {"ok": False, "error": "userscript_missing_on_disk"})
            return True
        raw_query = (self.path or "").split("?", 1)[1] if "?" in (self.path or "") else ""
        as_download = bool(re.search(r"(?:^|&)download=1(?:&|$)", raw_query))
        try:
            with open(fpath, "rb") as fh:
                raw_js = fh.read()
            self.send_response(200)
            if as_download:
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Disposition", f'attachment; filename="{fname}"')
            else:
                self.send_header("Content-Type", "text/javascript; charset=utf-8")
            self.send_header("Content-Length", str(len(raw_js)))
            self.send_header("Cache-Control", "no-store")
            if origin_hdr and not is_self_loopback_origin:
                self.send_header("Access-Control-Allow-Origin", origin_hdr)
                self.send_header("Vary", "Origin")
                self.send_header("Access-Control-Allow-Private-Network", "true")
            self.end_headers()
            if not head_only:
                self.wfile.write(raw_js)
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError, ConnectionError, TimeoutError, OSError):
            pass
        return True

    def do_HEAD(self) -> None:
        path_clean = self._clean_request_path(self.path)
        if not path_clean:
            self.close_connection = True
            self._send_json(400, {"ok": False, "error": "invalid_path"})
            return
        if self._try_serve_local_installer_hub(path_clean, head_only=True):
            return
        if self._try_serve_top_level_userscript(path_clean, head_only=True):
            return
        self._send_json(405, {"ok": False, "error": "method_not_allowed"})

    def _read_bounded_request_body(self, max_bytes: int = 2048) -> tuple[bytes | None, str | None]:
        te_hdr = (self.headers.get("Transfer-Encoding") or "").strip().lower()
        if te_hdr:
            if te_hdr != "chunked":
                self.close_connection = True
                return None, "unsupported_transfer_encoding"
            out = bytearray()
            while True:
                line = self.rfile.readline(128)
                if not line or not line.endswith(b"\n"):
                    self.close_connection = True
                    return None, "invalid_chunked_encoding"
                size_token = line.split(b";", 1)[0].strip()
                if not size_token:
                    self.close_connection = True
                    return None, "invalid_chunked_encoding"
                try:
                    chunk_sz = int(size_token, 16)
                except ValueError:
                    self.close_connection = True
                    return None, "invalid_chunked_encoding"
                if chunk_sz < 0:
                    self.close_connection = True
                    return None, "invalid_chunked_encoding"
                if chunk_sz == 0:
                    # Consume trailing CRLF (or trailer headers up to blank line)
                    for _ in range(16):
                        tr = self.rfile.readline(256)
                        if not tr or tr in (b"\r\n", b"\n"):
                            break
                    return (bytes(out) if out else b"{}"), None
                if len(out) + chunk_sz > max_bytes:
                    self.close_connection = True
                    return None, "invalid_body_length"
                rem = chunk_sz
                while rem > 0:
                    part = self.rfile.read(rem)
                    if not part:
                        self.close_connection = True
                        return None, "incomplete_body"
                    out.extend(part)
                    rem -= len(part)
                crlf = self.rfile.read(2)
                if crlf != b"\r\n":
                    self.close_connection = True
                    return None, "invalid_chunked_encoding"

        raw_cl = self.headers.get("Content-Length")
        if raw_cl is None or not raw_cl.strip():
            return b"{}", None
        try:
            content_len = int(raw_cl.strip())
        except ValueError:
            self.close_connection = True
            return None, "invalid_body_length"
        if content_len < 0 or content_len > max_bytes:
            self.close_connection = True
            # Drain small excess payloads (<= 64 KB) so Windows Winsock sends clean FIN instead of RST
            if max_bytes < content_len <= 65536:
                rem_drain = content_len
                try:
                    while rem_drain > 0:
                        dropped = self.rfile.read(min(4096, rem_drain))
                        if not dropped:
                            break
                        rem_drain -= len(dropped)
                except (ConnectionError, TimeoutError, OSError):
                    pass
            return None, "invalid_body_length"
        if content_len == 0:
            return b"{}", None

        buf = bytearray()
        rem = content_len
        while rem > 0:
            chunk = self.rfile.read(rem)
            if not chunk:
                self.close_connection = True
                return None, "incomplete_body"
            buf.extend(chunk)
            rem -= len(chunk)
        return bytes(buf), None

    def do_GET(self) -> None:
        path_clean = self._clean_request_path(self.path)
        if not path_clean:
            self.close_connection = True
            self._send_json(400, {"ok": False, "error": "invalid_path"})
            return
        if self._try_serve_local_installer_hub(path_clean):
            return
        if self._try_serve_top_level_userscript(path_clean):
            return
        origin_hdr = self._validate_security_gates(require_custom_header=True)
        if not origin_hdr:
            return
        if path_clean != "/status":
            self._send_json(404, {"ok": False, "error": "not_found"}, include_cors=True, cors_origin=origin_hdr)
            return
        payload = build_companion_http_status_payload(patched_renderers=_DAEMON_PATCHED_COUNT_REF[0])
        self._send_json(200, payload, include_cors=True, cors_origin=origin_hdr)

    def do_POST(self) -> None:
        path_clean = self._clean_request_path(self.path)
        origin_hdr = self._validate_security_gates(require_custom_header=True)
        if not origin_hdr:
            return
        if path_clean not in ("/hdr", "/hdr/toggle", "/hdr/lease", "/prefs", "/restart-edge"):
            self._send_json(404, {"ok": False, "error": "not_found"}, include_cors=True, cors_origin=origin_hdr)
            return
        raw_body, body_err = self._read_bounded_request_body(max_bytes=2048)
        if body_err is not None or raw_body is None:
            self._send_json(400, {"ok": False, "error": body_err or "invalid_body_length"}, include_cors=True, cors_origin=origin_hdr)
            return
        try:
            req_json = json.loads(raw_body.decode("utf-8")) if raw_body else {}
        except Exception:
            self._send_json(400, {"ok": False, "error": "invalid_json"}, include_cors=True, cors_origin=origin_hdr)
            return
        if not isinstance(req_json, dict):
            self._send_json(400, {"ok": False, "error": "invalid_json_object"}, include_cors=True, cors_origin=origin_hdr)
            return

        lease_mgr: HdrLeaseManager = getattr(self.server, "lease_mgr", _GLOBAL_HDR_LEASE_MGR)
        hdr_setter = getattr(self.server, "hdr_setter", set_windows_hdr_state)

        if path_clean == "/prefs":
            src_prefs = req_json.get("prefs") if isinstance(req_json.get("prefs"), dict) else req_json
            updates: dict[str, bool] = {}
            for pk, pv in src_prefs.items():
                if pk in _COMPANION_PREF_KEYS:
                    if not isinstance(pv, bool):
                        self._send_json(
                            400,
                            {"ok": False, "error": "pref_must_be_boolean", "key": pk},
                            include_cors=True,
                            cors_origin=origin_hdr,
                        )
                        return
                    updates[pk] = pv
            for pk, pv in updates.items():
                lease_mgr.update_pref(pk, pv)
            tray_ref = getattr(self.server, "tray_ui", _DAEMON_TRAY_REF[0])
            if tray_ref is not None and updates:
                try:
                    tray_ref.request_refresh()
                except Exception:
                    pass
            self._send_json(
                200,
                {"ok": True, "prefs": lease_mgr.get_prefs(), "hdr_lease": lease_mgr.snapshot()},
                include_cors=True,
                cors_origin=origin_hdr,
            )
            return

        if path_clean == "/hdr/lease":
            action = str(req_json.get("action") or "heartbeat").strip().lower()
            sid = str(req_json.get("session_id") or f"web:{origin_hdr}").strip()
            plat = str(req_json.get("platform") or origin_hdr).strip()
            if action == "acquire":
                snap = lease_mgr.acquire(sid, platform=plat, pre_watch=bool(req_json.get("pre_watch", False)))
            elif action == "release":
                snap = lease_mgr.release(sid, reason=str(req_json.get("reason") or "web_release"))
            elif action == "sdr_override":
                snap = lease_mgr.sdr_override(sid, platform=plat)
            elif action == "clear":
                snap = lease_mgr.clear_all()
            else:
                snap = lease_mgr.heartbeat(
                    sid,
                    platform=plat,
                    content_range=str(req_json.get("content_range") or "hdr"),
                    active=bool(req_json.get("active", True)),
                )
            self._send_json(200, {"ok": True, "hdr_lease": snap}, include_cors=True, cors_origin=origin_hdr)
            return

        if path_clean == "/restart-edge":
            ret_url = req_json.get("return_url") or req_json.get("url")
            prefer_pwa = bool(req_json.get("prefer_pwa", True))
            dry_run = bool(req_json.get("dry_run", False))
            res_restart = restart_edge_with_gpu_recovery(
                return_url=ret_url if isinstance(ret_url, str) else None,
                prefer_pwa=prefer_pwa,
                dry_run=dry_run,
            )
            self._send_json(200 if res_restart.get("ok") else 500, res_restart, include_cors=True, cors_origin=origin_hdr)
            return

        do_toggle = path_clean == "/hdr/toggle" or bool(req_json.get("toggle"))
        want_enable = req_json.get("enable") if "enable" in req_json else None
        if want_enable is not None and not isinstance(want_enable, bool):
            self._send_json(400, {"ok": False, "error": "enable_must_be_boolean"}, include_cors=True, cors_origin=origin_hdr)
            return
        if not do_toggle and want_enable is None:
            do_toggle = True

        res = hdr_setter(enable=want_enable, toggle=do_toggle and want_enable is None)
        sid = str(req_json.get("session_id") or f"web:{origin_hdr}").strip()
        plat = str(req_json.get("platform") or origin_hdr).strip()
        if res.get("ok"):
            if res.get("hdr_enabled") and req_json.get("acquire_lease"):
                lease_mgr.acquire(sid, platform=plat, pre_watch=bool(req_json.get("pre_watch", False)))
            elif not res.get("hdr_enabled") or req_json.get("release_lease"):
                lease_mgr.clear_all()
        res["hdr_lease"] = lease_mgr.snapshot()
        self._send_json(200, res, include_cors=True, cors_origin=origin_hdr)


class BoundedLoopbackHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    block_on_close = False
    request_queue_size = 64

    def __init__(self, server_address, RequestHandlerClass):
        super().__init__(server_address, RequestHandlerClass)
        self._conn_sem = threading.BoundedSemaphore(16)

    def handle_error(self, request, client_address) -> None:
        exc = sys.exc_info()[1]
        if isinstance(exc, (ConnectionAbortedError, ConnectionResetError, BrokenPipeError, ConnectionError, TimeoutError, OSError)):
            return
        super().handle_error(request, client_address)

    def process_request(self, request, client_address) -> None:
        if not self._conn_sem.acquire(timeout=2.0):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self._conn_sem.release()
            raise

    def process_request_thread(self, request, client_address) -> None:
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._conn_sem.release()


def start_loopback_http_server(
    port: int = DEFAULT_HTTP_PORT,
    lease_mgr: HdrLeaseManager | None = None,
    hdr_setter=None,
) -> ThreadingHTTPServer | None:
    if port < 0:
        return None
    srv = BoundedLoopbackHTTPServer(("127.0.0.1", port), CompanionLoopbackHttpHandler)
    srv.lease_mgr = lease_mgr if lease_mgr is not None else _GLOBAL_HDR_LEASE_MGR
    srv.hdr_setter = hdr_setter if hdr_setter is not None else set_windows_hdr_state
    th = threading.Thread(target=srv.serve_forever, name="CompanionLoopbackHttp", daemon=True)
    th.start()
    return srv


# ---------------------------------------------------------------------------
# Synthetic Shifted-RVA & Shifted-Offset PE64 Builder (Used in --self-test)
# ---------------------------------------------------------------------------
def build_synthetic_shifted_pe64() -> bytes:
    """
    Constructs a 4 MB synthetic PE64 image simulating a future Edge update where:
      1) All 7 function/callsite RVAs have shifted completely,
      2) `MediaFoundationRendererClient` struct offsets have shifted by `+0x08`
         (`off_ext=0x68, off_dcomp=0x78, off_nat=0x7C, off_out=0x84 [disp32!], off_upd=0x8C [disp32!]`),
      3) `.text` tail has only 32 bytes (`< 192B`), forcing `TIER2A_TEXT_INTERNAL_CC` cave discovery!
    """
    img = bytearray(0x400000)
    img[0:2] = b"MZ"
    struct.pack_into("<I", img, 0x3C, 0x80)
    img[0x80:0x84] = b"PE\x00\x00"
    struct.pack_into("<HHIIIHH", img, 0x84, 0x8664, 3, 0x6C001234, 0, 0, 0xF0, 0x22)
    struct.pack_into("<H", img, 0x98, 0x20B)
    struct.pack_into("<II", img, 0x98 + 32, 0x1000, 0x1000)
    struct.pack_into("<I", img, 0x98 + 56, 0x310000)
    sec_base = 0x98 + 0xF0
    secs_def = [
        (b".text\x00\x00\x00", 0x1FFFE0, 0x001000, 0x200000, 0x001000, 0x60000020),
        (b".rdata\x00\x00", 0x040000, 0x201000, 0x040000, 0x201000, 0x40000040),
        (b".pdata\x00\x00", 0x010000, 0x241000, 0x010000, 0x241000, 0x40000040),
    ]
    for idx, (nm, vs, va, rs, rp, ch) in enumerate(secs_def):
        struct.pack_into("<8sIIIIIIHHI", img, sec_base + idx * 40, nm, vs, va, rs, rp, 0, 0, 0, 0, ch)

    # 256-byte internal 0xCC alignment cave at RVA 0x1A0000..0x1A0100
    img[0x1A0000:0x1A0100] = b"\xCC" * 256

    rva_dtor = 0x015500
    rva_cvf = 0x182200
    rva_nat_ent = 0x142000
    rva_nat_body = 0x074000
    rva_orc_ent = 0x142100
    rva_orc_body = 0x074200
    rva_srd_ent = 0x142200
    rva_srd_body = 0x074400
    rva_idc_ent = 0x142300
    rva_idc_body = 0x074600
    rva_str_fail = 0x210500

    img[rva_str_fail : rva_str_fail + 24] = b"Failed to SetOutputRect\x00"
    img[rva_dtor] = 0xC3
    img[rva_cvf] = 0xC3

    def put_e8(at_rva, target_rva):
        img[at_rva] = 0xE8
        struct.pack_into("<i", img, at_rva + 1, target_rva - (at_rva + 5))

    def put_e9(at_rva, target_rva):
        img[at_rva] = 0xE9
        struct.pack_into("<i", img, at_rva + 1, target_rva - (at_rva + 5))

    def put_lea_rip(op2, at_rva, target_rva):
        img[at_rva : at_rva + 3] = b"\x48\x8D" + bytes([op2])
        struct.pack_into("<i", img, at_rva + 3, target_rva - (at_rva + 7))

    img[rva_nat_ent : rva_nat_ent + 10] = b"\x48\x8D\x41\xF8\x0F\x85\x10\x00\x00\x00"
    put_e9(rva_nat_ent + 10, rva_nat_body)

    img[rva_orc_ent : rva_orc_ent + 6] = b"\x0F\x84\x10\x00\x00\x00"
    put_e9(rva_orc_ent + 6, rva_orc_body)

    img[rva_srd_ent : rva_srd_ent + 6] = b"\x0F\x85\x10\x00\x00\x00"
    put_e9(rva_srd_ent + 6, rva_srd_body)

    img[rva_idc_ent : rva_idc_ent + 6] = b"\x0F\x85\x10\x00\x00\x00"
    put_e9(rva_idc_ent + 6, rva_idc_body)

    # Shifted struct offsets (+8): off_ext=0x68, off_dcomp=0x78, off_nat=0x7C (rsi+0x74), off_out=0x84 (disp32!), off_upd=0x8C (disp32!)
    img[rva_nat_body : rva_nat_body + 15] = b"\x48\x8D\x7E\x74\x48\x8B\x03\x48\x89\x46\x74\x4C\x8B\x76\x38"
    put_e8(rva_nat_body + 0x20, rva_cvf)
    img[rva_nat_body + 0x25 : rva_nat_body + 0x28] = b"\x4C\x89\xF9"
    put_e8(rva_nat_body + 0x28, rva_dtor)  # Hook #1 @ 0x074028
    img[rva_nat_body + 0x2D : rva_nat_body + 0x34] = b"\x48\x8B\x4E\x68\x48\x8B\x01"
    img[rva_nat_body + 0x40] = 0xC3

    put_lea_rip(0x05, rva_orc_body + 0x10, rva_srd_ent)
    put_e8(rva_orc_body + 0x20, rva_dtor)
    img[rva_orc_body + 0x30] = 0xC3

    # srd_body using disp32 for BOTH off_out=0x84 (48 89 88 84 00 00 00) and off_upd=0x8C (80 B8 8C 00 00 00 00)!
    srd = bytearray()
    srd += b"\x45\x84\xC0\x74\x20\x48\x8B\x0A\x48\x89\x88\x84\x00\x00\x00\x80\xB8\x8C\x00\x00\x00\x00"
    srd += b"\x90" * 16
    img[rva_srd_body : rva_srd_body + len(srd)] = srd
    put_lea_rip(0x15, rva_srd_body + 0x2A, rva_str_fail)
    img[rva_srd_body + 0x40 : rva_srd_body + 0x47] = b"\xC6\x86\x8C\x00\x00\x00\x01"
    img[rva_srd_body + 0x50 : rva_srd_body + 0x54] = b"\x80\x78\x78\x00"
    img[rva_srd_body + 0x60 : rva_srd_body + 0x66] = b"\x48\x89\xC1\x48\x89\xC6"
    put_e8(rva_srd_body + 0x66, rva_idc_ent)  # Hook #2 @ 0x074466
    img[rva_srd_body + 0x6B : rva_srd_body + 0x72] = b"\x48\x8B\x96\x90\x00\x00\x00"
    img[rva_srd_body + 0x75] = 0xC3

    img[rva_idc_body : rva_idc_body + 19] = (
        b"\x80\x79\x78\x00\x0F\x85\x20\x00\x00\x00\xC6\x41\x78\x01\x48\x8B\x71\x68\xC3"
    )

    pfuncs = sorted(
        [
            (rva_dtor, rva_dtor + 0x10, 0x201100),
            (rva_nat_body, rva_nat_body + 0x50, 0x201110),
            (rva_orc_body, rva_orc_body + 0x40, 0x201120),
            (rva_srd_body, rva_srd_body + 0x80, 0x201130),
            (rva_idc_body, rva_idc_body + 0x30, 0x201140),
            (rva_nat_ent, rva_nat_ent + 15, 0x201150),
            (rva_orc_ent, rva_orc_ent + 11, 0x201160),
            (rva_srd_ent, rva_srd_ent + 11, 0x201170),
            (rva_idc_ent, rva_idc_ent + 11, 0x201180),
            (rva_cvf, rva_cvf + 0x10, 0x201190),
        ]
    )
    for i, (b, e, u) in enumerate(pfuncs):
        struct.pack_into("<III", img, 0x241000 + i * 12, b, e, u)
    struct.pack_into("<I", img, sec_base + 2 * 40 + 8, len(pfuncs) * 12)
    return bytes(img)


# ---------------------------------------------------------------------------
# CLI Mode Implementations (--self-test, --resolve-only, --once, --status, --unpatch, --daemon)
# ---------------------------------------------------------------------------
def run_resolve_only(as_json: bool = False, no_cache: bool = False) -> int:
    dlls = discover_installed_msedge_dlls()
    if not dlls:
        msg = {"ok": False, "error": "No installed msedge.dll found on workstation"}
        print(json.dumps(msg, indent=2) if as_json else f"[FAIL] {msg['error']}")
        return 1

    reports = []
    for dp in dlls:
        prof = get_or_resolve_msedge_profile(dp, use_cache=True, force_rescan=no_cache)
        reports.append(
            {
                "dll_path": prof["dll_path"],
                "edge_version": prof["edge_version"],
                "cache_status": prof["cache_status"],
                "lookup_ms": prof["lookup_ms"],
                "cold_scan_ms": prof["elapsed_ms"],
                "cave_source": prof["cave_source"],
                "rvas": {
                    "hook1_callsite": f"0x{prof['rva_hook1_callsite']:08X}",
                    "hook2_callsite": f"0x{prof['rva_hook2_callsite']:08X}",
                    "weakptr_dtor": f"0x{prof['rva_weakptr_dtor']:08X}",
                    "on_output_rect_change": f"0x{prof['rva_on_output_rect_change']:08X}",
                    "init_dcomp_prologue": f"0x{prof['rva_init_dcomp_prologue']:08X}",
                    "init_dcomp_body": f"0x{prof['rva_init_dcomp_body']:08X}",
                    "size_check": f"0x{prof['rva_size_check']:08X}",
                    "cave1": f"0x{prof['rva_cave1']:08X}",
                    "cave2": f"0x{prof['rva_cave2']:08X}",
                },
                "struct_offsets": {
                    "off_ext": f"0x{prof['off_ext']:02X}",
                    "off_dcomp": f"0x{prof['off_dcomp']:02X}",
                    "off_nat": f"0x{prof['off_nat']:02X}",
                    "off_out": f"0x{prof['off_out']:02X}",
                    "off_upd": f"0x{prof['off_upd']:02X}",
                    "subobj_delta": prof["subobj_delta"],
                },
            }
        )

    if as_json:
        print(json.dumps({"ok": True, "companion_version": COMPANION_VERSION, "resolved": reports}, indent=2))
    else:
        print(f"=== Companion {COMPANION_VERSION} Dynamic PE64 RVA & Struct-Offset Resolver ===")
        for rep in reports:
            print(
                f"  Edge {rep['edge_version']} ({rep['dll_path']})\n"
                f"    Cache: {rep['cache_status']} (lookup={rep['lookup_ms']} ms, cold_scan={rep['cold_scan_ms']} ms) "
                f"| Cave: {rep['cave_source']}\n"
                f"    RVAs : Hook1={rep['rvas']['hook1_callsite']} Hook2={rep['rvas']['hook2_callsite']} "
                f"Cave1={rep['rvas']['cave1']} Cave2={rep['rvas']['cave2']} "
                f"ORC={rep['rvas']['on_output_rect_change']} InitDCOMP={rep['rvas']['init_dcomp_prologue']}\n"
                f"    Offs : ext={rep['struct_offsets']['off_ext']} dcomp={rep['struct_offsets']['off_dcomp']} "
                f"nat={rep['struct_offsets']['off_nat']} out={rep['struct_offsets']['off_out']} "
                f"upd={rep['struct_offsets']['off_upd']} delta={rep['struct_offsets']['subobj_delta']}"
            )
    return 0


def run_self_test(delay_ms: int = DEFAULT_DELAY_MS) -> int:
    print(
        f"=== Running Companion {COMPANION_VERSION} In-Process x64 + Dynamic PE64 Self-Test "
        f"(sentinel={SENTINEL_W}x{SENTINEL_H}, delay={delay_ms} ms) ==="
    )
    local_k32, sleep_off = get_local_kernel32_sleep_offset()
    sleep_va = local_k32 + sleep_off

    # Part A: Dynamic PE64 Scanner on Synthetic Future Shifted-RVA + Shifted-Offset (+8) Build
    synth_pe = build_synthetic_shifted_pe64()
    r_synth = resolve_msedge_rvas(synth_pe, allow_strings=True)
    assert (
        r_synth["rva_hook1_callsite"] == 0x074028
        and r_synth["rva_hook2_callsite"] == 0x074466
        and r_synth["rva_weakptr_dtor"] == 0x015500
        and r_synth["rva_on_output_rect_change"] == 0x142100
        and r_synth["rva_init_dcomp_prologue"] == 0x142300
        and r_synth["rva_cave1"] == 0x1A0000
        and r_synth["cave_source"] == "TIER2A_TEXT_INTERNAL_CC"
        and r_synth["off_out"] == 0x84
        and r_synth["off_upd"] == 0x8C
    ), f"Synthetic shifted PE64 resolution mismatch: {r_synth}"
    # Verify dynamic Cave #1 + Cave #2 assembly succeeds with disp32 off_out=0x84 & off_upd=0x8C
    sc1, sc2, scomb = build_combined_caves_for_profile(0x7FFA00000000, sleep_va, r_synth, delay_ms=delay_ms)
    assert len(scomb) == CAVE_TOTAL_BYTES
    print(
        f"  [PASS] Test 0a (Synthetic Future Shifted-RVA & +8 Offset PE64 + Tier-2A Cave): "
        f"resolved in {r_synth['elapsed_ms']:.2f} ms (cave1={len(sc1)}B, cave2={len(sc2)}B)"
    )

    # Part B: Live Installed msedge.dll Dynamic PE64 Resolution + Cache Verification
    dlls = discover_installed_msedge_dlls()
    if dlls:
        try:
            prof_cold = get_or_resolve_msedge_profile(dlls[0], use_cache=True, force_rescan=True)
            _PROFILE_MEM_CACHE.clear()
            prof_l2 = get_or_resolve_msedge_profile(dlls[0], use_cache=True, force_rescan=False)
            prof_l1 = get_or_resolve_msedge_profile(dlls[0], use_cache=True, force_rescan=False)
            assert prof_l2["cache_status"] == "L2_DISK_HIT" and prof_l1["cache_status"] == "L1_MEM_HIT"
            if prof_cold["edge_version"] == "159.0.4402.78":
                for k, exp_v in REF_159_EXPECTED.items():
                    assert prof_cold[k] == exp_v, f"159.0.4402.78 {k}: got 0x{prof_cold[k]:X} != 0x{exp_v:X}"
            print(
                f"  [PASS] Test 0b (Live Edge {prof_cold['edge_version']} Dynamic PE64 Scan + L2/L1 Cache): "
                f"cold={prof_cold['elapsed_ms']:.2f} ms, L2_disk={prof_l2['lookup_ms']:.3f} ms, L1_mem={prof_l1['lookup_ms']:.3f} ms"
            )
        except Exception as exc_part_b:
            if os.environ.get("GITHUB_ACTIONS", "").strip().lower() != "true":
                raise
            print(f"  [INFO] Test 0b CI runner Edge channel note ({dlls[0]}): {exc_part_b} (synthetic PE64 Test 0a PASS)")

    # Part C: In-Process x64 Hardware Execution Self-Test of Cave #1 + Cave #2
    page = kernel32.VirtualAlloc(None, 4096, MEM_COMMIT | MEM_RESERVE, PAGE_READWRITE)
    if not page:
        print(f"[FAIL] VirtualAlloc failed err={ctypes.get_last_error()}")
        return 1

    try:
        cave1_va = page + 0x000
        cave2_va = page + 0x058
        mock_prol_va = page + 0x100
        mock_dtor_va = page + 0x160
        mock_orc_va = page + 0x1A0
        harness1_va = page + 0x220
        harness2_va = page + 0x280

        c1_bytes = build_cave1(cave1_va, mock_prol_va, sleep_va, delay_ms=delay_ms)
        c2_bytes = build_cave2(cave2_va, mock_dtor_va, mock_orc_va)
        assert len(c1_bytes) == CAVE1_DEFAULT_SIZE and len(c2_bytes) == CAVE2_DEFAULT_SIZE
        assert c2_bytes[91:] == b"\xCC" * 13 and c1_bytes[0x4A:0x50] == b"\xCC" * 6

        mock_prol = (
            b"\xFF\x81\x00\x01\x00\x00"
            b"\x48\x89\x89\x08\x01\x00\x00"
            b"\x48\x89\xB1\x10\x01\x00\x00"
            b"\x48\x89\xE0\x48\x83\xE0\x0F"
            b"\x48\x89\x81\x18\x01\x00\x00"
            b"\xC6\x41\x70\x01\xC3"
        )
        mock_dtor = (
            b"\xFF\x01"
            b"\x48\x89\xE0\x48\x83\xE0\x0F"
            b"\x48\x89\x41\x08\xC3"
        )
        mock_orc = (
            b"\xFF\x81\x20\x01\x00\x00"
            b"\x48\x89\x89\x28\x01\x00\x00"
            b"\x48\x89\xE0\x48\x83\xE0\x0F"
            b"\x48\x89\x81\x30\x01\x00\x00"
            b"\x0F\x10\x02"
            b"\x0F\x11\x81\x38\x01\x00\x00"
            b"\x48\xC7\xC0\xEF\xBE\xAD\xDE"
            b"\x49\xC7\xC0\xEF\xBE\xAD\xDE"
            b"\xC3"
        )

        h1 = bytearray()
        h1 += b"\x56\x57\x48\x83\xEC\x28\x48\x89\xD7\x48\x89\xC8\x48\x89\xC1\x48\x89\xC6"
        h1 += b"\xE8" + struct.pack("<i", cave1_va - (harness1_va + len(h1) + 5))
        h1 += b"\x48\x89\x37\x48\x83\xC4\x28\x5F\x5E\xC3"

        h2 = bytearray()
        h2 += b"\x41\x57\x56\x57\x53\x41\x54\x48\x83\xEC\x20"
        h2 += b"\x48\x89\xCE\x49\x89\xD7\x4D\x89\xC4"
        h2 += b"\x48\xBF\x88\x77\x66\x55\x44\x33\x22\x11"
        h2 += b"\x48\xBB\x11\x22\x33\x44\x55\x66\x77\x88"
        h2 += b"\x4C\x89\xF9"
        h2 += b"\xE8" + struct.pack("<i", cave2_va - (harness2_va + len(h2) + 5))
        h2 += b"\x49\x89\x34\x24\x49\x89\x7C\x24\x08\x49\x89\x5C\x24\x10\x4D\x89\x7C\x24\x18"
        h2 += b"\x48\x83\xC4\x20\x41\x5C\x5B\x5F\x5E\x41\x5F\xC3"

        ctypes.memmove(cave1_va, c1_bytes, len(c1_bytes))
        ctypes.memmove(cave2_va, c2_bytes, len(c2_bytes))
        ctypes.memmove(mock_prol_va, mock_prol, len(mock_prol))
        ctypes.memmove(mock_dtor_va, mock_dtor, len(mock_dtor))
        ctypes.memmove(mock_orc_va, mock_orc, len(mock_orc))
        ctypes.memmove(harness1_va, bytes(h1), len(h1))
        ctypes.memmove(harness2_va, bytes(h2), len(h2))

        old_p = wintypes.DWORD(0)
        if not kernel32.VirtualProtect(ctypes.c_void_p(page), 4096, PAGE_EXECUTE_READ, ctypes.byref(old_p)):
            print(f"[FAIL] VirtualProtect(PAGE_EXECUTE_READ) failed err={ctypes.get_last_error()}")
            return 1
        kernel32.FlushInstructionCache(kernel32.GetCurrentProcess(), ctypes.c_void_p(page), 4096)

        invoke_h1 = ctypes.WINFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p)(harness1_va)
        invoke_h2 = ctypes.WINFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)(harness2_va)

        mock_buf = ctypes.create_string_buffer(0x300)
        struct.pack_into("<i", mock_buf, 0x100 - 0x80, 9999)
        struct.pack_into("<B", mock_buf, 0x100 - 0x7C, 0xAA)
        this_addr = ctypes.addressof(mock_buf) + 0x100
        this_plus_8 = this_addr + 8
        weak_mock = ctypes.create_string_buffer(0x20)
        weak_addr = ctypes.addressof(weak_mock)
        out_regs = ctypes.create_string_buffer(0x20)
        out_rsi = ctypes.c_uint64(0)

        def set_output_size(w: int, h: int):
            struct.pack_into("<ii", mock_buf, 0x100 + 0x7C, w, h)

        def set_natural_size(w: int, h: int):
            struct.pack_into("<ii", mock_buf, 0x100 + 0x74, w, h)

        def read_cave1_state():
            base = 0x100
            init_70 = struct.unpack_from("<B", mock_buf.raw, base + 0x70)[0]
            upd_84 = struct.unpack_from("<B", mock_buf.raw, base + 0x84)[0]
            calls = struct.unpack_from("<I", mock_buf.raw, base + 0x100)[0]
            got_rcx = struct.unpack_from("<Q", mock_buf.raw, base + 0x108)[0]
            got_rsi = struct.unpack_from("<Q", mock_buf.raw, base + 0x110)[0]
            rsp_mod = struct.unpack_from("<Q", mock_buf.raw, base + 0x118)[0]
            return init_70, upd_84, calls, got_rcx, got_rsi, rsp_mod

        def read_cave2_state():
            base = 0x100
            dtor_cnt = struct.unpack_from("<I", weak_mock.raw, 0)[0]
            dtor_rsp = struct.unpack_from("<Q", weak_mock.raw, 8)[0]
            orc_cnt = struct.unpack_from("<I", mock_buf.raw, base + 0x120)[0]
            orc_this = struct.unpack_from("<Q", mock_buf.raw, base + 0x128)[0]
            orc_rsp = struct.unpack_from("<Q", mock_buf.raw, base + 0x130)[0]
            rect = struct.unpack_from("<iiii", mock_buf.raw, base + 0x138)
            regs = struct.unpack_from("<QQQQ", out_regs.raw, 0)
            return dtor_cnt, dtor_rsp, orc_cnt, orc_this, orc_rsp, rect, regs

        struct.pack_into("<Q", mock_buf, 0x100 + 0x60, 0)
        set_natural_size(3840, 2160)
        invoke_h2(ctypes.c_void_p(this_plus_8), ctypes.byref(weak_mock), ctypes.byref(out_regs))
        struct.pack_into("<Q", mock_buf, 0x100 + 0x60, 0x123456789ABCDEF0)
        set_natural_size(1, 1)
        invoke_h2(ctypes.c_void_p(this_plus_8), ctypes.byref(weak_mock), ctypes.byref(out_regs))
        dtor_cnt, dtor_rsp, orc_cnt, _, _, _, regs = read_cave2_state()
        assert dtor_cnt == 2 and dtor_rsp == 8 and orc_cnt == 0 and regs[0] == this_plus_8
        print(f"  [PASS] Test 1 (Cave #2 null-ext & 1x1 guards): WeakPtr::~WeakPtr={dtor_cnt}, preseed_calls={orc_cnt}")

        set_natural_size(3840, 2160)
        set_output_size(0, 0)
        invoke_h2(ctypes.c_void_p(this_plus_8), ctypes.byref(weak_mock), ctypes.byref(out_regs))
        dtor_cnt, dtor_rsp, orc_cnt, orc_this, orc_rsp, rect, regs = read_cave2_state()
        assert (
            dtor_cnt == 3
            and dtor_rsp == 8
            and orc_cnt == 1
            and orc_this == this_addr
            and orc_rsp == 8
            and rect == (0, 0, SENTINEL_W, SENTINEL_H)
            and regs == (this_plus_8, 0x1122334455667788, 0x8877665544332211, weak_addr)
        )
        print(
            f"  [PASS] Test 2 (Cave #2 64x36 pre-seed): OnOutputRectChange(rcx==this [rsi-8], "
            f"rsp%16=={orc_rsp}, rect={rect}), non-volatiles preserved"
        )

        for label, w_in, h_in in [("0x0", 0, 0), ("1x1", 1, 1), ("1536x1 (+0x80 disp32)", 1536, 1)]:
            set_output_size(w_in, h_in)
            t0 = time.perf_counter()
            invoke_h1(ctypes.c_void_p(this_addr), ctypes.byref(out_rsi))
            dt_early = (time.perf_counter() - t0) * 1000.0
            init_70, _, calls, _, _, _ = read_cave1_state()
            assert calls == 0 and init_70 == 0 and out_rsi.value == this_addr and dt_early < 40.0
        print("  [PASS] Test 3 (Cave #1 0x0 / 1x1 / 1536x1 early_ret): calls=0, rsi_preserved=True")

        set_output_size(SENTINEL_W, SENTINEL_H)
        struct.pack_into("<B", mock_buf, 0x100 + 0x84, 1)
        t0 = time.perf_counter()
        invoke_h1(ctypes.c_void_p(this_addr), ctypes.byref(out_rsi))
        dt_sentinel = (time.perf_counter() - t0) * 1000.0
        init_70, upd_84, calls, got_rcx, got_rsi, rsp_mod = read_cave1_state()
        poison_neg7c = struct.unpack_from("<B", mock_buf.raw, 0x100 - 0x7C)[0]
        assert (
            calls == 1
            and init_70 == 1
            and upd_84 == 0
            and poison_neg7c == 0xAA
            and got_rcx == this_addr
            and got_rsi == this_addr
            and out_rsi.value == this_addr
            and rsp_mod == 8
            and dt_sentinel >= (delay_ms - 25.0)
        )
        print(
            f"  [PASS] Test 4 (Cave #1 {SENTINEL_W}x{SENTINEL_H} sentinel deferral + re-arm): "
            f"reset [this+0x84]=0, +0x70=1, rsp%16=={rsp_mod}, elapsed={dt_sentinel:.2f} ms"
        )

        invoke_h2(ctypes.c_void_p(this_plus_8), ctypes.byref(weak_mock), ctypes.byref(out_regs))
        dtor_cnt, _, orc_cnt, _, _, _, _ = read_cave2_state()
        assert dtor_cnt == 4 and orc_cnt == 1
        print(f"  [PASS] Test 5 (Cave #2 ABR switch skip): WeakPtr::~WeakPtr={dtor_cnt}, preseed_calls={orc_cnt}")

        for w_real, h_real, exp_calls in [(1728, 972, 2), (3840, 2160, 3)]:
            set_output_size(w_real, h_real)
            struct.pack_into("<B", mock_buf, 0x100 + 0x84, 1)
            t0 = time.perf_counter()
            invoke_h1(ctypes.c_void_p(this_addr), ctypes.byref(out_rsi))
            dt_fast = (time.perf_counter() - t0) * 1000.0
            init_70, upd_84, calls, got_rcx, got_rsi, rsp_mod = read_cave1_state()
            assert (
                calls == exp_calls
                and init_70 == 1
                and upd_84 == 1
                and got_rcx == this_addr
                and got_rsi == this_addr
                and out_rsi.value == this_addr
                and rsp_mod == 8
                and dt_fast < 40.0
            )
        print(
            f"  [PASS] Test 6 (Cave #1 1728x972 & 3840x2160 [+0x70]==1 fast-path): "
            f"calls={calls}, [this+0x84]==1 preserved, elapsed={dt_fast:.2f} ms"
        )

        # Part D: 5-Layer Anti-CSRF + Chromium PNA Loopback HTTP Control Server & CCD HDR Struct Self-Test
        assert ctypes.sizeof(DISPLAYCONFIG_DEVICE_INFO_HEADER) == 20, "CCD header must be 20 bytes"
        assert ctypes.sizeof(DISPLAYCONFIG_SET_ADVANCED_COLOR_STATE) == 24, "SET_ADVANCED_COLOR_STATE must be 24B"
        assert ctypes.sizeof(DISPLAYCONFIG_GET_ADVANCED_COLOR_INFO) == 32, "GET_ADVANCED_COLOR_INFO must be 32B"
        srv = start_loopback_http_server(0)
        assert srv is not None
        try:
            test_port = srv.server_address[1]
            base_url = f"http://127.0.0.1:{test_port}"

            def _http_call(method: str, path: str, headers: dict, body: bytes | None = None):
                req = urllib.request.Request(base_url + path, data=body, headers=headers, method=method)
                try:
                    with urllib.request.urlopen(req, timeout=3.0) as resp:
                        return resp.status, dict(resp.headers.items()), resp.read()
                except urllib.error.HTTPError as e:
                    return e.code, dict(e.headers.items()), e.read()

            # 1) Evil third-party Origin MUST be rejected with 403
            st_evil, _, _ = _http_call(
                "POST",
                "/hdr",
                {"Origin": "https://evil.example", "X-Netflix-4K-Companion": "v3", "Content-Type": "application/json"},
                b'{"toggle":true}',
            )
            assert st_evil == 403, f"Expected 403 for evil Origin, got {st_evil}"

            # 2) Missing custom X-Netflix-4K-Companion header MUST be rejected with 403 (blocks form/no-cors CSRF)
            st_nohdr, _, _ = _http_call("GET", "/status", {"Origin": ALLOWED_NETFLIX_ORIGIN})
            assert st_nohdr == 403, f"Expected 403 for missing custom header, got {st_nohdr}"

            # 3) Chromium PNA OPTIONS preflight MUST return 204 with Access-Control-Allow-Private-Network: true
            st_opt, hdr_opt, _ = _http_call(
                "OPTIONS",
                "/hdr",
                {
                    "Origin": ALLOWED_NETFLIX_ORIGIN,
                    "Access-Control-Request-Method": "POST",
                    "Access-Control-Request-Headers": "content-type,x-netflix-4k-companion",
                    "Access-Control-Request-Private-Network": "true",
                },
            )
            hdr_opt_low = {k.lower(): v for k, v in hdr_opt.items()}
            assert (
                st_opt == 204
                and hdr_opt_low.get("access-control-allow-origin") == ALLOWED_NETFLIX_ORIGIN
                and hdr_opt_low.get("access-control-allow-private-network") == "true"
                and hdr_opt_low.get("access-control-max-age") == "7200"
            ), f"PNA OPTIONS preflight failed: status={st_opt}, headers={hdr_opt}"

            # 4) Authorized GET /status MUST return 200 with display + virtual_displays + edge_gpu
            st_get, _, raw_get = _http_call(
                "GET",
                "/status",
                {"Origin": ALLOWED_NETFLIX_ORIGIN, "X-Netflix-4K-Companion": "v3"},
            )
            status_obj = json.loads(raw_get.decode("utf-8"))
            assert (
                st_get == 200
                and status_obj["ok"] is True
                and status_obj["version"] == COMPANION_VERSION
                and "display" in status_obj
                and "virtual_displays" in status_obj
                and "edge_gpu" in status_obj
            ), f"Authorized GET /status failed: {status_obj}"

            # 5) Authorized idempotent POST /hdr (requesting current hdr_enabled -> 0 screen flicker!)
            cur_hdr = bool(status_obj["display"]["hdr_enabled"])
            if status_obj["display"]["hdr_supported"]:
                st_post, _, raw_post = _http_call(
                    "POST",
                    "/hdr",
                    {
                        "Origin": ALLOWED_NETFLIX_ORIGIN,
                        "X-Netflix-4K-Companion": "v3",
                        "Content-Type": "application/json",
                    },
                    json.dumps({"enable": cur_hdr}).encode("utf-8"),
                )
                post_obj = json.loads(raw_post.decode("utf-8"))
                assert (
                    st_post == 200
                    and post_obj["ok"] is True
                    and post_obj["changed"] is False
                    and "hdcp22_settled" in post_obj
                    and "hdcp_settle_ms" in post_obj
                    and "edge_gpu" in post_obj
                ), f"Idempotent POST /hdr failed: {post_obj}"

            hdcp_probe = probe_playready_hdcp22_ready(require_hdr10=False)
            assert (
                isinstance(hdcp_probe, dict)
                and hdcp_probe.get("hdcp22") in ("Probably", "NotSupported", "Maybe", "Error")
                and isinstance(hdcp_probe.get("elapsed_ms"), float)
            ), f"probe_playready_hdcp22_ready unexpected output: {hdcp_probe}"

            # 6) Authorized POST /restart-edge dry_run + strict URL sanitization against evil URLs (#177/#179)
            st_re_evil, _, _ = _http_call(
                "POST",
                "/restart-edge",
                {"Origin": "https://evil.example", "X-Netflix-4K-Companion": "v3", "Content-Type": "application/json"},
                b'{"dry_run":true}',
            )
            assert st_re_evil == 403, f"Expected 403 on evil Origin /restart-edge, got {st_re_evil}"
            st_re_ok, _, raw_re = _http_call(
                "POST",
                "/restart-edge",
                {
                    "Origin": ALLOWED_NETFLIX_ORIGIN,
                    "X-Netflix-4K-Companion": "v3",
                    "Content-Type": "application/json",
                },
                json.dumps({"return_url": "javascript:alert(1)", "dry_run": True}).encode("utf-8"),
            )
            re_obj = json.loads(raw_re.decode("utf-8"))
            assert (
                st_re_ok == 200
                and re_obj.get("ok") is True
                and re_obj.get("dry_run") is True
                and re_obj.get("return_url") == "https://www.netflix.com/browse"
            ), f"POST /restart-edge dry_run sanitization failed: {re_obj}"

            # 7) Verify classify_edge_cmdline -> RENDERER_EXT_SKIPPED, BROWSER_ROOT_SKIPPED & crash_limit_disabled (#182, v4.0)
            ext_target, ext_role = classify_edge_cmdline(
                '"C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe" --type=renderer --extension-process'
            )
            web_target, web_role = classify_edge_cmdline(
                '"C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe" --type=renderer'
            )
            assert ext_target is False and ext_role == "RENDERER_EXT_SKIPPED", f"Extension renderer must be skipped: {(ext_target, ext_role)}"
            assert web_target is True and web_role == "RENDERER_WEB", f"Web renderer must be targeted: {(web_target, web_role)}"

            # 8) Verify Multi-Origin CORS (YouTube/Bilibili/Tencent/Quark) + HDR Lease State Machine + Media Header Sniffer
            for allowed_orig in ("https://www.youtube.com", "https://www.bilibili.com", "https://v.qq.com", "https://pan.quark.cn"):
                st_mo, hdr_mo, _ = _http_call(
                    "GET",
                    "/status",
                    {"Origin": allowed_orig, "X-Netflix-4K-Companion": "v3"},
                )
                hdr_mo_low = {k.lower(): v for k, v in hdr_mo.items()}
                assert st_mo == 200 and hdr_mo_low.get("access-control-allow-origin") == allowed_orig, f"Multi-origin failed for {allowed_orig}"

            mock_hdr_state = [False]
            def _mock_setter(enable=None, toggle=False):
                if toggle or enable is None:
                    mock_hdr_state[0] = not mock_hdr_state[0]
                else:
                    mock_hdr_state[0] = bool(enable)
                return {"ok": True, "changed": True, "hdr_enabled": mock_hdr_state[0]}

            lm_test = HdrLeaseManager(hdr_setter=_mock_setter, grace_sec=10.0, sdr_override_grace_sec=2.0)
            mock_hdr_state[0] = True
            lm_test.acquire("web:netflix:t1", platform="netflix", pre_watch=False, now_mono=100.0)
            assert lm_test.snapshot(now_mono=101.0)["active"] is True
            lm_test.release("web:netflix:t1", reason="leave_watch", now_mono=105.0)
            # Episode transition heartbeat at t=110.0 (< 115.0 grace) MUST cancel auto-restore!
            lm_test.heartbeat("web:netflix:t2", platform="netflix", content_range="hdr", active=True, now_mono=110.0)
            assert lm_test.tick(current_hdr_enabled=True, now_mono=116.0) is None and mock_hdr_state[0] is True
            # Final release at t=120.0 -> restores SDR at t=130.5
            lm_test.release("web:netflix:t2", reason="done", now_mono=120.0)
            res_restored = lm_test.tick(current_hdr_enabled=True, now_mono=130.5)
            assert res_restored is not None and mock_hdr_state[0] is False and lm_test.snapshot()["active"] is False

            # Manual tray placeholder takeover by web session -> web release MUST drop sessions to 0 & auto-restore SDR
            mock_hdr_state[0] = True
            lm_test.acquire("manual_tray", platform="manual_tray", pre_watch=True, now_mono=200.0)
            assert lm_test.snapshot(now_mono=200.5)["session_count"] == 1
            lm_test.heartbeat("web:netflix:watch99", platform="netflix", content_range="hdr", active=True, now_mono=202.0)
            snap_takeover = lm_test.snapshot(now_mono=202.0)
            assert snap_takeover["session_count"] == 1 and snap_takeover["platforms"] == ["netflix"]
            lm_test.release("web:netflix:watch99", reason="leave_watch", now_mono=205.0)
            assert lm_test.snapshot(now_mono=205.0)["session_count"] == 0
            res_tray_restored = lm_test.tick(current_hdr_enabled=True, now_mono=215.5)
            assert res_tray_restored is not None and mock_hdr_state[0] is False

            # Path traversal (/userscripts/..) -> 404, oversized payload (>2048B) -> 400, and POST /prefs -> 200
            st_trav, _, _ = _http_call("GET", "/userscripts/..", {})
            assert st_trav == 404, f"Expected 404 on /userscripts/.., got {st_trav}"
            st_big, _, _ = _http_call(
                "POST",
                "/hdr/lease",
                {"Origin": ALLOWED_NETFLIX_ORIGIN, "X-Netflix-4K-Companion": "v3", "Content-Type": "application/json"},
                b'{"pad":"' + (b"A" * 2200) + b'"}',
            )
            assert st_big == 400, f"Expected 400 on oversized POST >2048B, got {st_big}"
            assert isinstance(status_obj["hdr_lease"].get("auto_enable_hdr"), bool), "auto_enable_hdr must be exposed on /status"
            assert lm_test.get_prefs()["auto_enable_hdr"] is False, "Default auto_enable_hdr must be False (1-click opt-in)"
            st_p_evil, _, _ = _http_call(
                "POST",
                "/prefs",
                {"Origin": "https://evil.example", "X-Netflix-4K-Companion": "v4", "Content-Type": "application/json"},
                b'{"auto_enable_hdr":true}',
            )
            assert st_p_evil == 403, f"Expected 403 on evil Origin POST /prefs, got {st_p_evil}"
            st_p_bad, _, _ = _http_call(
                "POST",
                "/prefs",
                {"Origin": ALLOWED_NETFLIX_ORIGIN, "X-Netflix-4K-Companion": "v4", "Content-Type": "application/json"},
                b'{"auto_enable_hdr":"not_bool"}',
            )
            assert st_p_bad == 400, f"Expected 400 on non-boolean POST /prefs, got {st_p_bad}"
            # Verify isolated POST /prefs round-trip on a non-persisting test lease manager
            srv.lease_mgr = lm_test
            st_p_on, _, raw_p_on = _http_call(
                "POST",
                "/prefs",
                {"Origin": ALLOWED_NETFLIX_ORIGIN, "X-Netflix-4K-Companion": "v4", "Content-Type": "application/json"},
                b'{"auto_enable_hdr":true}',
            )
            p_on_obj = json.loads(raw_p_on.decode("utf-8"))
            assert (
                st_p_on == 200
                and p_on_obj["ok"] is True
                and p_on_obj["prefs"]["auto_enable_hdr"] is True
                and p_on_obj["hdr_lease"]["auto_enable_hdr"] is True
            )
            st_p_off, _, raw_p_off = _http_call(
                "POST",
                "/prefs",
                {"Origin": ALLOWED_NETFLIX_ORIGIN, "X-Netflix-4K-Companion": "v4", "Content-Type": "application/json"},
                b'{"auto_enable_hdr":false}',
            )
            assert st_p_off == 200 and json.loads(raw_p_off.decode("utf-8"))["hdr_lease"]["auto_enable_hdr"] is False
            srv.lease_mgr = _GLOBAL_HDR_LEASE_MGR

            # GDI & USER handle leak gate: 100 _create_badge_hicon + DestroyIcon cycles -> exact 0 handle delta
            h_cur_proc = kernel32.GetCurrentProcess()
            w_icon = _create_badge_hicon((20, 118, 178), "4K", accent_dot_rgb=(64, 232, 128))
            assert w_icon != 0 and bool(user32.DestroyIcon(wintypes.HICON(w_icon)))
            gdi_before = int(user32.GetGuiResources(h_cur_proc, 0))
            usr_before = int(user32.GetGuiResources(h_cur_proc, 1))
            for idx_ic in range(100):
                hic = _create_badge_hicon((20, 118, 178), "4K" if (idx_ic & 1) == 0 else "HD", accent_dot_rgb=(64, 232, 128))
                assert hic != 0
                assert bool(user32.DestroyIcon(wintypes.HICON(hic)))
            gdi_after = int(user32.GetGuiResources(h_cur_proc, 0))
            usr_after = int(user32.GetGuiResources(h_cur_proc, 1))
            assert gdi_after == gdi_before and usr_after == usr_before, (
                f"GDI/USER handle leak detected: GDI {gdi_before}->{gdi_after}, USER {usr_before}->{usr_after}"
            )

            # Synthetic MKV PQ=16 & MP4 colr nclx PQ=16 sniffer verification
            mkv_pq = b"\x1A\x45\xDF\xA3\x84\x42\x86\x81\x01" + b"\x18\x53\x80\x67\x90" + b"\x16\x54\xAE\x6B\x8B" + b"\xAE\x89\xE0\x87\x55\xB0\x84\x55\xBA\x81\x10"
            colr_b = struct.pack(">I4s4sHHH", 18, b"colr", b"nclx", 9, 16, 9)
            hev1_b = struct.pack(">I4s", 8 + 78 + len(colr_b), b"hev1") + (b"\x00" * 78) + colr_b
            stsd_b = struct.pack(">I4sII", 16 + len(hev1_b), b"stsd", 0, 1) + hev1_b
            moov_b = struct.pack(">I4s", 8 + len(stsd_b), b"moov") + stsd_b
            mp4_pq = struct.pack(">I4s4sI", 16, b"ftyp", b"isom", 0) + moov_b
            assert sniff_media_hdr_bytes(mkv_pq)["is_hdr"] is True and sniff_media_hdr_bytes(mkv_pq)["format"] == "HDR10"
            assert sniff_media_hdr_bytes(mp4_pq)["is_hdr"] is True and sniff_media_hdr_bytes(mp4_pq)["format"] == "HDR10"
            assert sniff_media_hdr_bytes(b"random_bytes", "Movie.2026.1080p.SDR.mkv")["is_hdr"] is False

            _, syn_b_role = classify_edge_cmdline(
                '"C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe" '
                '--disable-gpu-process-crash-limit --profile-directory=Default --app=https://www.netflix.com/browse'
            )
            _, syn_g_role = classify_edge_cmdline(
                '"C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe" --type=gpu-process'
            )
            syn_gpu_res = probe_edge_gpu_process(
                [
                    {
                        "pid": 42420,
                        "is_target": False,
                        "role": syn_b_role,
                        "cmdline": "msedge.exe --disable-gpu-process-crash-limit --profile-directory=Default",
                    },
                    {
                        "pid": 42421,
                        "is_target": False,
                        "role": syn_g_role,
                        "cmdline": "msedge.exe --type=gpu-process",
                    },
                ]
            )
            assert (
                syn_b_role == "BROWSER_ROOT_SKIPPED"
                and syn_gpu_res["browser_pid"] == 42420
                and syn_gpu_res["pid"] == 42421
                and syn_gpu_res["crash_limit_disabled"] is True
                and syn_gpu_res["gl_disabled"] is False
            ), f"probe_edge_gpu_process BROWSER_ROOT_SKIPPED regression: {syn_gpu_res}"
            print(
                f"  [PASS] Test 7 (5-Layer Anti-CSRF + PNA Loopback Control API + /restart-edge Guard + CCD 24B): "
                f"monitor={status_obj['display']['monitor_name']}, hdr_enabled={cur_hdr}"
            )
        finally:
            srv.shutdown()
            srv.server_close()

        print(f"=== COMPANION {COMPANION_VERSION} SELF-TEST PASSED 100% ===")
        return 0
    finally:
        kernel32.VirtualFree(ctypes.c_void_p(page), 0, MEM_RELEASE)


def run_once(delay_ms: int = DEFAULT_DELAY_MS, force_refresh: bool = False) -> int:
    _, sleep_off = get_local_kernel32_sleep_offset()
    procs = enumerate_edge_processes()
    patched_now = 0
    already_patched = 0
    skipped_non_renderer = 0
    errors = 0

    print(
        f"=== Applying Companion {COMPANION_VERSION} Dynamic 2-Hook Renderer DComp Pre-Seed + Deferral "
        f"(sentinel={SENTINEL_W}x{SENTINEL_H}, delay={delay_ms} ms) ==="
    )
    for p in procs:
        if not p["is_target"]:
            skipped_non_renderer += 1
            continue
        st, detail = patch_single_renderer(
            p["pid"], sleep_off, delay_ms=delay_ms, force_refresh=force_refresh
        )
        print(f"  PID={p['pid']:<7} [{p['role']:<12}] -> {st}: {detail}")
        if st == "PATCHED_NOW":
            patched_now += 1
        elif st == "ALREADY_PATCHED":
            already_patched += 1
        elif st != "SKIP_INIT":
            errors += 1

    print(
        f"Summary: patched_now={patched_now}, already_patched={already_patched}, "
        f"non_renderer_untouched={skipped_non_renderer}, errors={errors}"
    )
    return 0 if errors == 0 else 1


def run_unpatch(delay_ms: int = DEFAULT_DELAY_MS) -> int:
    _, sleep_off = get_local_kernel32_sleep_offset()
    procs = enumerate_edge_processes()
    restored = 0
    already_clean = 0
    errors = 0

    print(f"=== Removing Companion {COMPANION_VERSION} Renderer DComp Hooks (Restoring Original Bytes) ===")
    for p in procs:
        if not p["is_target"] and p["role"] != "RENDERER_EXT_SKIPPED":
            continue
        st, detail = unpatch_single_renderer(p["pid"], sleep_off, delay_ms=delay_ms)
        print(f"  PID={p['pid']:<7} [{p['role']:<12}] -> {st}: {detail}")
        if st == "UNPATCHED_NOW":
            restored += 1
        elif st == "ALREADY_UNPATCHED":
            already_clean += 1
        elif not st.startswith("SKIP_"):
            errors += 1

    print(f"Summary: restored_now={restored}, already_unpatched={already_clean}, errors={errors}")
    return 0 if errors == 0 else 1


def run_status(delay_ms: int = DEFAULT_DELAY_MS) -> int:
    _, sleep_off = get_local_kernel32_sleep_offset()
    procs = enumerate_edge_processes()
    renderers_total = 0
    renderers_v3 = 0
    renderers_v1 = 0
    renderers_unpatched = 0
    non_renderers = 0

    print(f"=== Edge Process Isolation & Companion {COMPANION_VERSION} Dynamic 2-Hook Patch Status ===")
    for p in procs:
        pid = p["pid"]
        if not p["is_target"]:
            non_renderers += 1
            print(f"  PID={pid:<7} [{p['role']:<24}] -> UNTOUCHED (0 VM handles opened)")
            continue

        renderers_total += 1
        mods = find_renderer_modules(pid)
        if "msedge.dll" not in mods or "kernel32.dll" not in mods:
            print(f"  PID={pid:<7} [{p['role']:<24}] -> INITIALIZING (msedge.dll not yet mapped)")
            continue

        h_proc = kernel32.OpenProcess(
            PROCESS_QUERY_INFORMATION | PROCESS_VM_READ, False, pid
        )
        if not h_proc:
            print(f"  PID={pid:<7} [{p['role']:<24}] -> OPEN_READ_ERR={ctypes.get_last_error()}")
            continue
        try:
            info = verify_and_inspect_renderer(
                h_proc,
                mods["msedge.dll"]["base"],
                mods["kernel32.dll"]["base"],
                sleep_off,
                delay_ms=delay_ms,
                msedge_path=mods["msedge.dll"].get("path"),
            )
            st = info["state"]
            if st in ("PATCHED_V3", "PATCHED_V1", "PATCHED_DIFF_DELAY"):
                p_h1 = info["prot_hook1"]
                p_h2 = info["prot_hook2"]
                p_cv = info["prot_cave"]
                rx_ok = p_h1 == PAGE_EXECUTE_READ and p_h2 == PAGE_EXECUTE_READ and p_cv == PAGE_EXECUTE_READ
                if rx_ok and st == "PATCHED_V3":
                    renderers_v3 += 1
                elif st == "PATCHED_V1":
                    renderers_v1 += 1
                print(
                    f"  PID={pid:<7} [{p['role']:<24}] -> {st} edge={info.get('edge_version', '?')} "
                    f"(prot=0x{p_h1:02x}/0x{p_h2:02x}/0x{p_cv:02x}, PAGE_EXECUTE_READ={rx_ok})"
                )
            elif st == "UNPATCHED":
                renderers_unpatched += 1
                print(
                    f"  PID={pid:<7} [{p['role']:<24}] -> UNPATCHED edge={info.get('edge_version', '?')} "
                    f"(prot=0x{info['prot_hook1']:02x}/0x{info['prot_hook2']:02x}/0x{info['prot_cave']:02x})"
                )
            else:
                print(f"  PID={pid:<7} [{p['role']:<24}] -> {st}: {info.get('reason', '')}")
        finally:
            kernel32.CloseHandle(h_proc)

    gpu_info = probe_edge_gpu_process(procs)
    print(
        f"Summary: renderers_total={renderers_total}, patched_v3_healthy={renderers_v3}, "
        f"patched_v1_upgradeable={renderers_v1}, unpatched={renderers_unpatched}, "
        f"non_renderer_untouched={non_renderers}, "
        f"edge_gpu_gl_disabled={gpu_info['gl_disabled']} (crash_count={gpu_info['crash_count']})"
    )
    return 0


class _SafeDaemonLogStream:
    """
    Fail-safe UTF-8 rotating file logger (`512 KB` cap) for `pythonw.exe --daemon` (#160/#161/#162/#179).
    Guarantees `print()` / `flush()` never raise `OSError` and never grow unboundedly over unlimited `PT0S` uptime.
    """

    MAX_BYTES = 512 * 1024

    def __init__(self, log_path: str):
        self._path = log_path
        self._fh = None
        self._size = 0
        self._open()

    def _open(self) -> None:
        try:
            if os.path.isfile(self._path):
                cur_sz = os.path.getsize(self._path)
                if cur_sz > self.MAX_BYTES:
                    os.replace(self._path, self._path + ".old")
                    cur_sz = 0
                self._size = cur_sz
            else:
                self._size = 0
            self._fh = open(self._path, "a", encoding="utf-8", errors="replace", buffering=1)
        except Exception:
            self._fh = None
            self._size = 0

    def write(self, text: str) -> int:
        if not text:
            return 0
        try:
            if self._fh is None:
                self._open()
            elif self._size > self.MAX_BYTES:
                try:
                    self._fh.close()
                except Exception:
                    pass
                self._fh = None
                self._open()
            if self._fh is not None:
                written = self._fh.write(text)
                self._size += len(text.encode("utf-8", "ignore"))
                return written
        except Exception:
            pass
        return len(text)

    def flush(self) -> None:
        try:
            if self._fh is not None:
                self._fh.flush()
        except Exception:
            pass


_RETRY_BACKOFF_SEC = (0.05, 0.15, 0.40, 1.0, 2.5, 5.0)


def run_daemon(
    delay_ms: int = DEFAULT_DELAY_MS,
    poll_ms: int = 25,
    http_port: int = DEFAULT_HTTP_PORT,
    enable_tray: bool = True,
) -> int:
    # ARCH-01: Promote daemon to NORMAL_PRIORITY_CLASS (0x20) so Windows never starves CPU/IO/page priority
    try:
        kernel32.SetPriorityClass(kernel32.GetCurrentProcess(), NORMAL_PRIORITY_CLASS)
    except Exception:
        pass

    exe_name = os.path.basename(sys.executable or "").lower()
    if "pythonw" in exe_name or sys.stdout is None or sys.stderr is None:
        _log_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "companion_daemon.log")
        _safe_stream = _SafeDaemonLogStream(_log_path)
        sys.stdout = _safe_stream
        sys.stderr = _safe_stream
    elif hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(line_buffering=True)
        except Exception:
            pass

    _h_mutex = kernel32.CreateMutexW(None, False, "Local\\NetflixWin10DcompCompanionDaemonMutex")
    if _h_mutex and ctypes.get_last_error() == 183:
        print(
            f"[Netflix-Win10-DComp-Companion {COMPANION_VERSION}] "
            "Daemon already active in background (single-instance mutex held)."
        )
        return 0

    _, sleep_off = get_local_kernel32_sleep_offset()
    patched_pids: set[int] = set()
    non_renderer_pids: dict[int, tuple[str, str]] = {}
    failed_pids: dict[int, tuple[int, float]] = {}
    poll_sec = max(0.010, poll_ms / 1000.0)
    reverify_counter = 0
    housekeep_counter = 0
    stop_event = threading.Event()

    # Cleanly unpatch any lingering pre-v4.0 `--extension-process` renderer once at daemon startup
    for ep in enumerate_edge_processes():
        if ep["role"] == "RENDERER_EXT_SKIPPED":
            try:
                unpatch_single_renderer(ep["pid"], sleep_off, delay_ms=delay_ms)
            except Exception:
                pass

    # Warm L1/L2 RVA cache for currently installed msedge.dll at daemon startup, while ALSO resolving
    # per-renderer `mods["msedge.dll"]["path"]` dynamically on every new PID (#121 Item 1)!
    for dp in discover_installed_msedge_dlls()[:2]:
        try:
            prof = get_or_resolve_msedge_profile(dp, use_cache=True)
            print(
                f"[Netflix-Win10-DComp-Companion {COMPANION_VERSION}] Warmed RVA profile for Edge "
                f"{prof['edge_version']} ({prof['cache_status']}, {prof['lookup_ms']}ms, cave={prof['cave_source']})"
            )
        except Exception as exc:
            print(f"[Netflix-Win10-DComp-Companion {COMPANION_VERSION}] Warmup note ({dp}): {exc}")

    http_srv = None
    if http_port and http_port > 0:
        try:
            http_srv = start_loopback_http_server(http_port)
            print(
                f"[Netflix-Win10-DComp-Companion {COMPANION_VERSION}] Multi-Platform HDR Lease & PWA Loopback API listening on "
                f"http://127.0.0.1:{http_port} (allowed_origins={len(ALLOWED_STREAMING_ORIGINS)} + PNA + userscript installer)"
            )
        except OSError as exc:
            print(
                f"[Netflix-Win10-DComp-Companion {COMPANION_VERSION}] Loopback HTTP bind 127.0.0.1:{http_port} "
                f"skipped ({exc}); DComp renderer patching continues unaffected."
            )

    tray_ui = None
    if enable_tray:
        tray_ui = CompanionSystemTray(
            _GLOBAL_HDR_LEASE_MGR,
            _GLOBAL_DESKTOP_WATCHER,
            http_port=http_port,
            stop_cb=stop_event.set,
        )
        _DAEMON_TRAY_REF[0] = tray_ui
        if http_srv is not None:
            http_srv.tray_ui = tray_ui
        tray_ui.start()

    prio_now = int(kernel32.GetPriorityClass(kernel32.GetCurrentProcess()) or 0)
    print(
        f"[Netflix-Win10-DComp-Companion {COMPANION_VERSION}] Daemon active "
        f"(poll={poll_ms}ms, prio=0x{prio_now:x}, sentinel={SENTINEL_W}x{SENTINEL_H}, deferral={delay_ms}ms, "
        f"RENDERER_WEB ONLY [extension workers skipped], Tray={'ON' if enable_tray else 'OFF'}; MF_CDM/GPU/Browser 100% untouched)"
    )

    try:
        while not stop_event.is_set():
            try:
                now_mono = time.monotonic()
                h_snap = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
                live_pids: set[int] = set()
                all_live_pids: set[int] = set()
                desktop_proc_entries: list[tuple[int, str]] = []
                patch_candidates: list[tuple[int, int, str]] = []
                any_disable_compositing = False

                if h_snap and h_snap != INVALID_HANDLE_VALUE:
                    try:
                        pe32 = PROCESSENTRY32W()
                        pe32.dwSize = ctypes.sizeof(PROCESSENTRY32W)
                        if kernel32.Process32FirstW(h_snap, ctypes.byref(pe32)):
                            while True:
                                pid = int(pe32.th32ProcessID)
                                exe_low = pe32.szExeFile.lower()
                                all_live_pids.add(pid)
                                if exe_low in _LOCAL_PLAYER_EXES or exe_low in _SDR_CLIENT_EXES:
                                    desktop_proc_entries.append((pid, exe_low))
                                if exe_low == "msedge.exe":
                                    live_pids.add(pid)
                                    if pid not in patched_pids and pid not in non_renderer_pids:
                                        fail_entry = failed_pids.get(pid)
                                        can_try = fail_entry is None or (
                                            fail_entry[0] < 7 and now_mono >= fail_entry[1]
                                        )
                                        if can_try:
                                            h_lim = kernel32.OpenProcess(
                                                PROCESS_QUERY_LIMITED_INFORMATION, False, pid
                                            )
                                            cmdline = ""
                                            if h_lim:
                                                try:
                                                    cmdline = get_process_command_line(h_lim)
                                                finally:
                                                    kernel32.CloseHandle(h_lim)
                                            if cmdline:
                                                is_target, role = classify_edge_cmdline(cmdline)
                                                if not is_target:
                                                    non_renderer_pids[pid] = (role, cmdline)
                                                else:
                                                    if "--disable-gpu-compositing" in cmdline:
                                                        any_disable_compositing = True
                                                    patch_candidates.append((0, pid, role))
                                if not kernel32.Process32NextW(h_snap, ctypes.byref(pe32)):
                                    break
                    finally:
                        kernel32.CloseHandle(h_snap)

                for _, pid, role in patch_candidates:
                    st, detail = patch_single_renderer(pid, sleep_off, delay_ms=delay_ms)
                    if st in ("PATCHED_NOW", "ALREADY_PATCHED"):
                        patched_pids.add(pid)
                        failed_pids.pop(pid, None)
                        if st == "PATCHED_NOW":
                            ts = time.strftime("%H:%M:%S")
                            print(f"[{ts}] Patched Renderer PID={pid} [{role}]: {detail}")
                    elif st in ("RVA_MISMATCH", "RESOLVE_FAILED", "UNKNOWN_BYTES"):
                        prev_cnt = failed_pids.get(pid, (0, 0.0))[0]
                        next_cnt = prev_cnt + 1
                        if next_cnt == 2 and st in ("RVA_MISMATCH", "RESOLVE_FAILED"):
                            _PROFILE_MEM_CACHE.clear()
                        backoff = _RETRY_BACKOFF_SEC[min(next_cnt - 1, len(_RETRY_BACKOFF_SEC) - 1)]
                        failed_pids[pid] = (next_cnt, time.monotonic() + backoff)
                        if next_cnt >= 7:
                            ts = time.strftime("%H:%M:%S")
                            print(f"[{ts}] Skipped PID={pid} after {next_cnt} retries ({st}): {detail}")

                patched_pids.intersection_update(live_pids)
                _DAEMON_PATCHED_COUNT_REF[0] = len(patched_pids)
                for dead_nr in [k for k in non_renderer_pids if k not in live_pids]:
                    non_renderer_pids.pop(dead_nr, None)
                for dead_pid in [k for k in failed_pids if k not in live_pids]:
                    failed_pids.pop(dead_pid, None)

                # ARCH-06: Maintain live GPU & root Browser state in-memory (`0` extra syscalls on GET /status!)
                gpu_pid_live = None
                browser_pid_live = None
                gl_dis_live = False
                crash_cnt_live = 0
                crash_lim_dis_live = False
                for nr_pid, (nr_role, nr_cmd) in non_renderer_pids.items():
                    if nr_role == "GPU_PROCESS_SKIPPED":
                        gpu_pid_live = nr_pid
                        if "--use-gl=disabled" in nr_cmd or (
                            "--disable-gpu" in nr_cmd and _EDGE_DISABLE_GPU_RE.search(nr_cmd)
                        ):
                            gl_dis_live = True
                        if "--gpu-recent-crash-count=" in nr_cmd:
                            m_cr = _EDGE_CRASH_COUNT_RE.search(nr_cmd)
                            if m_cr:
                                crash_cnt_live = max(crash_cnt_live, int(m_cr.group(1)))
                    elif nr_role in ("BROWSER_ROOT_SKIPPED", "BROWSER_SKIPPED"):
                        if browser_pid_live is None or "--disable-gpu-process-crash-limit" in nr_cmd:
                            browser_pid_live = nr_pid
                        if "--disable-gpu-process-crash-limit" in nr_cmd:
                            crash_lim_dis_live = True
                _DAEMON_GPU_STATE_REF[0] = {
                    "running": gpu_pid_live is not None,
                    "pid": gpu_pid_live,
                    "browser_pid": browser_pid_live,
                    "gl_disabled": bool(gl_dis_live or any_disable_compositing),
                    "disable_gpu_compositing": bool(any_disable_compositing),
                    "crash_count": int(crash_cnt_live),
                    "crash_limit_disabled": bool(crash_lim_dis_live),
                }

                # Periodic 2.0s HDR Lease Auto-Restore + Desktop Media Player / QQLive Watcher + Tray icon sync
                housekeep_counter += 1
                if housekeep_counter >= max(1, int(2.0 / poll_sec)):
                    housekeep_counter = 0
                    targets_hk, _ = query_ccd_hdr_targets_and_virtual_outputs(
                        include_vdisp_setupapi=False
                    )
                    prim_hk = _select_primary_display_target(targets_hk)
                    cur_hdr_hk = bool(prim_hk and prim_hk["hdr_enabled"])
                    dw_state = _GLOBAL_DESKTOP_WATCHER.poll(
                        desktop_proc_entries,
                        current_hdr_enabled=cur_hdr_hk,
                        notify_cb=(tray_ui.notify_balloon if tray_ui is not None else None),
                    )
                    if dw_state.get("auto_hdr_triggered"):
                        cur_hdr_hk = True
                    _GLOBAL_HDR_LEASE_MGR.tick(
                        current_hdr_enabled=cur_hdr_hk,
                        live_pids=all_live_pids,
                        now_mono=now_mono,
                    )
                    if tray_ui is not None:
                        tray_ui.request_refresh()

                reverify_counter += 1
                if reverify_counter >= int(5.0 / poll_sec):
                    reverify_counter = 0
                    for pid in list(patched_pids):
                        st, detail = patch_single_renderer(pid, sleep_off, delay_ms=delay_ms)
                        if st == "PATCHED_NOW":
                            ts = time.strftime("%H:%M:%S")
                            print(f"[{ts}] Re-verified/patched Renderer PID={pid}: {detail}")
                        elif st not in ("ALREADY_PATCHED", "PATCHED_NOW", "SKIP_INIT"):
                            patched_pids.discard(pid)
            except KeyboardInterrupt:
                raise
            except Exception as loop_exc:
                ts = time.strftime("%H:%M:%S")
                print(f"[{ts}] [WARN] Daemon poll loop recovered from error: {loop_exc}")

            time.sleep(poll_sec)
    except KeyboardInterrupt:
        pass
    finally:
        _DAEMON_TRAY_REF[0] = None
        if tray_ui is not None:
            tray_ui.stop()
        if http_srv is not None:
            try:
                http_srv.shutdown()
                http_srv.server_close()
            except Exception:
                pass
        print(f"\n[Netflix-Win10-DComp-Companion {COMPANION_VERSION}] Daemon stopped.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            f"Netflix Win10 PlayReady SL3000 4K — Non-LPAC Edge Renderer Dynamic 2-Hook Companion "
            f"{COMPANION_VERSION} (Auto-Adapting PE64 Scanner + Zero-UAC 1-Click HDR API, SDR 4K + HDR10 4K)"
        )
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--self-test", action="store_true", help="Run x64 caves + dynamic PE64 + loopback HTTP self-test")
    group.add_argument("--resolve-only", action="store_true", help="Resolve msedge.dll RVAs/offsets without patching")
    group.add_argument("--once", action="store_true", help="Patch/hot-upgrade all active non-LPAC Edge Renderers once")
    group.add_argument("--status", action="store_true", help="Inspect patch & PAGE_EXECUTE_READ status of Edge PIDs")
    group.add_argument("--unpatch", action="store_true", help="Restore original bytes in all patched Edge Renderers")
    group.add_argument("--daemon", action="store_true", help="Run 25ms low-CPU daemon + 127.0.0.1:18924 1-Click HDR API")
    group.add_argument("--set-hdr", choices=["on", "off", "toggle"], help="Zero-UAC Windows 10 HDR10 <-> SDR switch")
    parser.add_argument(
        "--delay-ms",
        type=int,
        default=DEFAULT_DELAY_MS,
        help=f"One-shot DComp query deferral in ms (default: {DEFAULT_DELAY_MS})",
    )
    parser.add_argument(
        "--poll-ms",
        type=int,
        default=25,
        help="Daemon process-snapshot poll interval in ms (default: 25)",
    )
    parser.add_argument(
        "--http-port",
        type=int,
        default=DEFAULT_HTTP_PORT,
        help=f"Loopback port for 1-Click HDR control API in --daemon mode (default: {DEFAULT_HTTP_PORT}, 0 disables)",
    )
    parser.add_argument(
        "--no-tray",
        action="store_true",
        help="Disable embedded Windows System Tray icon and Ctrl+Alt+H hotkey in --daemon mode",
    )
    parser.add_argument("--json", action="store_true", help="Output JSON (for --resolve-only / --set-hdr)")
    parser.add_argument("--no-cache", action="store_true", help="Bypass rva_cache.json (force cold PE64 scan)")
    parser.add_argument(
        "--force-refresh",
        action="store_true",
        help="Disarm and rewrite v3 caves even on already-patched renderers (for hot-upgrade verification)",
    )
    args = parser.parse_args()

    if args.self_test:
        return run_self_test(delay_ms=args.delay_ms)
    if args.resolve_only:
        return run_resolve_only(as_json=args.json, no_cache=args.no_cache)
    if args.once:
        return run_once(delay_ms=args.delay_ms, force_refresh=args.force_refresh)
    if args.status:
        return run_status(delay_ms=args.delay_ms)
    if args.unpatch:
        return run_unpatch(delay_ms=args.delay_ms)
    if args.set_hdr:
        res = set_windows_hdr_state(
            enable=(args.set_hdr == "on") if args.set_hdr in ("on", "off") else None,
            toggle=(args.set_hdr == "toggle"),
        )
        if args.json:
            print(json.dumps(res, indent=2, ensure_ascii=False))
        else:
            print(
                f"[{'OK' if res.get('ok') else 'ERR'}] Display={res.get('monitor_name', '?')} "
                f"HDR={'ON' if res.get('hdr_enabled') else 'OFF'} changed={res.get('changed')} "
                f"({res.get('elapsed_ms')} ms)"
            )
        return 0 if res.get("ok") else 1
    if args.daemon:
        return run_daemon(
            delay_ms=args.delay_ms,
            poll_ms=args.poll_ms,
            http_port=args.http_port,
            enable_tray=not args.no_tray,
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
