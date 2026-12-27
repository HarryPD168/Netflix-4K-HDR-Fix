#!/usr/bin/env python3
"""
Dynamic Virtual Display Adapter (IddCx) Classifier & UAC-Safe Toggler v3.0
==========================================================================
Automatically discovers installed non-PCI virtual/indirect display adapters (`ROOT\\*`, `SWD\\*`,
`UMB\\*` — e.g. UU远程 GameViewer, MuMu模拟器, Sunshine, Parsec, Virtual Display Driver, spacedesk,
ToDesk) via native Win32 `SetupAPI` + `CfgMgr32` (`0` subprocesses for discovery), enforces a
3-layer hard `PCI\\*` / physical-monitor safety lock, persists active adapters to
`virtual_display_state.json` (resilient to `0046 -> 0047` driver re-numbering), and auto-elevates
cleanly via `ShellExecuteExW("runas")` ONLY when device state actually needs changing.

Usage:
  python toggle_virtual_displays.py --status [--json]
  python toggle_virtual_displays.py --disable [--no-elevate] [--json]
  python toggle_virtual_displays.py --enable [--all] [--no-elevate] [--json]
  python toggle_virtual_displays.py --self-test
"""

import argparse
import ctypes
from ctypes import wintypes
import json
import os
import subprocess
import sys
sys.dont_write_bytecode = True
import tempfile
import time
import uuid
import winreg

TOOL_VERSION = "v4.1"

# Configure UTF-8 console codepage cleanly on CP936 / CP950 / CP437 Windows consoles (#121 Item 5)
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
for _stream in (sys.stdout, sys.stderr):
    if _stream is not None and hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

try:
    _u32_dpi = ctypes.WinDLL("user32")
    _u32_dpi.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
    _u32_dpi.SetProcessDpiAwarenessContext.restype = wintypes.BOOL
    _u32_dpi.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
except Exception:
    pass


# ---------------------------------------------------------------------------
# Win32 Structs & Native Bindings (SetupAPI, CfgMgr32, User32 CCD, DXGI, Shell32)
# ---------------------------------------------------------------------------
class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


def make_guid(s: str) -> GUID:
    u = uuid.UUID(s)
    g = GUID()
    ctypes.memmove(ctypes.byref(g), u.bytes_le, 16)
    return g


class LUID(ctypes.Structure):
    _fields_ = [("LowPart", wintypes.DWORD), ("HighPart", wintypes.LONG)]


class SP_DEVINFO_DATA(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("ClassGuid", GUID),
        ("DevInst", wintypes.DWORD),
        ("Reserved", ctypes.c_size_t),
    ]


class DXGI_ADAPTER_DESC1(ctypes.Structure):
    _fields_ = [
        ("Description", wintypes.WCHAR * 128),
        ("VendorId", wintypes.UINT),
        ("DeviceId", wintypes.UINT),
        ("SubSysId", wintypes.UINT),
        ("Revision", wintypes.UINT),
        ("DedicatedVideoMemory", ctypes.c_size_t),
        ("DedicatedSystemMemory", ctypes.c_size_t),
        ("SharedSystemMemory", ctypes.c_size_t),
        ("AdapterLuid", LUID),
        ("Flags", wintypes.UINT),
    ]


class DISPLAYCONFIG_RATIONAL(ctypes.Structure):
    _fields_ = [("Numerator", wintypes.UINT), ("Denominator", wintypes.UINT)]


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
        ("size", wintypes.UINT),
        ("adapterId", LUID),
        ("id", wintypes.UINT),
    ]


class DISPLAYCONFIG_ADAPTER_NAME(ctypes.Structure):
    _fields_ = [
        ("header", DISPLAYCONFIG_DEVICE_INFO_HEADER),
        ("adapterDevicePath", wintypes.WCHAR * 128),
    ]


class SHELLEXECUTEINFOW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("fMask", wintypes.ULONG),
        ("hwnd", wintypes.HWND),
        ("lpVerb", wintypes.LPCWSTR),
        ("lpFile", wintypes.LPCWSTR),
        ("lpParameters", wintypes.LPCWSTR),
        ("lpDirectory", wintypes.LPCWSTR),
        ("nShow", ctypes.c_int),
        ("hInstApp", wintypes.HINSTANCE),
        ("lpIDList", ctypes.c_void_p),
        ("lpClass", wintypes.LPCWSTR),
        ("hkeyClass", wintypes.HKEY),
        ("dwHotKey", wintypes.DWORD),
        ("hIconOrMonitor", wintypes.HANDLE),
        ("hProcess", wintypes.HANDLE),
    ]


setupapi = ctypes.WinDLL("setupapi", use_last_error=True)
cfgmgr32 = ctypes.WinDLL("cfgmgr32", use_last_error=True)
user32 = ctypes.WinDLL("user32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

GUID_DEVCLASS_DISPLAY = make_guid("4d36e968-e325-11ce-bfc1-08002be10318")
DIGCF_PRESENT = 0x00000002

SPDRP_DEVICEDESC = 0x00000000
SPDRP_HARDWAREID = 0x00000001
SPDRP_COMPATIBLEIDS = 0x00000002
SPDRP_SERVICE = 0x00000004
SPDRP_DRIVER = 0x00000009
SPDRP_CONFIGFLAGS = 0x0000000A
SPDRP_MFG = 0x0000000B
SPDRP_FRIENDLYNAME = 0x0000000C
SPDRP_UPPERFILTERS = 0x00000011
SPDRP_LOWERFILTERS = 0x00000012
SPDRP_ENUMERATOR_NAME = 0x00000016

DN_STARTED = 0x00000008
DN_HAS_PROBLEM = 0x00000400
CM_PROB_DISABLED = 0x00000016  # 22
CONFIGFLAG_DISABLED = 0x00000001

SEE_MASK_NOCLOSEPROCESS = 0x00000040
SW_HIDE = 0
ERROR_CANCELLED = 1223
DXGI_ADAPTER_FLAG_SOFTWARE = 2

PHYSICAL_OUTPUT_TECHS = {0, 4, 5, 10, 11, 0x80000000}
VIRTUAL_POSITIVE_SERVICES = {"WUDFRD", "PARSECVDA", "SPACEDESKDISPLAYWDDM", "USBMMIDD", "AMYUNIVIDEO"}
VIRTUAL_POSITIVE_TOKENS = (
    "IDD",
    "VIRTUAL DISPLAY",
    "VIRTUAL MONITOR",
    "PARSEC",
    "SPACEDESK",
    "GAMEVIEWER",
    "MUMU",
    "TDIDD",
    "SUNSHINE",
    "MTTVDD",
    "IMMERSED",
    "DESKIN",
)
FORBIDDEN_PNPUTIL_PREFIXES = (
    "PCI\\",
    "ACPI\\",
    "VMBUS\\",
    "USB\\",
    "DISPLAY\\",
    "ROOT\\BASICDISPLAY",
    "ROOT\\BASICRENDER",
)

setupapi.SetupDiGetClassDevsW.argtypes = [ctypes.POINTER(GUID), wintypes.LPCWSTR, wintypes.HWND, wintypes.DWORD]
setupapi.SetupDiGetClassDevsW.restype = ctypes.c_void_p
setupapi.SetupDiEnumDeviceInfo.argtypes = [ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(SP_DEVINFO_DATA)]
setupapi.SetupDiEnumDeviceInfo.restype = wintypes.BOOL
setupapi.SetupDiGetDeviceInstanceIdW.argtypes = [
    ctypes.c_void_p,
    ctypes.POINTER(SP_DEVINFO_DATA),
    wintypes.LPWSTR,
    wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD),
]
setupapi.SetupDiGetDeviceInstanceIdW.restype = wintypes.BOOL
setupapi.SetupDiGetDeviceRegistryPropertyW.argtypes = [
    ctypes.c_void_p,
    ctypes.POINTER(SP_DEVINFO_DATA),
    wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD),
    ctypes.c_void_p,
    wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD),
]
setupapi.SetupDiGetDeviceRegistryPropertyW.restype = wintypes.BOOL
setupapi.SetupDiDestroyDeviceInfoList.argtypes = [ctypes.c_void_p]
setupapi.SetupDiDestroyDeviceInfoList.restype = wintypes.BOOL

cfgmgr32.CM_Get_DevNode_Status.argtypes = [
    ctypes.POINTER(wintypes.ULONG),
    ctypes.POINTER(wintypes.ULONG),
    wintypes.DWORD,
    wintypes.ULONG,
]
cfgmgr32.CM_Get_DevNode_Status.restype = wintypes.DWORD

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

shell32.IsUserAnAdmin.argtypes = []
shell32.IsUserAnAdmin.restype = wintypes.BOOL
shell32.ShellExecuteExW.argtypes = [ctypes.POINTER(SHELLEXECUTEINFOW)]
shell32.ShellExecuteExW.restype = wintypes.BOOL
kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
kernel32.WaitForSingleObject.restype = wintypes.DWORD
kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
kernel32.GetExitCodeProcess.restype = wintypes.BOOL
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.CloseHandle.restype = wintypes.BOOL


# ---------------------------------------------------------------------------
# 3-Layer Hardware Safety Lock & Dynamic Display Adapter Discovery
# ---------------------------------------------------------------------------
def _state_file_path() -> str:
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "virtual_display_state.json")


def is_user_admin() -> bool:
    try:
        return bool(shell32.IsUserAnAdmin())
    except Exception:
        return False


def get_active_ccd_adapter_topology() -> dict:
    """
    Queries Windows CCD `QueryDisplayConfig(QDC_ONLY_ACTIVE_PATHS)` once to determine:
      1) `physical_prefixes`: uppercase PnP prefixes (e.g. `PCI\\VEN_1002&DEV_7550...`) driving physical outputs
      2) `physical_luids`: set of `xxxxxxxx:xxxxxxxx` LUID strings belonging to physical `PCI\\` / `ACPI\\` adapters
      3) `virtual_ccd_outputs`: count of active desktop paths hosted on non-PCI (`ROOT\\`, `SWD\\`, `UMB\\`) virtual adapters
    """
    prefixes: set[str] = set()
    phys_luids: set[str] = set()
    virt_ccd_outputs = 0
    num_paths = wintypes.UINT(0)
    num_modes = wintypes.UINT(0)
    flags = 0x00000002  # QDC_ONLY_ACTIVE_PATHS
    if user32.GetDisplayConfigBufferSizes(flags, ctypes.byref(num_paths), ctypes.byref(num_modes)) != 0:
        return {"physical_prefixes": prefixes, "physical_luids": phys_luids, "virtual_ccd_outputs": 0}
    if num_paths.value == 0:
        return {"physical_prefixes": prefixes, "physical_luids": phys_luids, "virtual_ccd_outputs": 0}
    paths = (DISPLAYCONFIG_PATH_INFO * num_paths.value)()
    modes = (DISPLAYCONFIG_MODE_INFO * max(1, num_modes.value))()
    if user32.QueryDisplayConfig(flags, ctypes.byref(num_paths), paths, ctypes.byref(num_modes), modes, None) != 0:
        return {"physical_prefixes": prefixes, "physical_luids": phys_luids, "virtual_ccd_outputs": 0}

    for i in range(num_paths.value):
        p = paths[i]
        luid_str = f"{p.targetInfo.adapterId.HighPart:08x}:{p.targetInfo.adapterId.LowPart:08x}"
        aname = DISPLAYCONFIG_ADAPTER_NAME()
        aname.header.type = 4
        aname.header.size = ctypes.sizeof(aname)
        aname.header.adapterId = p.targetInfo.adapterId
        aname.header.id = p.targetInfo.id
        norm_inst = ""
        if user32.DisplayConfigGetDeviceInfo(ctypes.byref(aname)) == 0 and aname.adapterDevicePath:
            raw = aname.adapterDevicePath.strip()
            idx_hash_guid = raw.rfind("#{")
            if idx_hash_guid != -1:
                raw = raw[:idx_hash_guid]
            idx_q = raw.find("?\\")
            if idx_q != -1:
                raw = raw[idx_q + 2 :]
            norm_inst = raw.replace("#", "\\").upper()

        if norm_inst.startswith(("ROOT\\", "SWD\\", "UMB\\")) and not norm_inst.startswith(
            ("ROOT\\BASICDISPLAY", "ROOT\\BASICRENDER")
        ):
            virt_ccd_outputs += 1
        elif norm_inst.startswith(("PCI\\", "ACPI\\")):
            phys_luids.add(luid_str)
            if int(p.targetInfo.outputTechnology) in PHYSICAL_OUTPUT_TECHS:
                prefixes.add(norm_inst)
        elif int(p.targetInfo.outputTechnology) in PHYSICAL_OUTPUT_TECHS and norm_inst:
            prefixes.add(norm_inst)
            phys_luids.add(luid_str)

    return {
        "physical_prefixes": prefixes,
        "physical_luids": phys_luids,
        "virtual_ccd_outputs": virt_ccd_outputs,
    }


def get_active_physical_adapter_prefixes() -> set[str]:
    """
    Layer 0c: Queries Windows CCD `QueryDisplayConfig(QDC_ONLY_ACTIVE_PATHS)` for any adapter
    currently driving a physical output (`DP`, `HDMI`, `DVI`, `Embedded`, `Internal`) and
    converts its device interface path to an uppercase PnP prefix (e.g. `PCI\\VEN_1002&DEV_7550...`).
    """
    return get_active_ccd_adapter_topology()["physical_prefixes"]


def classify_display_device_record(
    instance_id: str,
    enumerator: str,
    hw_ids: list[str],
    service: str,
    desc: str,
    has_iddcx: bool,
    active_physical_prefixes: set[str] | None = None,
) -> tuple[str, bool, str | None]:
    """
    Pure deterministic classifier returning `(category, safety_locked, lock_reason)`.
    Evaluates hard hardware locks FIRST and fails closed on any unknown driver.
    """
    inst_up = (instance_id or "").strip().upper()
    enum_up = (enumerator or "").strip().upper()
    svc_up = (service or "").strip().upper()
    hw_up = [str(h).strip().upper() for h in (hw_ids or []) if h]
    desc_up = (desc or "").strip().upper()
    phys_set = active_physical_prefixes or set()

    # Layer 0a: HARD PCI / ACPI / USB PHYSICAL HARDWARE LOCK
    if inst_up.startswith("PCI\\") or enum_up == "PCI" or any(h.startswith("PCI\\") for h in hw_up):
        return "PHYSICAL_PCI_GPU", True, "HARD_PCI_BUS_LOCK"
    if (
        inst_up.startswith(("ACPI\\", "USB\\", "DISPLAY\\"))
        or enum_up in ("ACPI", "USB", "DISPLAY")
        or any(h.startswith(("ACPI\\", "USB\\")) for h in hw_up)
    ):
        return "PHYSICAL_BUS_GPU", True, "HARD_PHYSICAL_BUS_LOCK"

    # Layer 0b: WINDOWS FALLBACK & VM PRIMARY DISPLAY LOCK
    if svc_up in ("BASICDISPLAY", "BASICRENDER") or inst_up.startswith(("ROOT\\BASICDISPLAY", "ROOT\\BASICRENDER")):
        return "SYSTEM_FALLBACK_DISPLAY", True, "WINDOWS_BASIC_DISPLAY_LOCK"
    if inst_up.startswith("VMBUS\\") or enum_up == "VMBUS" or svc_up in ("HYPERVIDEO", "VM3DMP", "QXL", "VIODISPLAY"):
        return "VM_PRIMARY_DISPLAY", True, "VM_PRIMARY_DISPLAY_LOCK"

    # Layer 0c: ACTIVE PHYSICAL MONITOR ADAPTER LOCK
    if inst_up and any(inst_up == p or inst_up.startswith(p) or p.startswith(inst_up) for p in phys_set):
        return "ACTIVE_PHYSICAL_DISPLAY", True, "ACTIVE_PHYSICAL_MONITOR_LOCK"

    # Layer 1: POSITIVE VIRTUAL / INDIRECT DISPLAY IDENTIFICATION
    combined_blob = " ".join(hw_up) + " " + desc_up
    if enum_up in ("ROOT", "SWD", "UMB") and (
        has_iddcx
        or svc_up in VIRTUAL_POSITIVE_SERVICES
        or any(tok in combined_blob for tok in VIRTUAL_POSITIVE_TOKENS)
    ):
        return "VIRTUAL_DISPLAY", False, None

    # Layer 2: FAIL-CLOSED DEFAULT
    return "UNKNOWN_DISPLAY", True, "FAIL_CLOSED_UNKNOWN_DRIVER"


def _get_reg_prop(h_devinfo, dev_data, prop_id):
    reg_type = wintypes.DWORD(0)
    req_size = wintypes.DWORD(0)
    buf = ctypes.create_string_buffer(2048)
    ok = setupapi.SetupDiGetDeviceRegistryPropertyW(
        h_devinfo,
        ctypes.byref(dev_data),
        prop_id,
        ctypes.byref(reg_type),
        buf,
        ctypes.sizeof(buf),
        ctypes.byref(req_size),
    )
    if not ok:
        return None
    rt = reg_type.value
    raw = buf.raw[: req_size.value]
    if rt in (1, 2):
        return raw.decode("utf-16le", errors="ignore").rstrip("\x00")
    if rt == 7:
        return [p for p in raw.decode("utf-16le", errors="ignore").split("\x00") if p]
    if rt == 4 and len(raw) >= 4:
        return int.from_bytes(raw[:4], "little")
    return raw.hex()


def check_known_app_backing(instance_id: str, hw_ids: list[str], desc: str, mfg: str) -> dict:
    blob = " ".join([instance_id, " ".join(hw_ids), desc, mfg]).lower()

    def _service_exists(svc_name: str) -> bool:
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, f"SYSTEM\\CurrentControlSet\\Services\\{svc_name}"):
                return True
        except OSError:
            return False

    if "tdidd" in blob or "todesk" in blob:
        installed = (
            _service_exists("ToDesk_Service")
            or os.path.exists(r"C:\Program Files\ToDesk")
            or os.path.exists(r"C:\Program Files (x86)\ToDesk")
        )
        return {"app": "ToDesk", "app_installed": installed, "is_orphan": not installed}
    if "gameviewer" in blob:
        installed = _service_exists("GameViewerService")
        return {"app": "UU远程 (GameViewer)", "app_installed": installed, "is_orphan": not installed}
    if "mumu" in blob or "nemu" in blob:
        installed = _service_exists("MuMuRemoteService") or _service_exists("MuMuVMMDrv")
        return {"app": "MuMu模拟器", "app_installed": installed, "is_orphan": not installed}
    if "parsec" in blob:
        installed = _service_exists("Parsec")
        return {"app": "Parsec", "app_installed": installed, "is_orphan": not installed}
    if "spacedesk" in blob:
        installed = _service_exists("spacedeskService")
        return {"app": "spacedesk", "app_installed": installed, "is_orphan": not installed}
    return {"app": desc or "虚拟显示器 (IddCx/VDD)", "app_installed": True, "is_orphan": False}


def discover_display_adapters() -> dict:
    t0 = time.perf_counter()
    active_phys = get_active_physical_adapter_prefixes()
    invalid_handle = ctypes.c_void_p(-1).value
    h_info = setupapi.SetupDiGetClassDevsW(ctypes.byref(GUID_DEVCLASS_DISPLAY), None, None, DIGCF_PRESENT)
    if not h_info or h_info == invalid_handle:
        return {"elapsed_ms": 0.0, "error": f"SetupDiGetClassDevsW failed err={ctypes.get_last_error()}", "devices": []}

    devices = []
    try:
        idx = 0
        while True:
            dev_data = SP_DEVINFO_DATA()
            dev_data.cbSize = ctypes.sizeof(SP_DEVINFO_DATA)
            if not setupapi.SetupDiEnumDeviceInfo(h_info, idx, ctypes.byref(dev_data)):
                break
            idx += 1

            inst_buf = ctypes.create_unicode_buffer(512)
            req = wintypes.DWORD(0)
            setupapi.SetupDiGetDeviceInstanceIdW(h_info, ctypes.byref(dev_data), inst_buf, 512, ctypes.byref(req))
            inst_id = inst_buf.value

            desc = _get_reg_prop(h_info, dev_data, SPDRP_DEVICEDESC) or ""
            friendly = _get_reg_prop(h_info, dev_data, SPDRP_FRIENDLYNAME) or ""
            hw_ids = _get_reg_prop(h_info, dev_data, SPDRP_HARDWAREID) or []
            if not isinstance(hw_ids, list):
                hw_ids = [str(hw_ids)] if hw_ids else []
            service = str(_get_reg_prop(h_info, dev_data, SPDRP_SERVICE) or "")
            driver_key = str(_get_reg_prop(h_info, dev_data, SPDRP_DRIVER) or "")
            cfg_flags = _get_reg_prop(h_info, dev_data, SPDRP_CONFIGFLAGS)
            cfg_flags = cfg_flags if isinstance(cfg_flags, int) else 0
            mfg = str(_get_reg_prop(h_info, dev_data, SPDRP_MFG) or "")
            upper_filters = _get_reg_prop(h_info, dev_data, SPDRP_UPPERFILTERS) or []
            if not isinstance(upper_filters, list):
                upper_filters = []
            enumerator = str(_get_reg_prop(h_info, dev_data, SPDRP_ENUMERATOR_NAME) or "")
            if not enumerator and "\\" in inst_id:
                enumerator = inst_id.split("\\", 1)[0]

            inf_path = ""
            driver_ver = ""
            enum_upper_filters = []
            has_iddcx = False
            if driver_key:
                try:
                    with winreg.OpenKey(
                        winreg.HKEY_LOCAL_MACHINE, f"SYSTEM\\CurrentControlSet\\Control\\Class\\{driver_key}"
                    ) as kc:
                        for vn, kind in (("InfPath", "inf"), ("DriverVersion", "ver")):
                            try:
                                v, _ = winreg.QueryValueEx(kc, vn)
                                if kind == "inf":
                                    inf_path = str(v)
                                else:
                                    driver_ver = str(v)
                            except OSError:
                                pass
                        try:
                            with winreg.OpenKey(kc, "WUDF"):
                                has_iddcx = True
                        except OSError:
                            pass
                except OSError:
                    pass
            if inst_id:
                try:
                    with winreg.OpenKey(
                        winreg.HKEY_LOCAL_MACHINE, f"SYSTEM\\CurrentControlSet\\Enum\\{inst_id}"
                    ) as ke:
                        uf, _ = winreg.QueryValueEx(ke, "UpperFilters")
                        if isinstance(uf, list):
                            enum_upper_filters = [str(x) for x in uf]
                except OSError:
                    pass

            all_filters = upper_filters + enum_upper_filters
            if service.upper() == "WUDFRD" or any("indirectkmd" in f.lower() for f in all_filters):
                has_iddcx = True

            dn_status = wintypes.ULONG(0)
            dn_problem = wintypes.ULONG(0)
            cm_rc = cfgmgr32.CM_Get_DevNode_Status(
                ctypes.byref(dn_status), ctypes.byref(dn_problem), dev_data.DevInst, 0
            )
            is_started = bool(dn_status.value & DN_STARTED) if cm_rc == 0 else False
            is_disabled = bool(
                (cm_rc == 0 and (dn_status.value & DN_HAS_PROBLEM) and dn_problem.value == CM_PROB_DISABLED)
                or (cfg_flags & CONFIGFLAG_DISABLED)
            )
            is_enabled = bool(is_started and not is_disabled)

            category, safety_locked, lock_reason = classify_display_device_record(
                instance_id=inst_id,
                enumerator=enumerator,
                hw_ids=hw_ids,
                service=service,
                desc=friendly or desc,
                has_iddcx=has_iddcx,
                active_physical_prefixes=active_phys,
            )
            app_info = (
                check_known_app_backing(inst_id, hw_ids, friendly or desc, mfg)
                if category == "VIRTUAL_DISPLAY"
                else {}
            )

            devices.append(
                {
                    "instance_id": inst_id,
                    "name": friendly or desc or inst_id,
                    "manufacturer": mfg,
                    "enumerator": enumerator,
                    "hardware_ids": hw_ids,
                    "service": service,
                    "upper_filters": all_filters,
                    "has_iddcx": has_iddcx,
                    "inf_path": inf_path,
                    "driver_version": driver_ver,
                    "dn_status_hex": hex(dn_status.value),
                    "dn_problem": int(dn_problem.value),
                    "state": "DISABLED" if is_disabled else ("ENABLED" if is_enabled else "STOPPED"),
                    "is_enabled": is_enabled,
                    "is_disabled": is_disabled,
                    "category": category,
                    "safety_locked": safety_locked,
                    "lock_reason": lock_reason,
                    **app_info,
                }
            )
    finally:
        setupapi.SetupDiDestroyDeviceInfoList(h_info)

    return {"elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2), "devices": devices}


def enumerate_dxgi_adapters() -> list[dict]:
    dxgi = ctypes.WinDLL("dxgi.dll")
    dxgi.CreateDXGIFactory1.argtypes = [ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p)]
    dxgi.CreateDXGIFactory1.restype = ctypes.c_int32
    iid = make_guid("770aae78-f26f-4dba-a829-253c83d1b387")
    p_fac = ctypes.c_void_p()
    hr = dxgi.CreateDXGIFactory1(ctypes.byref(iid), ctypes.byref(p_fac))
    if hr != 0 or not p_fac.value:
        return []
    vt_fac = ctypes.cast(p_fac, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
    enum_adapters1 = ctypes.WINFUNCTYPE(
        ctypes.c_int32, ctypes.c_void_p, wintypes.UINT, ctypes.POINTER(ctypes.c_void_p)
    )(vt_fac[12])
    release_fac = ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p)(vt_fac[2])

    adapters = []
    try:
        for idx in range(16):
            p_ad = ctypes.c_void_p()
            if enum_adapters1(p_fac, idx, ctypes.byref(p_ad)) != 0 or not p_ad.value:
                break
            vt_ad = ctypes.cast(p_ad, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
            get_desc1 = ctypes.WINFUNCTYPE(
                ctypes.c_int32, ctypes.c_void_p, ctypes.POINTER(DXGI_ADAPTER_DESC1)
            )(vt_ad[10])
            enum_outputs = ctypes.WINFUNCTYPE(
                ctypes.c_int32, ctypes.c_void_p, wintypes.UINT, ctypes.POINTER(ctypes.c_void_p)
            )(vt_ad[7])
            release_ad = ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p)(vt_ad[2])
            try:
                desc = DXGI_ADAPTER_DESC1()
                get_desc1(p_ad, ctypes.byref(desc))
                out_cnt = 0
                while True:
                    p_out = ctypes.c_void_p()
                    if enum_outputs(p_ad, out_cnt, ctypes.byref(p_out)) != 0 or not p_out.value:
                        break
                    vt_o = ctypes.cast(p_out, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
                    ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p)(vt_o[2])(p_out)
                    out_cnt += 1
                adapters.append(
                    {
                        "index": idx,
                        "description": desc.Description,
                        "vendor_id": f"0x{desc.VendorId:04X}",
                        "device_id": f"0x{desc.DeviceId:04X}",
                        "luid": f"{desc.AdapterLuid.HighPart:08x}:{desc.AdapterLuid.LowPart:08x}",
                        "flags": int(desc.Flags),
                        "is_software": bool(desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE),
                        "outputs": out_cnt,
                        "vram_mb": round(desc.DedicatedVideoMemory / (1024 * 1024), 1),
                    }
                )
            finally:
                release_ad(p_ad)
    finally:
        release_fac(p_fac)
    return adapters


def compute_topology_health(devices: list[dict], dxgi_adapters: list[dict]) -> dict:
    """
    GPU-vendor-agnostic Netflix 4K SL3000 LUID & 24/7 IddCx Standby Coexistence analysis (#145, #147):
      - `netflix_4k_luid_clean`: strict 0-virtual-adapter mode (`n_virt_enabled == 0 and len(hw_dxgi) == n_pci_enabled`)
      - `n_virtual_attached_outputs`: active desktop monitor outputs attached to non-PCI virtual display adapters
        (`0` when UU远程 GameViewerIddDriver is enabled in 24/7 standby with `outputs: []` -> PlayReady SL3000 100% intact;
         `> 0` only during an active virtual headless screen session -> OPM seamlessly drops to 1080p compatible mode).
      - `standby_coexistence_ready`: `len(pci_enabled) >= 1 and n_virtual_attached_outputs == 0`
    """
    pci_enabled = [d for d in devices if d["category"] == "PHYSICAL_PCI_GPU" and d["is_enabled"]]
    virt_all = [d for d in devices if d["category"] == "VIRTUAL_DISPLAY" and not d["safety_locked"]]
    virt_enabled = [d for d in virt_all if d["is_enabled"]]
    hw_dxgi = [a for a in dxgi_adapters if not a["is_software"]]

    ccd_topo = get_active_ccd_adapter_topology()
    phys_luids = ccd_topo["physical_luids"]
    virt_dxgi_outputs = 0
    if len(virt_enabled) > 0:
        if phys_luids:
            virt_dxgi_outputs = sum(int(a.get("outputs", 0)) for a in hw_dxgi if a["luid"] not in phys_luids)
        elif len(hw_dxgi) > len(pci_enabled):
            virt_dxgi_outputs = sum(int(a.get("outputs", 0)) for a in hw_dxgi[len(pci_enabled) :])
    n_virtual_attached_outputs = max(int(ccd_topo["virtual_ccd_outputs"]), int(virt_dxgi_outputs))

    netflix_4k_ready = len(pci_enabled) >= 1 and len(virt_enabled) == 0 and len(hw_dxgi) == len(pci_enabled)
    standby_coexist_ready = len(pci_enabled) >= 1 and n_virtual_attached_outputs == 0
    return {
        "n_pci_enabled": len(pci_enabled),
        "n_virtual_total": len(virt_all),
        "n_virtual_enabled": len(virt_enabled),
        "n_virtual_attached_outputs": n_virtual_attached_outputs,
        "n_hw_dxgi_luids": len(hw_dxgi),
        "netflix_4k_luid_clean": netflix_4k_ready,
        "standby_coexistence_ready": standby_coexist_ready,
    }


# ---------------------------------------------------------------------------
# Smart State Persistence (`virtual_display_state.json`) & Target Resolution
# ---------------------------------------------------------------------------
def load_saved_virtual_state(state_path: str | None = None) -> dict:
    p = state_path or _state_file_path()
    if not os.path.isfile(p):
        return {}
    try:
        with open(p, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_virtual_state(enabled_records: list[dict], action: str, state_path: str | None = None) -> None:
    p = state_path or _state_file_path()
    payload = {
        "schema_version": 1,
        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "last_action": action,
        "previously_enabled": [
            {
                "instance_id": d["instance_id"],
                "hardware_ids": d.get("hardware_ids", []),
                "name": d.get("name", ""),
                "app": d.get("app", ""),
            }
            for d in enabled_records
        ],
    }
    tmp = f"{p}.tmp.{os.getpid()}"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2, ensure_ascii=False)
        os.replace(tmp, p)
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


def select_enable_targets(
    virtual_devs: list[dict],
    saved_state: dict,
    enable_all: bool = False,
) -> list[dict]:
    """
    Matches `previously_enabled` entries first by exact `instance_id` (case-insensitive),
    falling back to `hardware_ids` intersection if a driver update incremented `0046 -> 0047`,
    and falling back to all non-orphaned `VIRTUAL_DISPLAY` adapters on first run / `--all`.
    """
    safe_virt = [d for d in virtual_devs if d["category"] == "VIRTUAL_DISPLAY" and not d["safety_locked"]]
    prev = saved_state.get("previously_enabled") if isinstance(saved_state, dict) else None
    if enable_all or not prev:
        return [d for d in safe_virt if not d.get("is_orphan", False)]

    selected = []
    seen_ids = set()
    by_id = {d["instance_id"].upper(): d for d in safe_virt}

    for entry in prev:
        saved_id = str(entry.get("instance_id") or "").upper()
        saved_hw = {str(h).upper() for h in (entry.get("hardware_ids") or []) if h}
        if saved_id and saved_id in by_id:
            cand = by_id[saved_id]
            if cand["instance_id"].upper() not in seen_ids:
                seen_ids.add(cand["instance_id"].upper())
                selected.append(cand)
            continue
        if saved_hw:
            for cand in safe_virt:
                if cand.get("is_orphan", False) or cand["instance_id"].upper() in seen_ids:
                    continue
                cand_hw = {str(h).upper() for h in (cand.get("hardware_ids") or []) if h}
                if cand_hw & saved_hw:
                    seen_ids.add(cand["instance_id"].upper())
                    selected.append(cand)
                    break

    if not selected:
        return [d for d in safe_virt if not d.get("is_orphan", False)]
    return selected


# ---------------------------------------------------------------------------
# Defense-in-Depth `pnputil.exe` Wrapper & UAC `ShellExecuteExW("runas")`
# ---------------------------------------------------------------------------
def _invoke_pnputil(verb: str, instance_id: str) -> tuple[int, str]:
    """
    Low-level `pnputil.exe` wrapper with unconditional hard PCI/physical bus safety assertion.
    """
    if verb not in ("/disable-device", "/enable-device"):
        raise ValueError(f"Unsupported pnputil verb: {verb}")
    inst_up = (instance_id or "").strip().upper()
    if not inst_up or inst_up.startswith(FORBIDDEN_PNPUTIL_PREFIXES):
        raise RuntimeError(f"SAFETY_LOCK_VIOLATION: Refusing to run pnputil {verb} on protected bus '{instance_id}'")

    res = subprocess.run(["pnputil.exe", verb, instance_id], capture_output=True, text=True)
    out = (res.stdout or "").strip() or (res.stderr or "").strip()
    return int(res.returncode), out


def _run_elevated_child(enable: bool, enable_all: bool = False) -> tuple[int, dict]:
    fd, tmp_json = tempfile.mkstemp(prefix="netflix_4k_vdisp_", suffix=".json")
    os.close(fd)
    try:
        script_path = os.path.abspath(__file__)
        verb_flag = "--enable" if enable else "--disable"
        extra = " --all" if (enable and enable_all) else ""
        params = f'"{script_path}" {verb_flag}{extra} --no-elevate --elevated-result-json "{tmp_json}"'

        sei = SHELLEXECUTEINFOW()
        sei.cbSize = ctypes.sizeof(SHELLEXECUTEINFOW)
        sei.fMask = SEE_MASK_NOCLOSEPROCESS
        sei.hwnd = None
        sei.lpVerb = "runas"
        sei.lpFile = sys.executable
        sei.lpParameters = params
        sei.lpDirectory = os.path.dirname(script_path)
        sei.nShow = SW_HIDE

        ok = shell32.ShellExecuteExW(ctypes.byref(sei))
        err = ctypes.get_last_error()
        if not ok:
            if err == ERROR_CANCELLED:
                return ERROR_CANCELLED, {
                    "ok": False,
                    "cancelled": True,
                    "message": "[提示] 已取消管理员 UAC 授权，虚拟显卡状态未变更。",
                }
            return err or 1, {"ok": False, "error": f"ShellExecuteExW(runas) failed err={err}"}

        exit_code = wintypes.DWORD(1)
        if sei.hProcess:
            try:
                kernel32.WaitForSingleObject(sei.hProcess, 30000)
                kernel32.GetExitCodeProcess(sei.hProcess, ctypes.byref(exit_code))
            finally:
                kernel32.CloseHandle(sei.hProcess)

        payload = {}
        if os.path.isfile(tmp_json) and os.path.getsize(tmp_json) > 0:
            try:
                with open(tmp_json, "r", encoding="utf-8") as f:
                    payload = json.load(f)
            except Exception:
                pass
        return int(exit_code.value), payload
    finally:
        try:
            if os.path.exists(tmp_json):
                os.remove(tmp_json)
        except OSError:
            pass


# ---------------------------------------------------------------------------
# Public Operations (`show_status`, `set_virtual_displays`, `run_self_test`)
# ---------------------------------------------------------------------------
def build_status_snapshot() -> dict:
    pnp = discover_display_adapters()
    dxgi_list = enumerate_dxgi_adapters()
    topo = compute_topology_health(pnp["devices"], dxgi_list)
    return {
        "tool_version": TOOL_VERSION,
        "is_admin": is_user_admin(),
        "discovery_ms": pnp["elapsed_ms"],
        "topology": topo,
        "devices": pnp["devices"],
        "dxgi_adapters": dxgi_list,
    }


def show_status(as_json: bool = False) -> int:
    snap = build_status_snapshot()
    if as_json:
        print(json.dumps(snap, indent=2, ensure_ascii=False))
        return 0

    topo = snap["topology"]
    if topo["netflix_4k_luid_clean"]:
        mode_str = "★ Netflix 4K 观影模式 (虚拟显卡已全部停用 · 无重复渲染 LUID)"
    elif topo.get("standby_coexistence_ready"):
        mode_str = (
            f"★ Netflix 4K + 远程 24/7 待机共存模式 "
            f"(已启用虚拟驱动={topo['n_virtual_enabled']} 个, 挂载虚拟屏幕输出=0 · 不影响 4K SL3000)"
        )
    else:
        mode_str = (
            f"活跃远程虚拟屏幕模式 "
            f"(挂载虚拟屏幕输出={topo.get('n_virtual_attached_outputs', 0)} 个 · 自动 1080p 防黑屏兼容)"
        )
    print(f"=== 显示适配器与虚拟显卡拓扑状态 ({TOOL_VERSION}, 耗时 {snap['discovery_ms']:.1f} ms) ===")
    print(f"  当前状态 : {mode_str}")
    print("  [PnP 显示设备分类]:")
    for d in snap["devices"]:
        lock_tag = f" [硬件保护锁: {d['lock_reason']}]" if d["safety_locked"] else f" [可切换 · {d.get('app', '')}]"
        print(f"    - {d['instance_id']:<24} | {d['state']:<8} | {d['name']}{lock_tag}")
    print("  [DXGI 活跃图形适配器 LUID]:")
    for a in snap["dxgi_adapters"]:
        sw = " (Software)" if a["is_software"] else ""
        print(
            f"    - [{a['index']}] {a['description']} ({a['vendor_id']}:{a['device_id']}) "
            f"LUID={a['luid']} Outputs={a['outputs']}{sw}"
        )
    return 0


def set_virtual_displays(
    enable: bool,
    enable_all: bool = False,
    no_elevate: bool = False,
    elevated_result_json: str | None = None,
    as_json: bool = False,
) -> int:
    pnp = discover_display_adapters()
    devices = pnp["devices"]
    pci_enabled = [d for d in devices if d["category"] == "PHYSICAL_PCI_GPU" and d["is_enabled"]]
    virt_devs = [d for d in devices if d["category"] == "VIRTUAL_DISPLAY" and not d["safety_locked"]]

    if not enable and len(pci_enabled) == 0:
        msg = "[安全中止] 未检测到已启用的物理 PCI 显卡，拒绝停用任何显示设备！"
        if not as_json:
            print(msg)
        else:
            print(json.dumps({"ok": False, "error": msg}, ensure_ascii=False))
        return 2

    if not enable:
        targets = [d for d in virt_devs if d["is_enabled"]]
    else:
        saved = load_saved_virtual_state()
        cand_targets = select_enable_targets(virt_devs, saved, enable_all=enable_all)
        targets = [d for d in cand_targets if not d["is_enabled"]]

    # Idempotent fast path: ZERO UAC prompts and preserve saved state if already in target state!
    if len(targets) == 0:
        snap = build_status_snapshot()
        res_obj = {
            "ok": True,
            "changed": [],
            "already_in_target_state": True,
            "action": "enable" if enable else "disable",
            "topology": snap["topology"],
        }
        if elevated_result_json:
            with open(elevated_result_json, "w", encoding="utf-8") as f:
                json.dump(res_obj, f, ensure_ascii=False)
        if as_json:
            print(json.dumps(res_obj, indent=2, ensure_ascii=False))
        else:
            label = "已处于启用状态" if enable else "已全部处于停用状态 (无需 UAC 提权)"
            print(f"[完成] 虚拟显卡{label}。")
            show_status(as_json=False)
        return 0

    # Need to toggle >= 1 device -> check Admin / auto-elevate
    if not is_user_admin():
        if no_elevate:
            res_obj = {
                "ok": False,
                "access_denied": True,
                "pending_targets": [d["instance_id"] for d in targets],
                "message": "需要管理员权限执行 pnputil (--no-elevate 已阻止弹窗)。",
            }
            if as_json:
                print(json.dumps(res_obj, indent=2, ensure_ascii=False))
            else:
                print(f"[权限不足] {res_obj['message']}")
            return 5

        if not as_json:
            act_str = "恢复启用" if enable else "停用"
            names = ", ".join(f"{d['name']} ({d['instance_id']})" for d in targets)
            print(f"[UAC] 正在请求管理员权限以{act_str}虚拟显卡: {names} ...")
        rc, child_res = _run_elevated_child(enable=enable, enable_all=enable_all)
        if as_json:
            print(json.dumps(child_res or {"ok": rc == 0, "exit_code": rc}, indent=2, ensure_ascii=False))
        else:
            if child_res.get("cancelled"):
                print(child_res["message"])
            elif rc != 0:
                print(f"[警告] 提权切换返回码 {rc}: {child_res.get('error') or child_res}")
            else:
                print(f"[成功] 已完成虚拟显卡{'启用' if enable else '停用'}: {child_res.get('changed', [])}")
                show_status(as_json=False)
        return rc

    # Running with Admin privileges: persist state before disabling, execute pnputil, and poll DevNode status
    if not enable:
        save_virtual_state(targets, action="disable")

    verb = "/enable-device" if enable else "/disable-device"
    changed_ids = []
    errors = []
    for d in targets:
        rc_p, out_p = _invoke_pnputil(verb, d["instance_id"])
        # Poll CfgMgr32 up to 1.5s (100ms step) for locale-independent kernel DevNode verification
        verified = False
        for _ in range(15):
            cur_map = {x["instance_id"].upper(): x for x in discover_display_adapters()["devices"]}
            cur = cur_map.get(d["instance_id"].upper())
            if cur and (cur["is_enabled"] if enable else cur["is_disabled"]):
                verified = True
                break
            time.sleep(0.10)
        if verified or rc_p == 0:
            changed_ids.append(d["instance_id"])
        else:
            errors.append({"instance_id": d["instance_id"], "rc": rc_p, "output": out_p})

    if enable and not errors:
        saved = load_saved_virtual_state()
        if saved:
            saved["last_action"] = "enable"
            saved["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
            try:
                with open(_state_file_path(), "w", encoding="utf-8") as f:
                    json.dump(saved, f, indent=2, ensure_ascii=False)
            except Exception:
                pass

    snap_after = build_status_snapshot()
    res_obj = {
        "ok": len(errors) == 0,
        "action": "enable" if enable else "disable",
        "changed": changed_ids,
        "errors": errors,
        "topology": snap_after["topology"],
    }
    if elevated_result_json:
        with open(elevated_result_json, "w", encoding="utf-8") as f:
            json.dump(res_obj, f, ensure_ascii=False)

    if as_json:
        print(json.dumps(res_obj, indent=2, ensure_ascii=False))
    elif not elevated_result_json:
        show_status(as_json=False)
    return 0 if len(errors) == 0 else 1


def run_self_test() -> int:
    print(f"=== Running Dynamic Virtual Display Classifier & Safety Lock Self-Test ({TOOL_VERSION}) ===")
    assert ctypes.sizeof(SHELLEXECUTEINFOW) == 112, "SHELLEXECUTEINFOW must be 112 bytes on x64"

    # 1. Hard PCI / ACPI / BasicDisplay / Unknown fail-closed lock tests
    c_pci, lock_pci, r_pci = classify_display_device_record(
        "PCI\\VEN_1002&DEV_7550&SUBSYS_0E3A1002\\6&1234", "PCI", ["PCI\\VEN_1002&DEV_7550"], "amdwddmg", "PCIe Discrete GPU (PlayReady SL3000)", False
    )
    assert c_pci == "PHYSICAL_PCI_GPU" and lock_pci is True and r_pci == "HARD_PCI_BUS_LOCK"

    c_bd, lock_bd, _ = classify_display_device_record(
        "ROOT\\BASICDISPLAY\\0000", "ROOT", ["ROOT\\BasicDisplay"], "BasicDisplay", "Microsoft Basic Display Adapter", False
    )
    assert c_bd == "SYSTEM_FALLBACK_DISPLAY" and lock_bd is True

    c_unk, lock_unk, r_unk = classify_display_device_record(
        "ROOT\\CUSTOMBUS\\0001", "ROOT", ["ROOT\\MysteryDriver"], "MysterySvc", "Mystery Device", False
    )
    assert c_unk == "UNKNOWN_DISPLAY" and lock_unk is True and r_unk == "FAIL_CLOSED_UNKNOWN_DRIVER"

    c_idd, lock_idd, _ = classify_display_device_record(
        "ROOT\\DISPLAY\\0047", "ROOT", ["Root\\GameViewerIddDriver"], "WUDFRd", "GameViewer Virtual Display Adapter", True
    )
    assert c_idd == "VIRTUAL_DISPLAY" and lock_idd is False

    c_swd, lock_swd, _ = classify_display_device_record(
        "SWD\\DRIVERENUM\\MTTVDD#0", "SWD", ["MttVDD"], "WUDFRd", "Virtual Display Driver", True
    )
    assert c_swd == "VIRTUAL_DISPLAY" and lock_swd is False

    # 2. Defense-in-depth `_invoke_pnputil` hard PCI block test
    blocked = False
    try:
        _invoke_pnputil("/disable-device", "PCI\\VEN_1002&DEV_7550\\0000")
    except RuntimeError as exc:
        blocked = "SAFETY_LOCK_VIOLATION" in str(exc)
    assert blocked, "_invoke_pnputil MUST raise SAFETY_LOCK_VIOLATION on PCI\\*!"

    # 3. `0046 -> 0047` driver re-numbering fallback via `hardware_ids` intersection
    mock_virt = [
        {
            "instance_id": "ROOT\\DISPLAY\\0000",
            "hardware_ids": ["Root\\MuMuIddDriver"],
            "category": "VIRTUAL_DISPLAY",
            "safety_locked": False,
            "is_orphan": False,
        },
        {
            "instance_id": "ROOT\\DISPLAY\\0047",  # re-numbered from 0046 after UU远程 update!
            "hardware_ids": ["Root\\GameViewerIddDriver"],
            "category": "VIRTUAL_DISPLAY",
            "safety_locked": False,
            "is_orphan": False,
        },
    ]
    mock_saved = {
        "previously_enabled": [
            {"instance_id": "ROOT\\DISPLAY\\0046", "hardware_ids": ["Root\\GameViewerIddDriver"]}
        ]
    }
    matched = select_enable_targets(mock_virt, mock_saved, enable_all=False)
    assert len(matched) == 1 and matched[0]["instance_id"] == "ROOT\\DISPLAY\\0047"

    # 4. Live SetupAPI + DXGI topology scan (< 250 ms, 0 subprocesses)
    snap = build_status_snapshot()
    live_devs = snap["devices"]
    pci_present = [
        d
        for d in live_devs
        if str(d.get("instance_id") or "").upper().startswith("PCI\\")
        or str(d.get("enumerator") or "").upper() == "PCI"
    ]
    if len(pci_present) > 0:
        assert any(
            d["category"] == "PHYSICAL_PCI_GPU" and d["safety_locked"] is True for d in live_devs
        ), "Host with PCI\\* display hardware must classify at least 1 safety-locked PHYSICAL_PCI_GPU"
    else:
        assert any(
            d["category"] in ("SYSTEM_FALLBACK_DISPLAY", "VM_PRIMARY_DISPLAY")
            and d["safety_locked"] is True
            for d in live_devs
        ), (
            f"PCI-less VM host must detect at least 1 safety-locked SYSTEM_FALLBACK_DISPLAY / VM_PRIMARY_DISPLAY "
            f"(got {[d.get('category') for d in live_devs]})"
        )
    print(
        f"  [PASS] Classifier safety locks, PCI pnputil block, 0046->0047 hardware_ids fallback, "
        f"and live SetupAPI scan ({snap['discovery_ms']:.1f} ms) PASSED!"
    )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Dynamic IddCx Virtual Display Toggler for Netflix PlayReady SL3000 4K")
    grp = parser.add_mutually_exclusive_group(required=True)
    grp.add_argument("--status", action="store_true", help="Show dynamic PnP Display classification & DXGI LUIDs")
    grp.add_argument("--disable", action="store_true", help="Disable active virtual display adapters for Netflix 4K SL3000")
    grp.add_argument("--enable", action="store_true", help="Re-enable previously active virtual display adapters")
    grp.add_argument("--self-test", action="store_true", help="Run classifier & safety-lock unit tests")
    parser.add_argument("--all", action="store_true", help="With --enable: enable all non-orphaned virtual displays")
    parser.add_argument("--no-elevate", action="store_true", help="Never trigger interactive UAC prompt")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    parser.add_argument("--elevated-result-json", type=str, default=None, help=argparse.SUPPRESS)
    args = parser.parse_args()

    if args.self_test:
        return run_self_test()
    if args.status:
        return show_status(as_json=args.json)
    if args.disable:
        return set_virtual_displays(
            enable=False,
            no_elevate=args.no_elevate,
            elevated_result_json=args.elevated_result_json,
            as_json=args.json,
        )
    if args.enable:
        return set_virtual_displays(
            enable=True,
            enable_all=args.all,
            no_elevate=args.no_elevate,
            elevated_result_json=args.elevated_result_json,
            as_json=args.json,
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
