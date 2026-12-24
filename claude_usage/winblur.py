"""Blur behind a window on Windows, through ``SetWindowCompositionAttribute`` (no Qt here).

``SetWindowCompositionAttribute`` is undocumented but has been stable since Windows 10 and is what most
frameless apps use for this. Its ``ACCENT_ENABLE_BLURBEHIND`` mode blurs whatever is behind the window and
shows through wherever the window paints with alpha below 255; the acrylic mode is skipped because it lags
while a window is dragged. The blur fills the window's rectangle, so on Windows 11 the window also asks DWM
for rounded corners while blur is on. Every failure is reported as ``False``, never raised: blur is a nicety.
"""

import ctypes
import logging
import sys
from ctypes import wintypes

log = logging.getLogger(__name__)

_WCA_ACCENT_POLICY = 19
_ACCENT_DISABLED = 0
_ACCENT_ENABLE_BLURBEHIND = 3
_DWMWA_WINDOW_CORNER_PREFERENCE = 33
_DWMWCP_DEFAULT = 0
_DWMWCP_ROUND = 2


class _AccentPolicy(ctypes.Structure):
    _fields_ = (
        ("AccentState", wintypes.DWORD),
        ("AccentFlags", wintypes.DWORD),
        ("GradientColor", wintypes.DWORD),
        ("AnimationId", wintypes.DWORD),
    )


class _CompositionData(ctypes.Structure):
    _fields_ = (
        ("Attribute", wintypes.DWORD),
        ("Data", ctypes.c_void_p),
        ("SizeOfData", ctypes.c_size_t),
    )


def _user32():
    try:
        user32 = ctypes.WinDLL("user32")
        user32.SetWindowCompositionAttribute.argtypes = (wintypes.HWND, ctypes.POINTER(_CompositionData))
        user32.SetWindowCompositionAttribute.restype = wintypes.BOOL
        user32.IsWindow.argtypes = (wintypes.HWND,)
        user32.IsWindow.restype = wintypes.BOOL
    except OSError, AttributeError:
        return None
    return user32


def _round_corners(hwnd: int, on: bool) -> None:
    """Windows 11 only; older versions reject the attribute, which is fine."""
    try:
        dwmapi = ctypes.WinDLL("dwmapi")
        pref = ctypes.c_int(_DWMWCP_ROUND if on else _DWMWCP_DEFAULT)
        dwmapi.DwmSetWindowAttribute(
            wintypes.HWND(hwnd), _DWMWA_WINDOW_CORNER_PREFERENCE, ctypes.byref(pref), ctypes.sizeof(pref)
        )
    except OSError, AttributeError:
        pass


def set_blur(hwnd: int, on: bool) -> bool:
    """Turn blur behind window ``hwnd`` on or off. Returns whether Windows accepted the change."""
    if sys.platform != "win32" or not hwnd:
        return False
    user32 = _user32()
    if user32 is None or not user32.IsWindow(hwnd):
        return False
    accent = _AccentPolicy(_ACCENT_ENABLE_BLURBEHIND if on else _ACCENT_DISABLED, 0, 0, 0)
    data = _CompositionData(
        _WCA_ACCENT_POLICY, ctypes.cast(ctypes.pointer(accent), ctypes.c_void_p), ctypes.sizeof(accent)
    )
    ok = bool(user32.SetWindowCompositionAttribute(hwnd, ctypes.byref(data)))
    if not ok:
        log.warning("Windows did not accept the blur setting (blur=%s)", on)
        return False
    _round_corners(hwnd, on)
    return True
