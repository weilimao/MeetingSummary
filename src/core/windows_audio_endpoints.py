"""Zero-dependency Windows Core Audio default endpoint probe and WASAPI matching helpers."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass
import logging
import sys
from typing import Any, Mapping, Optional, Sequence
import uuid

logger = logging.getLogger(__name__)

DEVICE_MODE_AUTO = "auto"
DEVICE_MODE_CONSOLE = "console"
DEVICE_MODE_COMMUNICATIONS = "communications"
DEVICE_MODE_ALIASES = frozenset({"", DEVICE_MODE_AUTO, DEVICE_MODE_CONSOLE, DEVICE_MODE_COMMUNICATIONS})
LOOPBACK_SUFFIX = " [Loopback]"

_COINIT_MULTITHREADED = 0x0
_CLSCTX_ALL = 23
_STGM_READ = 0
_VT_LPWSTR = 31
_S_OK = 0
_S_FALSE = 1
_RPC_E_CHANGED_MODE = -2147417850  # 0x80010106
_E_RENDER = 0
_E_CAPTURE = 1
_ROLE_CONSOLE = 0
_ROLE_COMMUNICATIONS = 2


@dataclass(frozen=True, slots=True)
class AudioEndpointRef:
    """Identifier and friendly name for a Windows Core Audio endpoint."""

    endpoint_id: str
    name: str

    def to_dict(self) -> dict[str, str]:
        return {"endpoint_id": self.endpoint_id, "name": self.name}


@dataclass(frozen=True, slots=True)
class WindowsDefaultEndpoints:
    """Snapshot of Windows default multimedia (eConsole) and communication endpoints."""

    console_output: Optional[AudioEndpointRef] = None
    comm_output: Optional[AudioEndpointRef] = None
    console_input: Optional[AudioEndpointRef] = None
    comm_input: Optional[AudioEndpointRef] = None

    def to_dict(self) -> dict[str, Optional[dict[str, str]]]:
        return {
            "console_output": self.console_output.to_dict() if self.console_output else None,
            "comm_output": self.comm_output.to_dict() if self.comm_output else None,
            "console_input": self.console_input.to_dict() if self.console_input else None,
            "comm_input": self.comm_input.to_dict() if self.comm_input else None,
        }


@dataclass(frozen=True, slots=True)
class LoopbackTarget:
    """Resolved loopback device descriptor tagged with its logical arbitration role."""

    role: str  # "console" | "comm" | "manual"
    endpoint_id: str
    device_info: dict[str, Any]


def normalize_device_preference(raw: Optional[str]) -> str:
    """Normalize user preference string while preserving explicit device names."""
    cleaned = (raw or "").strip()
    if not cleaned:
        return ""
    lowered = cleaned.lower()
    if lowered in (DEVICE_MODE_AUTO, DEVICE_MODE_CONSOLE, DEVICE_MODE_COMMUNICATIONS):
        return lowered
    return cleaned


def _strip_loopback_suffix(name: str) -> str:
    trimmed = name.strip()
    if trimmed.lower().endswith(LOOPBACK_SUFFIX.lower()):
        return trimmed[: -len(LOOPBACK_SUFFIX)].strip()
    return trimmed


def _extract_device_name(device: Mapping[str, Any]) -> str:
    return str(device.get("name", "")).strip()


def match_wasapi_loopback(
    loopbacks: Sequence[dict[str, Any]],
    target_name: str,
) -> Optional[dict[str, Any]]:
    """Find a WASAPI loopback endpoint matching target_name (exact match before substring)."""
    query = target_name.strip()
    if not query:
        return None
    query_lower = query.lower()
    base_query_lower = _strip_loopback_suffix(query).lower()
    exact_loopback_lower = f"{base_query_lower}{LOOPBACK_SUFFIX.lower()}"

    # 1. Exact full loopback name or exact base output name + " [Loopback]".
    for dev in loopbacks:
        name_lower = _extract_device_name(dev).lower()
        if name_lower == query_lower or name_lower == exact_loopback_lower:
            return dev

    # 2. Case-insensitive base name match (ignoring trailing " [Loopback]").
    for dev in loopbacks:
        if _strip_loopback_suffix(_extract_device_name(dev)).lower() == base_query_lower:
            return dev

    # 3. Substring fallback for drivers whose render/loopback display strings slightly differ.
    for dev in loopbacks:
        name_lower = _extract_device_name(dev).lower()
        if base_query_lower and base_query_lower in name_lower:
            return dev
    return None


def match_wasapi_mic(
    mics: Sequence[dict[str, Any]],
    target_name: str,
) -> Optional[dict[str, Any]]:
    """Find a non-loopback WASAPI capture device matching target_name (exact before substring)."""
    query = target_name.strip()
    if not query:
        return None
    query_lower = query.lower()

    for dev in mics:
        if dev.get("isLoopbackDevice"):
            continue
        if _extract_device_name(dev).lower() == query_lower:
            return dev

    for dev in mics:
        if dev.get("isLoopbackDevice"):
            continue
        if query_lower in _extract_device_name(dev).lower():
            return dev
    return None


def resolve_loopback_targets(
    loopbacks: Sequence[dict[str, Any]],
    defaults: WindowsDefaultEndpoints,
    preferred_name: str = "",
    fallback_output_name: str = "",
) -> list[LoopbackTarget]:
    """Resolve one or two loopback capture targets based on user preference and Windows roles.

    In auto mode ("" or "auto"), returns both eConsole and eCommunications loopback endpoints
    when they refer to distinct physical/virtual endpoints so meeting apps routed to a headset
    Hands-Free communication device are captured automatically alongside default playback.
    """
    pref = normalize_device_preference(preferred_name)

    if pref == DEVICE_MODE_CONSOLE:
        ep = defaults.console_output
        dev = match_wasapi_loopback(loopbacks, ep.name) if ep else None
        if dev is None and fallback_output_name:
            dev = match_wasapi_loopback(loopbacks, fallback_output_name)
        if dev is None:
            return []
        ep_id = ep.endpoint_id if ep and match_wasapi_loopback([dev], ep.name) else _extract_device_name(dev)
        return [LoopbackTarget(role="console", endpoint_id=ep_id, device_info=dev)]

    if pref == DEVICE_MODE_COMMUNICATIONS:
        ep = defaults.comm_output
        dev = match_wasapi_loopback(loopbacks, ep.name) if ep else None
        if dev is None and defaults.console_output:
            dev = match_wasapi_loopback(loopbacks, defaults.console_output.name)
        if dev is None and fallback_output_name:
            dev = match_wasapi_loopback(loopbacks, fallback_output_name)
        if dev is None:
            return []
        ep_id = ep.endpoint_id if ep and match_wasapi_loopback([dev], ep.name) else _extract_device_name(dev)
        return [LoopbackTarget(role="comm", endpoint_id=ep_id, device_info=dev)]

    if pref and pref != DEVICE_MODE_AUTO:
        dev = match_wasapi_loopback(loopbacks, pref)
        if dev is None:
            return []
        return [LoopbackTarget(role="manual", endpoint_id=_extract_device_name(dev), device_info=dev)]

    # Auto mode: track both eConsole and eCommunications, deduplicated.
    targets: list[LoopbackTarget] = []
    seen_indices: set[int] = set()
    seen_ids: set[str] = set()

    def _append_endpoint(role: str, ep: Optional[AudioEndpointRef]) -> None:
        if ep is None:
            return
        dev = match_wasapi_loopback(loopbacks, ep.name)
        if dev is None:
            return
        idx = int(dev.get("index", -1))
        ep_key = ep.endpoint_id or _extract_device_name(dev)
        if (idx >= 0 and idx in seen_indices) or ep_key in seen_ids:
            return
        if idx >= 0:
            seen_indices.add(idx)
        seen_ids.add(ep_key)
        targets.append(LoopbackTarget(role=role, endpoint_id=ep_key, device_info=dev))

    _append_endpoint("console", defaults.console_output)
    _append_endpoint("comm", defaults.comm_output)

    if not targets and fallback_output_name:
        fallback_dev = match_wasapi_loopback(loopbacks, fallback_output_name)
        if fallback_dev is not None:
            targets.append(
                LoopbackTarget(
                    role="console",
                    endpoint_id=_extract_device_name(fallback_dev),
                    device_info=fallback_dev,
                )
            )
    return targets


def resolve_mic_target(
    mics: Sequence[dict[str, Any]],
    defaults: WindowsDefaultEndpoints,
    preferred_name: str = "",
    fallback_mic_info: Optional[dict[str, Any]] = None,
) -> Optional[tuple[str, dict[str, Any]]]:
    """Resolve target microphone endpoint (endpoint_id, device_info) without unintended HFP fallback."""
    pref = normalize_device_preference(preferred_name)

    if pref == DEVICE_MODE_COMMUNICATIONS:
        ep = defaults.comm_input
        dev = match_wasapi_mic(mics, ep.name) if ep else None
        if dev is not None and ep is not None:
            return (ep.endpoint_id, dev)
        if fallback_mic_info is not None:
            return (_extract_device_name(fallback_mic_info), fallback_mic_info)
        return None

    if pref and pref not in (DEVICE_MODE_AUTO, DEVICE_MODE_CONSOLE):
        dev = match_wasapi_mic(mics, pref)
        if dev is None:
            return None
        return (_extract_device_name(dev), dev)

    ep = defaults.console_input
    dev = match_wasapi_mic(mics, ep.name) if ep else None
    if dev is not None and ep is not None:
        return (ep.endpoint_id, dev)
    if fallback_mic_info is not None:
        return (_extract_device_name(fallback_mic_info), fallback_mic_info)
    return None


def get_windows_default_endpoints() -> WindowsDefaultEndpoints:
    """Query Windows Core Audio default render/capture endpoints via pure ctypes COM."""
    if sys.platform != "win32":
        return WindowsDefaultEndpoints()

    class _GUID(ctypes.Structure):
        _fields_ = [
            ("Data1", wintypes.DWORD),
            ("Data2", wintypes.WORD),
            ("Data3", wintypes.WORD),
            ("Data4", ctypes.c_ubyte * 8),
        ]

    class _PROPERTYKEY(ctypes.Structure):
        _fields_ = [("fmtid", _GUID), ("pid", wintypes.DWORD)]

    class _PROPVARIANT(ctypes.Structure):
        _fields_ = [
            ("vt", wintypes.WORD),
            ("wReserved1", wintypes.WORD),
            ("wReserved2", wintypes.WORD),
            ("wReserved3", wintypes.WORD),
            ("pwszVal", ctypes.c_void_p),
            ("pad", ctypes.c_ulonglong),
        ]

    def _guid(text: str) -> _GUID:
        return _GUID.from_buffer_copy(uuid.UUID(text).bytes_le)

    def _vtbl(ptr: ctypes.c_void_p, idx: int, restype: Any, *argtypes: Any) -> Any:
        vt = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        return ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)(vt[idx])

    def _release(ptr: ctypes.c_void_p) -> None:
        if ptr.value:
            try:
                _vtbl(ptr, 2, wintypes.ULONG)(ptr)
            except Exception:
                pass

    try:
        ole32 = ctypes.WinDLL("ole32")
    except Exception:
        logger.debug("Unable to load ole32.dll for Core Audio endpoint probe", exc_info=True)
        return WindowsDefaultEndpoints()

    ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, wintypes.DWORD]
    ole32.CoInitializeEx.restype = ctypes.c_long
    ole32.CoUninitialize.argtypes = []
    ole32.CoUninitialize.restype = None
    ole32.CoCreateInstance.argtypes = [
        ctypes.POINTER(_GUID),
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(_GUID),
        ctypes.POINTER(ctypes.c_void_p),
    ]
    ole32.CoCreateInstance.restype = ctypes.c_long
    ole32.PropVariantClear.argtypes = [ctypes.POINTER(_PROPVARIANT)]
    ole32.PropVariantClear.restype = ctypes.c_long
    ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
    ole32.CoTaskMemFree.restype = None

    hr_init = ole32.CoInitializeEx(None, _COINIT_MULTITHREADED)
    should_uninit = hr_init in (_S_OK, _S_FALSE)
    if hr_init not in (_S_OK, _S_FALSE, _RPC_E_CHANGED_MODE):
        logger.debug("CoInitializeEx failed with HRESULT=0x%08x", hr_init & 0xFFFFFFFF)
        return WindowsDefaultEndpoints()

    clsid_enum = _guid("BCDE0395-E52F-467C-8E3D-C4579291692E")
    iid_enum = _guid("A95664D2-9614-4F35-A746-DE8DB63617E6")
    pkey_friendly = _PROPERTYKEY(_guid("A45C254E-DF1C-4EFD-8020-67D146A850E0"), 14)

    p_enum = ctypes.c_void_p()
    try:
        hr = ole32.CoCreateInstance(
            ctypes.byref(clsid_enum),
            None,
            _CLSCTX_ALL,
            ctypes.byref(iid_enum),
            ctypes.byref(p_enum),
        )
        if hr < 0 or not p_enum.value:
            logger.debug("CoCreateInstance(IMMDeviceEnumerator) failed: 0x%08x", hr & 0xFFFFFFFF)
            return WindowsDefaultEndpoints()

        get_default = _vtbl(
            p_enum,
            4,
            ctypes.c_long,
            wintypes.DWORD,
            wintypes.DWORD,
            ctypes.POINTER(ctypes.c_void_p),
        )

        def _query(data_flow: int, role: int) -> Optional[AudioEndpointRef]:
            p_dev = ctypes.c_void_p()
            p_ps = ctypes.c_void_p()
            dev_id_ptr = ctypes.c_void_p()
            pv = _PROPVARIANT()
            try:
                if get_default(p_enum, data_flow, role, ctypes.byref(p_dev)) < 0 or not p_dev.value:
                    return None
                get_id = _vtbl(p_dev, 5, ctypes.c_long, ctypes.POINTER(ctypes.c_void_p))
                if get_id(p_dev, ctypes.byref(dev_id_ptr)) < 0 or not dev_id_ptr.value:
                    return None
                endpoint_id = ctypes.wstring_at(dev_id_ptr.value)

                open_ps = _vtbl(
                    p_dev,
                    4,
                    ctypes.c_long,
                    wintypes.DWORD,
                    ctypes.POINTER(ctypes.c_void_p),
                )
                if open_ps(p_dev, _STGM_READ, ctypes.byref(p_ps)) < 0 or not p_ps.value:
                    return None
                get_val = _vtbl(
                    p_ps,
                    5,
                    ctypes.c_long,
                    ctypes.POINTER(_PROPERTYKEY),
                    ctypes.POINTER(_PROPVARIANT),
                )
                if get_val(p_ps, ctypes.byref(pkey_friendly), ctypes.byref(pv)) < 0:
                    return None
                if pv.vt != _VT_LPWSTR or not pv.pwszVal:
                    return None
                friendly_name = ctypes.wstring_at(pv.pwszVal).strip()
                if not friendly_name:
                    return None
                return AudioEndpointRef(endpoint_id=endpoint_id, name=friendly_name)
            except Exception:
                logger.debug(
                    "Core Audio endpoint query failed (flow=%d, role=%d)",
                    data_flow,
                    role,
                    exc_info=True,
                )
                return None
            finally:
                if pv.vt != 0:
                    ole32.PropVariantClear(ctypes.byref(pv))
                if dev_id_ptr.value:
                    ole32.CoTaskMemFree(dev_id_ptr)
                _release(p_ps)
                _release(p_dev)

        return WindowsDefaultEndpoints(
            console_output=_query(_E_RENDER, _ROLE_CONSOLE),
            comm_output=_query(_E_RENDER, _ROLE_COMMUNICATIONS),
            console_input=_query(_E_CAPTURE, _ROLE_CONSOLE),
            comm_input=_query(_E_CAPTURE, _ROLE_COMMUNICATIONS),
        )
    finally:
        _release(p_enum)
        if should_uninit:
            ole32.CoUninitialize()
