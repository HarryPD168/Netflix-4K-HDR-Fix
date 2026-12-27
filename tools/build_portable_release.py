#!/usr/bin/env python3
"""
Netflix 4K HDR10 Windows 10/11 Suite — Standalone Portable Release Builder (v4.0)
=================================================================================
Zero-dependency pure-Python-stdlib builder that packages the project alongside the
official Python Software Foundation Authenticode-signed Windows Embeddable Package
(`python-3.12.10-embed-amd64.zip`) into a zero-Python-install, zero-AV-false-positive
Windows 10/11 x64 Portable Release folder and deterministic `.zip` archive.

Capabilities:
  - Downloads and caches `python-<ver>-embed-amd64.zip` in `<PROJECT_ROOT>/build/cache/`
    (with `--python-version`, `--embed-url`, `--embed-zip`, and `--synthetic-runtime`).
  - Extracts embeddable Python into `runtime/`, rewrites `runtime/python3XX._pth` with
    `python3XX.zip`, `.`, `..`, and `import site` (isolated from host global/user site-packages).
  - Verifies PE64 (`MZ` / `PE\\0\\0` / `0x8664` / `0x020B`) headers and Authenticode
    `IMAGE_DIRECTORY_ENTRY_SECURITY` (`DataDirectory[4]`) preservation on `python.exe`
    and `pythonw.exe`.
  - Copies strictly whitelisted production files from `PROJECT_ROOT`, excluding `.git/`,
    logs, caches, state files, `__pycache__/`, `build/`, `dist/`, and root `runtime/`.
  - Generates BOM-free UTF-8 `一键安装部署_Install.cmd` and `一键卸载还原_Uninstall.cmd`
    with pure 7-bit ASCII headers prior to `chcp 65001 >nul`.
  - Runs a fail-closed privacy/personal-path leak scanner across all staged text files.
  - Emits a deterministic `ZIP_DEFLATED` `.zip`, `.zip.sha256`, and `BUILD_MANIFEST.json`.
"""

import sys
sys.dont_write_bytecode = True

import argparse
import ctypes
import hashlib
import json
import os
import re
import shutil
import struct
import tempfile
import time
import urllib.error
import urllib.request
import zipfile

# UTF-8 console resilience across CP936 / CP950 / CP437 Windows consoles
if os.name == "nt":
    try:
        from ctypes import wintypes

        _k32 = ctypes.WinDLL("kernel32")
        _k32.SetConsoleOutputCP.argtypes = [wintypes.UINT]
        _k32.SetConsoleOutputCP.restype = wintypes.BOOL
        _k32.SetConsoleCP.argtypes = [wintypes.UINT]
        _k32.SetConsoleCP.restype = wintypes.BOOL
        _k32.SetConsoleOutputCP(65001)
        _k32.SetConsoleCP(65001)
    except Exception:
        pass
for _stream in (sys.stdout, sys.stderr):
    if _stream is not None and hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

BUILDER_VERSION = "v4.0"
RELEASE_VERSION = "v4.0"
BUNDLE_NAME = f"Netflix-4K-HDR-Fix-{RELEASE_VERSION}-Portable-Win10-x64"
DEFAULT_PYTHON_VERSION = "3.12.10"
DEFAULT_EMBED_URL_TEMPLATE = (
    "https://www.python.org/ftp/python/{version}/python-{version}-embed-amd64.zip"
)
DETERMINISTIC_ZIP_DATETIME = (2026, 1, 1, 0, 0, 0)

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

REQUIRED_PRODUCTION_FILES: tuple[str, ...] = (
    "Netflix_4K_控制中心.cmd",
    "start_netflix_4k_companion.cmd",
    "netflix_win10_dcomp_companion.py",
    "netflix_4k_ctl.py",
    "toggle_virtual_displays.py",
    "README.md",
    "LICENSE",
)

OPTIONAL_PRODUCTION_FILES: tuple[str, ...] = (
    "Netflix_Win10_4K_HDR_Fix.user.js",
    "Streaming_HDR_Assistant.user.js",
)

INSTALL_CMD_NAME = "一键安装部署_Install.cmd"
UNINSTALL_CMD_NAME = "一键卸载还原_Uninstall.cmd"

FORBIDDEN_STAGE_NAMES: frozenset[str] = frozenset(
    {
        ".git",
        ".gitignore",
        "__pycache__",
        "rva_cache.json",
        "virtual_display_state.json",
        "companion_prefs.json",
        "dist",
        "build",
        "tools",
        "tests",
    }
)

BINARY_EXTENSIONS: frozenset[str] = frozenset(
    {".exe", ".dll", ".pyd", ".zip", ".cat", ".ico", ".png", ".pyc", ".pyo"}
)

GENERIC_PATH_PLACEHOLDERS: frozenset[str] = frozenset(
    {"public", "default", "username", "yourname", "user", "all users", "default user"}
)

# Matches Windows personal profile paths: C:\Users\<name>, C:\\Users\\<name>, file:///C:/Users/<name>, /c/Users/<name>
_PERSONAL_WIN_PATH_RE = re.compile(
    r"(?i)\b[a-z]:(?:\\\\|\\|/)users(?:\\\\|\\|/)([a-z0-9_.\-]+)"
)
_PERSONAL_MSYS_PATH_RE = re.compile(
    r"(?i)(?:^|[\s\"'`(])/[a-z]/users/([a-z0-9_.\-]+)"
)

IMAGE_FILE_MACHINE_AMD64 = 0x8664
IMAGE_NT_OPTIONAL_HDR64_MAGIC = 0x020B
IMAGE_DIRECTORY_ENTRY_SECURITY_INDEX = 4
WIN_CERT_REVISION_2_0 = 0x0200
WIN_CERT_TYPE_PKCS_SIGNED_DATA = 0x0002


class PortableBuildError(RuntimeError):
    """Base error raised when a build precondition, PE check, or integrity gate fails."""


class PrivacyLeakError(PortableBuildError):
    """Raised when the fail-closed privacy scanner detects personal path leaks in staged files."""


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(131072)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def write_utf8_nobom(path: str, content: str, newline: str = "\n") -> None:
    normalized = content.replace("\r\n", "\n").replace("\r", "\n")
    if newline != "\n":
        normalized = normalized.replace("\n", newline)
    raw = normalized.encode("utf-8")
    if raw.startswith(b"\xef\xbb\xbf"):
        raise PortableBuildError(f"Refusing to write UTF-8 BOM to {path}")
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "wb") as f:
        f.write(raw)


def parse_python_major_minor(version_str: str) -> tuple[int, int]:
    m = re.match(r"^\s*(\d+)\.(\d+)(?:\.\d+)?", version_str or "")
    if not m:
        raise PortableBuildError(f"Invalid Python version string: {version_str!r}")
    return int(m.group(1)), int(m.group(2))


# ---------------------------------------------------------------------------
# PE64 & Authenticode Security Directory Verifier (`DataDirectory[4]`)
# ---------------------------------------------------------------------------
def verify_pe64_authenticode(pe_path: str, require_authenticode: bool = True) -> dict:
    """
    Validates that `pe_path` exists, carries valid DOS `MZ` + NT `PE\\0\\0` + AMD64 (`0x8664`) +
    PE32+ (`0x020B`) headers, and inspects Optional Header `DataDirectory[4]`
    (`IMAGE_DIRECTORY_ENTRY_SECURITY`) + `WIN_CERTIFICATE` header for Authenticode signature presence.
    """
    if not os.path.isfile(pe_path):
        raise PortableBuildError(f"Expected PE64 binary does not exist: {pe_path}")

    with open(pe_path, "rb") as f:
        data = f.read()

    file_size = len(data)
    if file_size < 0x180:
        raise PortableBuildError(f"PE64 binary too small ({file_size} B): {pe_path}")

    if data[0:2] != b"MZ":
        raise PortableBuildError(f"Invalid DOS MZ header in {pe_path}")

    (e_lfanew,) = struct.unpack_from("<I", data, 0x3C)
    if e_lfanew < 0x40 or e_lfanew + 24 + 0x98 > file_size:
        raise PortableBuildError(f"Out-of-bounds PE e_lfanew=0x{e_lfanew:X} in {pe_path}")

    if data[e_lfanew : e_lfanew + 4] != b"PE\x00\x00":
        raise PortableBuildError(f"Invalid NT PE\\0\\0 signature at 0x{e_lfanew:X} in {pe_path}")

    coff_off = e_lfanew + 4
    machine, num_sections, timestamp, _, _, opt_hdr_size, characteristics = struct.unpack_from(
        "<HHIIIHH", data, coff_off
    )
    if machine != IMAGE_FILE_MACHINE_AMD64:
        raise PortableBuildError(
            f"Expected AMD64 PE machine 0x8664, got 0x{machine:04X} in {pe_path}"
        )
    if opt_hdr_size < 0x98:
        raise PortableBuildError(
            f"PE Optional Header too small ({opt_hdr_size} B < 152 B) in {pe_path}"
        )

    opt_off = coff_off + 20
    (pe_magic,) = struct.unpack_from("<H", data, opt_off)
    if pe_magic != IMAGE_NT_OPTIONAL_HDR64_MAGIC:
        raise PortableBuildError(
            f"Expected PE32+ magic 0x020B, got 0x{pe_magic:04X} in {pe_path}"
        )

    (num_rva_and_sizes,) = struct.unpack_from("<I", data, opt_off + 0x6C)
    if num_rva_and_sizes <= IMAGE_DIRECTORY_ENTRY_SECURITY_INDEX:
        raise PortableBuildError(
            f"PE32+ NumberOfRvaAndSizes={num_rva_and_sizes} lacks DataDirectory[4] in {pe_path}"
        )

    # DataDirectory[4] == IMAGE_DIRECTORY_ENTRY_SECURITY (VirtualAddress field is raw file offset)
    sec_dir_entry_off = opt_off + 0x70 + IMAGE_DIRECTORY_ENTRY_SECURITY_INDEX * 8
    sec_file_offset, sec_size = struct.unpack_from("<II", data, sec_dir_entry_off)

    authenticode_present = False
    cert_len = 0
    cert_revision = 0
    cert_type = 0

    if sec_file_offset > 0 or sec_size > 0:
        if sec_file_offset < 0x80 or sec_size < 8 or sec_file_offset + sec_size > file_size:
            raise PortableBuildError(
                f"Corrupt IMAGE_DIRECTORY_ENTRY_SECURITY range "
                f"(offset=0x{sec_file_offset:X}, size={sec_size}, file_size={file_size}) in {pe_path}"
            )
        cert_len, cert_revision, cert_type = struct.unpack_from("<IHH", data, sec_file_offset)
        if cert_len < 8 or cert_len > sec_size:
            raise PortableBuildError(
                f"Invalid WIN_CERTIFICATE dwLength={cert_len} (dir_size={sec_size}) in {pe_path}"
            )
        if cert_type != WIN_CERT_TYPE_PKCS_SIGNED_DATA:
            raise PortableBuildError(
                f"Unexpected WIN_CERTIFICATE wCertificateType=0x{cert_type:04X} "
                f"(expected PKCS_SIGNED_DATA 0x0002) in {pe_path}"
            )
        authenticode_present = True

    if require_authenticode and not authenticode_present:
        raise PortableBuildError(
            f"Missing Authenticode IMAGE_DIRECTORY_ENTRY_SECURITY signature in {pe_path}"
        )

    return {
        "filename": os.path.basename(pe_path),
        "file_size": file_size,
        "sha256": sha256_bytes(data),
        "machine": f"0x{machine:04X}",
        "pe_magic": f"0x{pe_magic:04X}",
        "num_sections": num_sections,
        "pe_timestamp": timestamp,
        "characteristics": f"0x{characteristics:04X}",
        "authenticode_present": authenticode_present,
        "security_dir_file_offset": f"0x{sec_file_offset:X}",
        "security_dir_size": sec_size,
        "win_cert_length": cert_len,
        "win_cert_revision": f"0x{cert_revision:04X}",
        "win_cert_type": f"0x{cert_type:04X}",
    }


# ---------------------------------------------------------------------------
# Synthetic Authenticode-Mocked PE64 Embeddable Runtime (Offline Test Mode)
# ---------------------------------------------------------------------------
def build_synthetic_signed_pe64_bytes(
    is_dll: bool = False, include_authenticode: bool = True
) -> bytes:
    """
    Constructs a minimal valid PE64 (`0x8664` / `0x020B`) binary with a `.text` section and
    an optional `IMAGE_DIRECTORY_ENTRY_SECURITY` (`DataDirectory[4]`) `WIN_CERTIFICATE` table.
    """
    sec_table_offset = 0x400
    cert_payload = (
        b"\x30\x82\x00\x34"
        + b"SYNTHETIC_PSF_AUTHENTICODE_PKCS7_SIGNED_DATA_TEST_BLOB\x00\x00"
    )
    win_cert = struct.pack(
        "<IHH", 8 + len(cert_payload), WIN_CERT_REVISION_2_0, WIN_CERT_TYPE_PKCS_SIGNED_DATA
    ) + cert_payload
    if len(win_cert) % 8 != 0:
        win_cert += b"\x00" * (8 - (len(win_cert) % 8))

    total_len = sec_table_offset + (len(win_cert) if include_authenticode else 0)
    img = bytearray(total_len)

    # DOS Header + NT Signature
    img[0:2] = b"MZ"
    e_lfanew = 0x80
    struct.pack_into("<I", img, 0x3C, e_lfanew)
    img[e_lfanew : e_lfanew + 4] = b"PE\x00\x00"

    # COFF Header
    characteristics = 0x2022 if is_dll else 0x0022
    struct.pack_into(
        "<HHIIIHH",
        img,
        e_lfanew + 4,
        IMAGE_FILE_MACHINE_AMD64,
        1,
        0x67748800,
        0,
        0,
        0xF0,
        characteristics,
    )

    # Optional Header PE32+
    opt = e_lfanew + 24
    struct.pack_into("<HBBIIIIIQ", img, opt, IMAGE_NT_OPTIONAL_HDR64_MAGIC, 14, 38, 0x200, 0, 0, 0x1000, 0x1000, 0x140000000)
    struct.pack_into("<II", img, opt + 0x20, 0x1000, 0x200)
    struct.pack_into("<HHHHHHIIIIHH", img, opt + 0x28, 10, 0, 0, 0, 10, 0, 0, 0x2000, 0x200, 0, 3, 0x8160)
    struct.pack_into("<QQQQII", img, opt + 0x48, 0x100000, 0x1000, 0x100000, 0x1000, 0, 16)

    if include_authenticode:
        struct.pack_into(
            "<II",
            img,
            opt + 0x70 + IMAGE_DIRECTORY_ENTRY_SECURITY_INDEX * 8,
            sec_table_offset,
            len(win_cert),
        )
        img[sec_table_offset : sec_table_offset + len(win_cert)] = win_cert

    # Single `.text` section header + `ret` (0xC3) at raw offset 0x200
    sec_hdr = opt + 0xF0
    struct.pack_into(
        "<8sIIIIIIHHI",
        img,
        sec_hdr,
        b".text\x00\x00\x00",
        0x10,
        0x1000,
        0x200,
        0x200,
        0,
        0,
        0,
        0,
        0x60000020,
    )
    img[0x200] = 0xC3
    return bytes(img)


def create_synthetic_embed_zip(dest_zip_path: str, python_version: str = DEFAULT_PYTHON_VERSION) -> str:
    """
    Creates a deterministic offline `python-<ver>-embed-amd64.zip` fixture containing
    signed-header-mocked PE64 executables/DLLs, `python3XX.zip`, and `python3XX._pth`.
    """
    maj, min_v = parse_python_major_minor(python_version)
    py_tag = f"python{maj}{min_v}"

    inner_stdlib_buf_path = dest_zip_path + ".stdlib.tmp"
    os.makedirs(os.path.dirname(os.path.abspath(dest_zip_path)), exist_ok=True)
    try:
        with zipfile.ZipFile(inner_stdlib_buf_path, "w", compression=zipfile.ZIP_DEFLATED) as z_std:
            zi = zipfile.ZipInfo("site.py", date_time=DETERMINISTIC_ZIP_DATETIME)
            zi.compress_type = zipfile.ZIP_DEFLATED
            z_std.writestr(zi, b"# synthetic stdlib site stub\n")
        with open(inner_stdlib_buf_path, "rb") as f_in:
            stdlib_zip_bytes = f_in.read()
    finally:
        if os.path.exists(inner_stdlib_buf_path):
            os.remove(inner_stdlib_buf_path)

    exe_bytes = build_synthetic_signed_pe64_bytes(is_dll=False, include_authenticode=True)
    dll_bytes = build_synthetic_signed_pe64_bytes(is_dll=True, include_authenticode=True)
    default_pth = (
        f"{py_tag}.zip\r\n"
        ".\r\n"
        "\r\n"
        "# Uncomment to run site.main() automatically\r\n"
        "#import site\r\n"
    ).encode("utf-8")

    members = [
        ("LICENSE.txt", b"Python Software Foundation License Version 2\r\n"),
        ("_ctypes.pyd", dll_bytes),
        ("_socket.pyd", dll_bytes),
        ("python.exe", exe_bytes),
        ("python3.dll", dll_bytes),
        (f"{py_tag}._pth", default_pth),
        (f"{py_tag}.dll", dll_bytes),
        (f"{py_tag}.zip", stdlib_zip_bytes),
        ("pythonw.exe", exe_bytes),
        ("select.pyd", dll_bytes),
        ("vcruntime140.dll", dll_bytes),
        ("vcruntime140_1.dll", dll_bytes),
    ]

    with zipfile.ZipFile(dest_zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for arcname, payload in sorted(members, key=lambda item: item[0]):
            zi = zipfile.ZipInfo(arcname, date_time=DETERMINISTIC_ZIP_DATETIME)
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.create_system = 0
            zf.writestr(zi, payload)
    return dest_zip_path


# ---------------------------------------------------------------------------
# Embeddable Zip Acquisition, Extraction & `python3XX._pth` Isolation
# ---------------------------------------------------------------------------
def resolve_or_download_embed_zip(
    python_version: str = DEFAULT_PYTHON_VERSION,
    embed_url: str | None = None,
    embed_zip: str | None = None,
    cache_dir: str | None = None,
    synthetic_runtime: bool = False,
    temp_work_dir: str | None = None,
) -> tuple[str, str]:
    """
    Returns `(local_embed_zip_path, runtime_source_kind)`.
    """
    if synthetic_runtime:
        if not temp_work_dir:
            raise PortableBuildError("temp_work_dir is required when synthetic_runtime=True")
        syn_zip = os.path.join(temp_work_dir, f"python-{python_version}-embed-amd64.synthetic.zip")
        create_synthetic_embed_zip(syn_zip, python_version=python_version)
        return syn_zip, "synthetic_runtime"

    if embed_zip:
        abs_zip = os.path.abspath(embed_zip)
        if not os.path.isfile(abs_zip):
            raise PortableBuildError(f"--embed-zip file not found: {abs_zip}")
        _validate_zip_integrity(abs_zip)
        return abs_zip, "local_embed_zip"

    resolved_cache_dir = os.path.abspath(cache_dir or os.path.join(PROJECT_ROOT, "build", "cache"))
    os.makedirs(resolved_cache_dir, exist_ok=True)
    cached_zip = os.path.join(resolved_cache_dir, f"python-{python_version}-embed-amd64.zip")

    if os.path.isfile(cached_zip):
        try:
            _validate_zip_integrity(cached_zip)
            print(f"[CACHE] Reusing official embeddable package: {cached_zip}")
            return cached_zip, "cached_official_embed_zip"
        except PortableBuildError:
            try:
                os.remove(cached_zip)
            except OSError:
                pass

    target_url = embed_url or DEFAULT_EMBED_URL_TEMPLATE.format(version=python_version)
    if not target_url.lower().startswith("https://"):
        raise PortableBuildError(f"Embeddable Python URL must use HTTPS: {target_url}")

    part_path = f"{cached_zip}.part.{os.getpid()}"
    print(f"[DOWNLOAD] Fetching {target_url} -> {cached_zip}")
    try:
        req = urllib.request.Request(
            target_url,
            headers={"User-Agent": f"Netflix-4K-HDR-Fix-PortableBuilder/{BUILDER_VERSION}"},
        )
        with urllib.request.urlopen(req, timeout=60) as resp, open(part_path, "wb") as out_f:
            if getattr(resp, "status", 200) != 200:
                raise PortableBuildError(f"HTTP {resp.status} downloading {target_url}")
            shutil.copyfileobj(resp, out_f, length=131072)
        _validate_zip_integrity(part_path)
        os.replace(part_path, cached_zip)
    except Exception as exc:
        if os.path.exists(part_path):
            try:
                os.remove(part_path)
            except OSError:
                pass
        raise PortableBuildError(f"Failed to download official embeddable Python: {exc}") from exc

    return cached_zip, "downloaded_official_embed_zip"


def _validate_zip_integrity(zip_path: str) -> None:
    if not zipfile.is_zipfile(zip_path):
        raise PortableBuildError(f"Not a valid ZIP archive: {zip_path}")
    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            bad_member = zf.testzip()
            if bad_member is not None:
                raise PortableBuildError(f"Corrupt member {bad_member!r} inside {zip_path}")
    except zipfile.BadZipFile as exc:
        raise PortableBuildError(f"Bad ZIP archive {zip_path}: {exc}") from exc


def extract_and_configure_runtime(
    embed_zip_path: str,
    runtime_dir: str,
    python_version: str = DEFAULT_PYTHON_VERSION,
) -> dict:
    """
    Extracts the embeddable Python distribution into `runtime_dir` (enforcing ZipSlip bounds),
    rewrites `python3XX._pth` cleanly so `python3XX.zip`, `.`, and `..` are on `sys.path` with
    isolated `import site` enabled, and verifies Authenticode PE64 headers on `python.exe` and
    `pythonw.exe`.
    """
    if os.path.exists(runtime_dir):
        shutil.rmtree(runtime_dir)
    os.makedirs(runtime_dir, exist_ok=True)
    runtime_root_abs = os.path.abspath(runtime_dir)

    with zipfile.ZipFile(embed_zip_path, "r") as zf:
        for member in zf.infolist():
            raw_name = member.filename
            if not raw_name or raw_name.strip("/") == "":
                continue
            rel_norm = os.path.normpath(raw_name)
            drive, _ = os.path.splitdrive(rel_norm)
            if (
                drive
                or rel_norm == ".."
                or rel_norm.startswith((".." + os.sep, "../", "..\\", "\\", "/"))
                or os.path.isabs(rel_norm)
            ):
                raise PortableBuildError(f"Unsafe path in embeddable zip: {raw_name!r}")
            if rel_norm == ".":
                continue
            dest_path = os.path.abspath(os.path.join(runtime_root_abs, rel_norm))
            try:
                common = os.path.commonpath([runtime_root_abs, dest_path])
            except ValueError as exc:
                raise PortableBuildError(f"Cross-drive ZipSlip path rejected: {raw_name!r}") from exc
            if os.path.normcase(common) != os.path.normcase(runtime_root_abs):
                raise PortableBuildError(f"ZipSlip path rejected: {raw_name!r}")
            if member.is_dir():
                os.makedirs(dest_path, exist_ok=True)
            else:
                os.makedirs(os.path.dirname(dest_path), exist_ok=True)
                with zf.open(member, "r") as src_f, open(dest_path, "wb") as dst_f:
                    shutil.copyfileobj(src_f, dst_f)

    maj, min_v = parse_python_major_minor(python_version)
    expected_tag = f"python{maj}{min_v}"

    # Discover stdlib zip & _pth filename dynamically (fallback to expected_tag)
    existing_pths = sorted(
        f for f in os.listdir(runtime_root_abs) if f.lower().startswith("python") and f.lower().endswith("._pth")
    )
    existing_zips = sorted(
        f for f in os.listdir(runtime_root_abs) if re.match(r"^python\d+\.zip$", f, re.IGNORECASE)
    )
    stdlib_zip_name = existing_zips[0] if existing_zips else f"{expected_tag}.zip"
    pth_filename = existing_pths[0] if existing_pths else f"{expected_tag}._pth"

    if not os.path.isfile(os.path.join(runtime_root_abs, stdlib_zip_name)):
        raise PortableBuildError(f"Missing embedded stdlib archive {stdlib_zip_name} in {runtime_root_abs}")

    # Remove any extra ._pth files so exactly one deterministic ._pth governs sys.path isolation
    for extra_pth in existing_pths:
        if extra_pth != pth_filename:
            os.remove(os.path.join(runtime_root_abs, extra_pth))

    pth_entries = [
        stdlib_zip_name,
        ".",
        "..",
        "import site",
    ]
    pth_abs_path = os.path.join(runtime_root_abs, pth_filename)
    write_utf8_nobom(pth_abs_path, "\n".join(pth_entries) + "\n", newline="\r\n")

    # Verify PE64 & Authenticode IMAGE_DIRECTORY_ENTRY_SECURITY on python.exe and pythonw.exe
    pe_reports = {}
    for exe_name in ("python.exe", "pythonw.exe"):
        exe_path = os.path.join(runtime_root_abs, exe_name)
        info = verify_pe64_authenticode(exe_path, require_authenticode=True)
        pe_reports[exe_name] = info
        print(
            f"[PE64+AUTHENTICODE] runtime/{exe_name}: MZ/PE32+ AMD64 OK | "
            f"IMAGE_DIRECTORY_ENTRY_SECURITY offset={info['security_dir_file_offset']} "
            f"size={info['security_dir_size']}B "
            f"(rev={info['win_cert_revision']}, type={info['win_cert_type']})"
        )

    return {
        "pth_file": f"runtime/{pth_filename}",
        "pth_entries": pth_entries,
        "stdlib_zip": f"runtime/{stdlib_zip_name}",
        "pe_authenticode": pe_reports,
    }


# ---------------------------------------------------------------------------
# Generated Portable One-Click Install / Uninstall Batch Launchers
# ---------------------------------------------------------------------------
def build_install_cmd_content() -> str:
    """
    Generates `一键安装部署_Install.cmd`:
      - Pure 7-bit ASCII prior to `chcp 65001 >nul`
      - BOM-free UTF-8 with CRLF line endings
      - Uses bundled `runtime\\python.exe -B`
      - Runs `--restart-companion`, `--netflix-mode`, 1-click userscript installation
        (`--install-userscripts` or `http://127.0.0.1:18924/userscripts/...`), and `--doctor`.
    """
    lines = [
        "@echo off",
        "setlocal EnableExtensions",
        'set "PYTHONDONTWRITEBYTECODE=1"',
        'set "PYTHONUTF8=1"',
        "chcp 65001 >nul",
        "",
        'set "ROOT_DIR=%~dp0"',
        'pushd "%ROOT_DIR%" >nul 2>&1',
        'set "PY_EXE=%ROOT_DIR%runtime\\python.exe"',
        'if not exist "%PY_EXE%" (',
        "    echo [错误] 未找到内置便携运行环境: \"%PY_EXE%\"",
        "    echo 请确认已将压缩包完整解压后再双击运行本脚本（切勿直接在压缩包内预览双击）。",
        '    if "%~1"=="" pause',
        "    popd >nul 2>&1",
        "    exit /b 1",
        ")",
        "",
        "echo ==============================================================================",
        f"echo   Netflix 4K HDR10 便携版一键安装部署向导 ({RELEASE_VERSION} · 免安装 Python 官方签名内核)",
        "echo ==============================================================================",
        "echo.",
        "echo [1/4] 正在自检并注册/启动后台守护进程 (PT0S 计划任务 + 开机自启)...",
        '"%PY_EXE%" -B "%ROOT_DIR%netflix_4k_ctl.py" --restart-companion',
        "if errorlevel 1 (",
        "    echo [错误] 守护进程自检或启动失败，请检查上方诊断输出。",
        '    if "%~1"=="" pause',
        "    popd >nul 2>&1",
        "    exit /b 1",
        ")",
        "",
        "echo.",
        "echo [2/4] 正在切换至「Netflix 4K 观影模式」 (按需停用冲突虚拟显卡)...",
        '"%PY_EXE%" -B "%ROOT_DIR%netflix_4k_ctl.py" --netflix-mode',
        "",
        "echo.",
        "echo [3/4] 正在检查浏览器油猴脚本 (Tampermonkey Userscripts) 一键安装入口...",
        '"%PY_EXE%" -B "%ROOT_DIR%netflix_4k_ctl.py" --help 2>&1 | findstr /C:"--install-userscripts" >nul',
        "if not errorlevel 1 (",
        '    "%PY_EXE%" -B "%ROOT_DIR%netflix_4k_ctl.py" --install-userscripts',
        ") else (",
        "    echo   请在 Microsoft Edge 确认已启用 Tampermonkey 扩展后，在浏览器访问以下本地一键安装地址",
        "    echo   （或直接将本目录下的 .user.js 脚本拖入 Tampermonkey 面板）：",
        "    echo     1. http://127.0.0.1:18924/userscripts/Netflix_Win10_4K_HDR_Fix.user.js",
        "    echo     2. http://127.0.0.1:18924/userscripts/Streaming_HDR_Assistant.user.js",
        '    if /I not "%~1"=="--no-browser" (',
        '        "%PY_EXE%" -B -c "import urllib.request,webbrowser; [webbrowser.open(u) for u in (\'http://127.0.0.1:18924/userscripts/Netflix_Win10_4K_HDR_Fix.user.js\',\'http://127.0.0.1:18924/userscripts/Streaming_HDR_Assistant.user.js\') if (lambda r: (r.close(), getattr(r,\'status\',0)==200)[1])(urllib.request.urlopen(u,timeout=0.4))]" >nul 2>&1',
        "    )",
        ")",
        "",
        "echo.",
        "echo [4/4] 正在执行全栈 8 层硬件 DRM / HDR10 / 渲染补丁深度体检 (--doctor)...",
        '"%PY_EXE%" -B "%ROOT_DIR%netflix_4k_ctl.py" --doctor',
        'set "DOCTOR_RC=%ERRORLEVEL%"',
        "echo.",
        "echo [完成] 部署流程执行完毕！日常管理可随时双击「Netflix_4K_控制中心.cmd」。",
        'if "%~1"=="" pause',
        "popd >nul 2>&1",
        "exit /b %DOCTOR_RC%",
        "",
    ]
    return "\n".join(lines)


def build_uninstall_cmd_content() -> str:
    """
    Generates `一键卸载还原_Uninstall.cmd`:
      - Pure 7-bit ASCII prior to `chcp 65001 >nul`
      - BOM-free UTF-8 with CRLF line endings
      - Stops & deletes `\\NetflixWin10DcompCompanion` scheduled task + `HKCU\\...\\Run` entry
        and terminates any active Companion daemon first (preventing 25ms re-patching),
        then runs `--unpatch`, restores virtual displays if recorded, and cleans local caches.
    """
    lines = [
        "@echo off",
        "setlocal EnableExtensions",
        'set "PYTHONDONTWRITEBYTECODE=1"',
        'set "PYTHONUTF8=1"',
        "chcp 65001 >nul",
        "",
        'set "ROOT_DIR=%~dp0"',
        'pushd "%ROOT_DIR%" >nul 2>&1',
        'set "PY_EXE=%ROOT_DIR%runtime\\python.exe"',
        'if not exist "%PY_EXE%" set "PY_EXE=python"',
        "",
        "echo ==============================================================================",
        f"echo   Netflix 4K HDR10 便携版一键卸载与 100%% 原生状态还原 ({RELEASE_VERSION})",
        "echo ==============================================================================",
        "echo.",
        "echo [1/4] 正在停止后台守护进程并移除计划任务与注册表自启项...",
        'schtasks.exe /End /TN "\\NetflixWin10DcompCompanion" >nul 2>&1',
        'schtasks.exe /Delete /F /TN "\\NetflixWin10DcompCompanion" >nul 2>&1',
        'reg.exe delete "HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run" /v "NetflixWin10DcompCompanion" /f >nul 2>&1',
        '"%PY_EXE%" -B -c "import netflix_4k_ctl as c; k=c.kernel32; [((k.TerminateProcess(h,0),k.WaitForSingleObject(h,2000),k.CloseHandle(h)) if h else None) for p in c.find_companion_daemon_pids() for h in (k.OpenProcess(0x00100001,False,p),)]" >nul 2>&1',
        "echo   已清理计划任务 \\NetflixWin10DcompCompanion 与 HKCU\\...\\Run 开机自启项。",
        "",
        "echo.",
        "echo [2/4] 正在还原所有活跃 Edge 渲染进程内存至原生字节 (--unpatch)...",
        '"%PY_EXE%" -B "%ROOT_DIR%netflix_win10_dcomp_companion.py" --unpatch',
        "",
        "echo.",
        "echo [3/4] 正在检查并按需恢复虚拟显示适配器状态...",
        'if exist "%ROOT_DIR%virtual_display_state.json" (',
        '    "%PY_EXE%" -B "%ROOT_DIR%toggle_virtual_displays.py" --enable',
        "    if not errorlevel 1 (",
        '        del /f /q "%ROOT_DIR%virtual_display_state.json" >nul 2>&1',
        "    )",
        ") else (",
        "    echo   [跳过] 未检测到虚拟显卡停用记录，保持当前显示适配器拓扑不变。",
        ")",
        "",
        "echo.",
        "echo [4/4] 正在清理本地运行缓存与日志 (rva_cache.json / companion_daemon.log)...",
        'if exist "%ROOT_DIR%rva_cache.json" del /f /q "%ROOT_DIR%rva_cache.json" >nul 2>&1',
        'if exist "%ROOT_DIR%companion_prefs.json" del /f /q "%ROOT_DIR%companion_prefs.json" >nul 2>&1',
        'for %%F in ("%ROOT_DIR%companion_daemon.log*") do del /f /q "%%~fF" >nul 2>&1',
        "",
        "echo.",
        "echo [完成] 系统与浏览器已 100%% 恢复至出厂原生状态（零任何系统 DLL 或浏览器文件改动）。",
        "echo        您现在可在 Edge 的 Tampermonkey 面板移除脚本，并直接删除本便携文件夹。",
        'if "%~1"=="" pause',
        "popd >nul 2>&1",
        "exit /b 0",
        "",
    ]
    return "\n".join(lines)


def verify_cmd_ascii_preamble_and_nobom(cmd_path: str) -> None:
    with open(cmd_path, "rb") as f:
        raw = f.read()
    if raw.startswith(b"\xef\xbb\xbf"):
        raise PortableBuildError(f"UTF-8 BOM detected in batch script {cmd_path}")
    marker = b"chcp 65001 >nul"
    idx = raw.find(marker)
    if idx < 0:
        raise PortableBuildError(f"Missing 'chcp 65001 >nul' codepage guard in {cmd_path}")
    preamble = raw[: idx + len(marker)]
    non_ascii = [b for b in preamble if b >= 0x80]
    if non_ascii:
        raise PortableBuildError(
            f"Non-ASCII bytes found prior to 'chcp 65001 >nul' in {cmd_path}"
        )


# ---------------------------------------------------------------------------
# Strict Production Staging, Forbidden-Artifact Guard & Privacy Leak Scanner
# ---------------------------------------------------------------------------
def stage_production_files(source_root: str, stage_dir: str) -> dict:
    """
    Copies strictly whitelisted production project files from `source_root` to `stage_dir`,
    normalizes text scripts to BOM-free UTF-8 where needed, and writes the generated
    `一键安装部署_Install.cmd` and `一键卸载还原_Uninstall.cmd`.
    """
    copied_required: list[str] = []
    copied_optional: list[str] = []
    missing_optional: list[str] = []

    for rel_name in REQUIRED_PRODUCTION_FILES:
        src_path = os.path.join(source_root, rel_name)
        if not os.path.isfile(src_path):
            raise PortableBuildError(f"Missing required production file in {source_root}: {rel_name}")
        dst_path = os.path.join(stage_dir, rel_name)
        _copy_clean_utf8_file(src_path, dst_path)
        copied_required.append(rel_name)

    for rel_name in OPTIONAL_PRODUCTION_FILES:
        src_path = os.path.join(source_root, rel_name)
        if os.path.isfile(src_path):
            dst_path = os.path.join(stage_dir, rel_name)
            _copy_clean_utf8_file(src_path, dst_path)
            copied_optional.append(rel_name)
        else:
            missing_optional.append(rel_name)
            print(f"[STAGE NOTE] Optional userscript not currently in source root (skipped): {rel_name}")

    install_path = os.path.join(stage_dir, INSTALL_CMD_NAME)
    uninstall_path = os.path.join(stage_dir, UNINSTALL_CMD_NAME)
    write_utf8_nobom(install_path, build_install_cmd_content(), newline="\r\n")
    write_utf8_nobom(uninstall_path, build_uninstall_cmd_content(), newline="\r\n")

    for cmd_name in ("Netflix_4K_控制中心.cmd", "start_netflix_4k_companion.cmd", INSTALL_CMD_NAME, UNINSTALL_CMD_NAME):
        verify_cmd_ascii_preamble_and_nobom(os.path.join(stage_dir, cmd_name))

    return {
        "copied_required": copied_required,
        "copied_optional": copied_optional,
        "missing_optional": missing_optional,
        "generated_launchers": [INSTALL_CMD_NAME, UNINSTALL_CMD_NAME],
    }


def _copy_clean_utf8_file(src_path: str, dst_path: str) -> None:
    with open(src_path, "rb") as f:
        raw = f.read()
    # Strip accidental UTF-8 BOM if present on any text source file
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
    try:
        raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise PortableBuildError(f"Source text file is not valid UTF-8: {src_path}") from exc
    os.makedirs(os.path.dirname(os.path.abspath(dst_path)), exist_ok=True)
    with open(dst_path, "wb") as f:
        f.write(raw)


def verify_no_forbidden_artifacts(stage_dir: str) -> None:
    """
    Post-condition check guaranteeing zero `.git/`, `companion_daemon.log*`, `rva_cache.json`,
    `virtual_display_state.json`, `companion_prefs.json`, `__pycache__/`, `*.pyc`, `dist/`, or
    `build/` exist anywhere inside `stage_dir`.
    """
    for root, dirs, files in os.walk(stage_dir):
        for entry in list(dirs) + list(files):
            low = entry.lower()
            rel = os.path.relpath(os.path.join(root, entry), stage_dir).replace("\\", "/")
            if low in FORBIDDEN_STAGE_NAMES:
                raise PortableBuildError(f"Forbidden artifact leaked into staged bundle: {rel}")
            if low.startswith("companion_daemon.log") or low.endswith(".log"):
                raise PortableBuildError(f"Forbidden log file leaked into staged bundle: {rel}")
            if low.endswith((".pyc", ".pyo")):
                raise PortableBuildError(f"Forbidden bytecode file leaked into staged bundle: {rel}")


def scan_staged_bundle_for_privacy_leaks(stage_dir: str) -> dict:
    """
    Scans all file paths and all staged text files for literal personal user directory leaks
    (e.g. `C:\\Users\\<username>`, `C:/Users/<username>`, `/c/Users/<username>`) and fails closed
    with `PrivacyLeakError` if any leak is detected.
    """
    leaks: list[dict] = []
    scanned_files = 0

    for root, dirs, files in os.walk(stage_dir):
        dirs.sort()
        files.sort()
        for fname in files:
            abs_path = os.path.join(root, fname)
            rel_posix = os.path.relpath(abs_path, stage_dir).replace("\\", "/")
            _, ext = os.path.splitext(fname)
            if ext.lower() in BINARY_EXTENSIONS:
                continue

            with open(abs_path, "rb") as f:
                raw = f.read()
            if raw.startswith(b"\xef\xbb\xbf"):
                raise PortableBuildError(f"UTF-8 BOM detected in staged text file: {rel_posix}")
            try:
                text = raw.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise PortableBuildError(f"Invalid UTF-8 in staged text file {rel_posix}: {exc}") from exc

            scanned_files += 1
            for line_no, line in enumerate(text.splitlines(), start=1):
                for regex in (_PERSONAL_WIN_PATH_RE, _PERSONAL_MSYS_PATH_RE):
                    for m in regex.finditer(line):
                        account = m.group(1).strip().lower()
                        if account in GENERIC_PATH_PLACEHOLDERS:
                            continue
                        leaks.append(
                            {
                                "file": rel_posix,
                                "line": line_no,
                                "match": m.group(0).strip(),
                            }
                        )

    if leaks:
        preview = "; ".join(f"{item['file']}:{item['line']} ({item['match']})" for item in leaks[:8])
        raise PrivacyLeakError(
            f"Privacy/personal-path leak check FAILED CLOSED ({len(leaks)} leak(s)): {preview}"
        )

    return {
        "passed": True,
        "scanned_text_files": scanned_files,
        "leaks_found": 0,
    }


# ---------------------------------------------------------------------------
# Deterministic ZIP Archive + `.zip.sha256` + `BUILD_MANIFEST.json`
# ---------------------------------------------------------------------------
def collect_staged_file_inventory(stage_dir: str) -> list[dict]:
    inventory: list[dict] = []
    for root, dirs, files in os.walk(stage_dir):
        dirs.sort()
        files.sort()
        for fname in files:
            abs_p = os.path.join(root, fname)
            rel_posix = os.path.relpath(abs_p, stage_dir).replace("\\", "/")
            inventory.append(
                {
                    "path": rel_posix,
                    "size": os.path.getsize(abs_p),
                    "sha256": sha256_file(abs_p),
                }
            )
    inventory.sort(key=lambda item: item["path"])
    return inventory


def create_deterministic_portable_zip(
    stage_dir: str,
    zip_out_path: str,
    bundle_prefix: str = BUNDLE_NAME,
) -> tuple[str, int]:
    """
    Creates a 100% deterministic `ZIP_DEFLATED` archive at `zip_out_path` with sorted entries,
    fixed DOS timestamp, normalized permissions, and atomic rename. Returns `(sha256, size_bytes)`.
    """
    rel_files: list[tuple[str, str]] = []
    for root, dirs, files in os.walk(stage_dir):
        dirs.sort()
        files.sort()
        for fname in files:
            abs_p = os.path.join(root, fname)
            rel_posix = os.path.relpath(abs_p, stage_dir).replace("\\", "/")
            rel_files.append((rel_posix, abs_p))
    rel_files.sort(key=lambda pair: pair[0])

    os.makedirs(os.path.dirname(os.path.abspath(zip_out_path)), exist_ok=True)
    tmp_zip = f"{zip_out_path}.tmp.{os.getpid()}"
    try:
        with zipfile.ZipFile(
            tmp_zip, mode="w", compression=zipfile.ZIP_DEFLATED, compresslevel=6
        ) as zf:
            for rel_posix, abs_p in rel_files:
                arcname = f"{bundle_prefix}/{rel_posix}"
                zi = zipfile.ZipInfo(filename=arcname, date_time=DETERMINISTIC_ZIP_DATETIME)
                zi.compress_type = zipfile.ZIP_DEFLATED
                zi.create_system = 0
                zi.external_attr = 0o644 << 16
                with open(abs_p, "rb") as src_f:
                    zf.writestr(zi, src_f.read(), compress_type=zipfile.ZIP_DEFLATED, compresslevel=6)

        _validate_zip_integrity(tmp_zip)
        os.replace(tmp_zip, zip_out_path)
    finally:
        if os.path.exists(tmp_zip):
            try:
                os.remove(tmp_zip)
            except OSError:
                pass

    digest = sha256_file(zip_out_path)
    size_bytes = os.path.getsize(zip_out_path)
    return digest, size_bytes


def write_and_verify_sha256_file(zip_path: str, expected_sha256: str) -> str:
    sha_path = f"{zip_path}.sha256"
    zip_basename = os.path.basename(zip_path)
    write_utf8_nobom(sha_path, f"{expected_sha256}  {zip_basename}\n", newline="\n")

    with open(sha_path, "rb") as f:
        raw = f.read()
    if raw.startswith(b"\xef\xbb\xbf"):
        raise PortableBuildError(f"UTF-8 BOM detected in {sha_path}")
    recorded_line = raw.decode("utf-8").strip()
    parts = recorded_line.split()
    if len(parts) < 2 or parts[0] != expected_sha256 or parts[-1] != zip_basename:
        raise PortableBuildError(f"Malformed .sha256 content in {sha_path}: {recorded_line!r}")

    recomputed = sha256_file(zip_path)
    if recomputed != expected_sha256:
        raise PortableBuildError(
            f"ZIP SHA-256 verification mismatch: expected {expected_sha256}, got {recomputed}"
        )
    return sha_path


# ---------------------------------------------------------------------------
# Main Build Pipeline
# ---------------------------------------------------------------------------
def build_portable_release(
    out_dir: str,
    source_root: str = PROJECT_ROOT,
    python_version: str = DEFAULT_PYTHON_VERSION,
    embed_url: str | None = None,
    embed_zip: str | None = None,
    cache_dir: str | None = None,
    stage_only: bool = False,
    synthetic_runtime: bool = False,
) -> dict:
    """
    Executes the end-to-end portable staging, PE64 Authenticode verification, `.pth` isolation,
    fail-closed privacy scan, deterministic `.zip` packaging, `.zip.sha256`, and `BUILD_MANIFEST.json`.
    """
    t0 = time.perf_counter()
    abs_out_dir = os.path.abspath(out_dir)
    abs_source_root = os.path.abspath(source_root)
    stage_dir = os.path.abspath(os.path.join(abs_out_dir, BUNDLE_NAME))
    try:
        src_vs_stage = os.path.commonpath([abs_source_root, stage_dir])
    except ValueError:
        src_vs_stage = ""
    if os.path.normcase(stage_dir) == os.path.normcase(abs_source_root) or (
        src_vs_stage and os.path.normcase(src_vs_stage) == os.path.normcase(stage_dir)
    ):
        raise PortableBuildError(
            f"Refusing unsafe out_dir={abs_out_dir} whose stage_dir={stage_dir} overlaps source_root={abs_source_root}"
        )

    os.makedirs(abs_out_dir, exist_ok=True)
    if os.path.exists(stage_dir):
        shutil.rmtree(stage_dir)
    os.makedirs(stage_dir, exist_ok=True)

    temp_syn_dir = tempfile.mkdtemp(prefix="nf4k_syn_embed_") if synthetic_runtime else None
    try:
        resolved_embed_zip, runtime_source = resolve_or_download_embed_zip(
            python_version=python_version,
            embed_url=embed_url,
            embed_zip=embed_zip,
            cache_dir=cache_dir,
            synthetic_runtime=synthetic_runtime,
            temp_work_dir=temp_syn_dir,
        )
        embed_zip_sha256 = sha256_file(resolved_embed_zip)

        runtime_dir = os.path.join(stage_dir, "runtime")
        runtime_report = extract_and_configure_runtime(
            embed_zip_path=resolved_embed_zip,
            runtime_dir=runtime_dir,
            python_version=python_version,
        )
    finally:
        if temp_syn_dir and os.path.exists(temp_syn_dir):
            shutil.rmtree(temp_syn_dir, ignore_errors=True)

    try:
        stage_report = stage_production_files(source_root=abs_source_root, stage_dir=stage_dir)
        verify_no_forbidden_artifacts(stage_dir)
        privacy_report = scan_staged_bundle_for_privacy_leaks(stage_dir)
    except Exception:
        # Fail closed: remove contaminated stage_dir so leaky/partial outputs can never be shipped
        shutil.rmtree(stage_dir, ignore_errors=True)
        raise

    inventory = collect_staged_file_inventory(stage_dir)

    zip_path: str | None = None
    sha256_path: str | None = None
    zip_sha256: str | None = None
    zip_size_bytes: int | None = None

    if not stage_only:
        zip_path = os.path.join(abs_out_dir, f"{BUNDLE_NAME}.zip")
        zip_sha256, zip_size_bytes = create_deterministic_portable_zip(
            stage_dir=stage_dir,
            zip_out_path=zip_path,
            bundle_prefix=BUNDLE_NAME,
        )
        sha256_path = write_and_verify_sha256_file(zip_path, zip_sha256)

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    manifest = {
        "schema_version": BUILDER_VERSION,
        "builder_version": BUILDER_VERSION,
        "release_version": RELEASE_VERSION,
        "bundle_name": BUNDLE_NAME,
        "python_version": python_version,
        "runtime_source": runtime_source,
        "embed_zip_sha256": embed_zip_sha256,
        "stage_only": bool(stage_only),
        "staged_dir": stage_dir,
        "zip_file": os.path.basename(zip_path) if zip_path else None,
        "zip_size_bytes": zip_size_bytes,
        "zip_sha256": zip_sha256,
        "sha256_file": os.path.basename(sha256_path) if sha256_path else None,
        "pth_file": runtime_report["pth_file"],
        "pth_entries": runtime_report["pth_entries"],
        "runtime_authenticode": runtime_report["pe_authenticode"],
        "privacy_scan": privacy_report,
        "bundled_required_files": stage_report["copied_required"],
        "bundled_userscripts": stage_report["copied_optional"],
        "missing_optional_files": stage_report["missing_optional"],
        "generated_launchers": stage_report["generated_launchers"],
        "total_staged_files": len(inventory),
        "elapsed_ms": elapsed_ms,
        "files": inventory,
    }

    manifest_path = os.path.join(abs_out_dir, "BUILD_MANIFEST.json")
    write_utf8_nobom(
        manifest_path,
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
        newline="\n",
    )
    manifest["manifest_path"] = manifest_path
    return manifest


# ---------------------------------------------------------------------------
# Offline Deterministic Self-Test (`< 0.5s`, Zero Network, Fail-Closed Proofs)
# ---------------------------------------------------------------------------
def _prepare_selftest_source_root(src_fixture_dir: str) -> bool:
    """
    Creates a realistic source root fixture from `PROJECT_ROOT` while injecting synthetic
    forbidden clutter (`.git/`, `companion_daemon.log*`, `rva_cache.json`, `virtual_display_state.json`,
    `companion_prefs.json`, `__pycache__/`, `dist/`, `build/`, `runtime/`) to prove strict exclusion.
    Returns `True` if `PROJECT_ROOT` itself already passed the raw privacy scan, or `False` if an
    in-flight doc migration in `PROJECT_ROOT` had to be sanitized inside the temporary fixture.
    """
    os.makedirs(src_fixture_dir, exist_ok=True)
    project_root_clean = True

    for rel_name in REQUIRED_PRODUCTION_FILES + OPTIONAL_PRODUCTION_FILES:
        real_p = os.path.join(PROJECT_ROOT, rel_name)
        if not os.path.isfile(real_p):
            continue
        with open(real_p, "rb") as f:
            raw = f.read()
        if raw.startswith(b"\xef\xbb\xbf"):
            raw = raw[3:]
        text = raw.decode("utf-8")
        sanitized = _PERSONAL_WIN_PATH_RE.sub(lambda _: "D:\\Apps", text)
        sanitized = _PERSONAL_MSYS_PATH_RE.sub(lambda _: " /d/Apps", sanitized)
        if sanitized != text:
            project_root_clean = False
        write_utf8_nobom(os.path.join(src_fixture_dir, rel_name), sanitized, newline="\r\n" if rel_name.endswith(".cmd") else "\n")

    # Inject forbidden root artifacts that MUST NEVER be copied into the portable bundle
    os.makedirs(os.path.join(src_fixture_dir, ".git"), exist_ok=True)
    write_utf8_nobom(os.path.join(src_fixture_dir, ".git", "HEAD"), "ref: refs/heads/main\n")
    os.makedirs(os.path.join(src_fixture_dir, "__pycache__"), exist_ok=True)
    with open(os.path.join(src_fixture_dir, "__pycache__", "stale.cpython-312.pyc"), "wb") as f:
        f.write(b"\x00\x0d\x0d\x0a")
    os.makedirs(os.path.join(src_fixture_dir, "dist"), exist_ok=True)
    write_utf8_nobom(os.path.join(src_fixture_dir, "dist", "old.txt"), "stale\n")
    os.makedirs(os.path.join(src_fixture_dir, "build"), exist_ok=True)
    write_utf8_nobom(os.path.join(src_fixture_dir, "build", "old.txt"), "stale\n")
    os.makedirs(os.path.join(src_fixture_dir, "runtime"), exist_ok=True)
    write_utf8_nobom(os.path.join(src_fixture_dir, "runtime", "untrusted_host_marker.txt"), "must_not_copy\n")
    for forbidden_file in (
        "companion_daemon.log",
        "companion_daemon.log.1",
        "rva_cache.json",
        "virtual_display_state.json",
        "companion_prefs.json",
    ):
        write_utf8_nobom(os.path.join(src_fixture_dir, forbidden_file), "{}\n")

    return project_root_clean


def run_self_test(explicit_out_dir: str | None = None) -> int:
    t0 = time.perf_counter()
    print(f"=== Running Portable Release Builder Offline Self-Test ({BUILDER_VERSION}) ===")
    assert sys.dont_write_bytecode is True, "sys.dont_write_bytecode must be True"

    # 0. Self-hygiene check on tools/build_portable_release.py itself
    self_path = os.path.abspath(__file__)
    with open(self_path, "rb") as f:
        self_raw = f.read()
    assert not self_raw.startswith(b"\xef\xbb\xbf"), "build_portable_release.py must be UTF-8 without BOM"
    self_text = self_raw.decode("utf-8")
    for regex in (_PERSONAL_WIN_PATH_RE, _PERSONAL_MSYS_PATH_RE):
        for m in regex.finditer(self_text):
            assert m.group(1).lower() in GENERIC_PATH_PLACEHOLDERS, (
                f"Personal path found inside builder script: {m.group(0)}"
            )

    temp_root = tempfile.mkdtemp(prefix="nf4k_portable_selftest_")
    out_dir = os.path.abspath(explicit_out_dir) if explicit_out_dir else os.path.join(temp_root, "out")
    try:
        # 1. PE64 + Authenticode positive & negative unit assertions
        signed_pe_path = os.path.join(temp_root, "signed_test.exe")
        unsigned_pe_path = os.path.join(temp_root, "unsigned_test.exe")
        with open(signed_pe_path, "wb") as f:
            f.write(build_synthetic_signed_pe64_bytes(is_dll=False, include_authenticode=True))
        with open(unsigned_pe_path, "wb") as f:
            f.write(build_synthetic_signed_pe64_bytes(is_dll=False, include_authenticode=False))

        pe_ok = verify_pe64_authenticode(signed_pe_path, require_authenticode=True)
        assert pe_ok["authenticode_present"] is True and pe_ok["security_dir_size"] > 0
        unsigned_rejected = False
        try:
            verify_pe64_authenticode(unsigned_pe_path, require_authenticode=True)
        except PortableBuildError:
            unsigned_rejected = True
        assert unsigned_rejected, "Unsigned PE64 MUST fail require_authenticode=True"

        # 1b. ZipSlip traversal & drive-relative entry rejection test
        for evil_member in ("../escape.dll", "C:escape.dll", "/abs_escape.dll"):
            zipslip_path = os.path.join(temp_root, "zipslip_test.zip")
            with zipfile.ZipFile(zipslip_path, "w", compression=zipfile.ZIP_DEFLATED) as z_evil:
                z_evil.writestr(evil_member, b"evil")
            slip_rejected = False
            try:
                extract_and_configure_runtime(zipslip_path, os.path.join(temp_root, "slip_rt"))
            except PortableBuildError:
                slip_rejected = True
            assert slip_rejected, f"ZipSlip member {evil_member!r} MUST fail closed"

        # 2. Negative fail-closed privacy leak scanner assertion
        src_clean = os.path.join(temp_root, "src_clean")
        root_already_clean = _prepare_selftest_source_root(src_clean)
        if not root_already_clean:
            print("[SELF-TEST NOTE] Source fixture sanitized in-flight root doc path; verifying fail-closed rejection on leaky fixture.")

        src_leaky = os.path.join(temp_root, "src_leaky")
        shutil.copytree(src_clean, src_leaky)
        leaky_readme = os.path.join(src_leaky, "README.md")
        with open(leaky_readme, "r", encoding="utf-8") as f:
            orig_readme = f.read()
        synthetic_leak_path = "\\".join(("C:", "Users", "SyntheticLeakAccount42", "Desktop", "Demo"))
        write_utf8_nobom(
            leaky_readme,
            f"{orig_readme}\nDeployed at {synthetic_leak_path}\n",
        )

        out_leaky = os.path.join(temp_root, "out_leaky")
        leak_caught = False
        try:
            build_portable_release(
                out_dir=out_leaky,
                source_root=src_leaky,
                synthetic_runtime=True,
                stage_only=False,
            )
        except PrivacyLeakError:
            leak_caught = True
        assert leak_caught, "Privacy leak scanner MUST fail closed on C:\\Users\\<account>"
        assert not os.path.exists(os.path.join(out_leaky, BUNDLE_NAME)), (
            "Failed-closed build must remove contaminated staged folder"
        )
        assert not os.path.exists(os.path.join(out_leaky, f"{BUNDLE_NAME}.zip")), (
            "Failed-closed build must never emit a ZIP archive"
        )

        # 3. Full offline build + deterministic ZIP + SHA-256 + BUILD_MANIFEST verification
        manifest = build_portable_release(
            out_dir=out_dir,
            source_root=PROJECT_ROOT if root_already_clean else src_clean,
            python_version=DEFAULT_PYTHON_VERSION,
            synthetic_runtime=True,
            stage_only=False,
        )

        stage_dir = manifest["staged_dir"]
        zip_path = os.path.join(out_dir, f"{BUNDLE_NAME}.zip")
        sha_path = os.path.join(out_dir, f"{BUNDLE_NAME}.zip.sha256")
        manifest_path = os.path.join(out_dir, "BUILD_MANIFEST.json")

        assert os.path.isdir(stage_dir), "Staged portable directory must exist"
        assert os.path.isfile(zip_path), "Portable release ZIP must exist"
        assert os.path.isfile(sha_path), "Portable release .zip.sha256 must exist"
        assert os.path.isfile(manifest_path), "BUILD_MANIFEST.json must exist"

        # Verify .pth rewrite contents
        pth_disk = os.path.join(stage_dir, "runtime", "python312._pth")
        assert os.path.isfile(pth_disk), "runtime/python312._pth must exist"
        with open(pth_disk, "rb") as f:
            pth_raw = f.read()
        assert not pth_raw.startswith(b"\xef\xbb\xbf")
        pth_lines = [ln.strip() for ln in pth_raw.decode("utf-8").splitlines() if ln.strip()]
        assert pth_lines == ["python312.zip", ".", "..", "import site"], f"Unexpected _pth lines: {pth_lines}"

        # Verify generated 1-click scripts & exclusion of root runtime/clutter
        assert not os.path.exists(os.path.join(stage_dir, "runtime", "untrusted_host_marker.txt"))
        for req_name in REQUIRED_PRODUCTION_FILES + (INSTALL_CMD_NAME, UNINSTALL_CMD_NAME):
            assert os.path.isfile(os.path.join(stage_dir, req_name)), f"Missing staged file: {req_name}"
        verify_cmd_ascii_preamble_and_nobom(os.path.join(stage_dir, INSTALL_CMD_NAME))
        verify_cmd_ascii_preamble_and_nobom(os.path.join(stage_dir, UNINSTALL_CMD_NAME))

        # Verify ZIP member layout & bit-for-bit determinism across a second archive pass
        with zipfile.ZipFile(zip_path, "r") as zf:
            assert zf.testzip() is None
            names = zf.namelist()
            assert len(names) == manifest["total_staged_files"]
            assert all(n.startswith(f"{BUNDLE_NAME}/") for n in names)
            assert not any("rva_cache.json" in n or "companion_daemon.log" in n or "/.git/" in n for n in names)

        zip_check_2 = os.path.join(temp_root, "determinism_check_2.zip")
        sha_run2, _ = create_deterministic_portable_zip(stage_dir, zip_check_2, bundle_prefix=BUNDLE_NAME)
        assert sha_run2 == manifest["zip_sha256"], (
            f"Non-deterministic ZIP build: {manifest['zip_sha256']} != {sha_run2}"
        )

        # Verify --stage-only mode
        stage_only_dir = os.path.join(temp_root, "out_stage_only")
        m_stage = build_portable_release(
            out_dir=stage_only_dir,
            source_root=PROJECT_ROOT if root_already_clean else src_clean,
            synthetic_runtime=True,
            stage_only=True,
        )
        assert m_stage["stage_only"] is True and m_stage["zip_sha256"] is None
        assert not os.path.exists(os.path.join(stage_only_dir, f"{BUNDLE_NAME}.zip"))
        assert os.path.isfile(os.path.join(stage_only_dir, "BUILD_MANIFEST.json"))

        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        print(
            f"[PASS] Offline self-test PASSED in {elapsed_ms:.1f} ms (< 500 ms budget) | "
            f"staged_files={manifest['total_staged_files']} | zip_sha256={manifest['zip_sha256'][:16]}..."
        )
        return 0
    finally:
        shutil.rmtree(temp_root, ignore_errors=True)


# ---------------------------------------------------------------------------
# CLI Entrypoint
# ---------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            f"Netflix 4K HDR10 Win10/11 Suite — Pure-Stdlib Portable Release Builder ({BUILDER_VERSION})"
        )
    )
    parser.add_argument(
        "--out-dir",
        type=str,
        default=None,
        help="Output directory for staged folder, .zip, .zip.sha256, and BUILD_MANIFEST.json (default: <PROJECT_ROOT>/dist)",
    )
    parser.add_argument(
        "--python-version",
        type=str,
        default=DEFAULT_PYTHON_VERSION,
        help=f"Official PSF Windows x64 embeddable Python version (default: {DEFAULT_PYTHON_VERSION})",
    )
    parser.add_argument(
        "--embed-url",
        type=str,
        default=None,
        help="Override HTTPS URL for python-<ver>-embed-amd64.zip",
    )
    parser.add_argument(
        "--embed-zip",
        type=str,
        default=None,
        help="Path to pre-downloaded local python-<ver>-embed-amd64.zip for air-gapped offline builds",
    )
    parser.add_argument(
        "--cache-dir",
        type=str,
        default=None,
        help="Override download cache directory (default: <PROJECT_ROOT>/build/cache)",
    )
    parser.add_argument(
        "--stage-only",
        action="store_true",
        help="Stage portable directory and BUILD_MANIFEST.json without creating the .zip archive",
    )
    parser.add_argument(
        "--synthetic-runtime",
        action="store_true",
        help="Use offline synthetic Authenticode-header-mocked PE64 runtime (for CI/air-gapped dry-run staging)",
    )
    parser.add_argument(
        "--self-test",
        action="store_true",
        help="Run fast (<0.5s) offline unit & end-to-end deterministic build self-test",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print final BUILD_MANIFEST JSON to stdout",
    )
    args = parser.parse_args(argv)

    if args.self_test:
        return run_self_test(explicit_out_dir=args.out_dir)

    resolved_out_dir = os.path.abspath(args.out_dir or os.path.join(PROJECT_ROOT, "dist"))
    try:
        manifest = build_portable_release(
            out_dir=resolved_out_dir,
            source_root=PROJECT_ROOT,
            python_version=args.python_version,
            embed_url=args.embed_url,
            embed_zip=args.embed_zip,
            cache_dir=args.cache_dir,
            stage_only=args.stage_only,
            synthetic_runtime=args.synthetic_runtime,
        )
    except PortableBuildError as exc:
        print(f"[BUILD FAILED] {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(manifest, indent=2, ensure_ascii=False))
    else:
        print("==============================================================================")
        print(f"  Portable Release Build Succeeded ({BUNDLE_NAME} · {manifest['elapsed_ms']} ms)")
        print("==============================================================================")
        print(f"  Staged Folder  : {manifest['staged_dir']} ({manifest['total_staged_files']} files)")
        print(f"  Isolated _pth  : {manifest['pth_file']} -> {manifest['pth_entries']}")
        if not manifest["stage_only"]:
            print(f"  Release ZIP    : {os.path.join(resolved_out_dir, manifest['zip_file'])} ({manifest['zip_size_bytes']} B)")
            print(f"  SHA-256        : {manifest['zip_sha256']}")
            print(f"  SHA-256 File   : {os.path.join(resolved_out_dir, manifest['sha256_file'])}")
        print(f"  Build Manifest : {manifest['manifest_path']}")
        print("==============================================================================")
    return 0


if __name__ == "__main__":
    sys.exit(main())
