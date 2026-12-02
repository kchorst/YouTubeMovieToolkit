"""Compute CustomTkinter sizes in logical units from a physical work area."""
import ctypes
import sys


def _work_area(win):
    if sys.platform == "win32":
        from ctypes import wintypes

        class MonitorInfo(ctypes.Structure):
            _fields_ = [("size", wintypes.DWORD), ("monitor", wintypes.RECT),
                        ("work", wintypes.RECT), ("flags", wintypes.DWORD)]

        try:
            user32 = ctypes.windll.user32
            from_point = user32.MonitorFromPoint
            from_point.argtypes = (wintypes.POINT, wintypes.DWORD)
            from_point.restype = wintypes.HANDLE
            get_info = user32.GetMonitorInfoW
            get_info.argtypes = (wintypes.HANDLE, ctypes.POINTER(MonitorInfo))
            get_info.restype = wintypes.BOOL
            # New dialogs may not be mapped yet. The cursor identifies the
            # monitor where the user is launching the window.
            monitor = from_point(wintypes.POINT(*win.winfo_pointerxy()), 2)
            info = MonitorInfo()
            info.size = ctypes.sizeof(info)
            if monitor and get_info(monitor, ctypes.byref(info)):
                return info.work.right - info.work.left, info.work.bottom - info.work.top
        except (AttributeError, OSError, TypeError):
            pass
    return win.winfo_screenwidth(), win.winfo_screenheight()


def fit_dialog_to_screen(win, *, width, height, margin_x=70, margin_y=105,
                         min_width=None, min_height=None):
    """Apply a work-area-bounded logical size and optional minimum size."""
    work_width, work_height = _work_area(win)
    # The scaling hooks use the same factor as CTk's geometry() and minsize().
    # A plain Tk window or a stand-in does not have this conversion.
    unscale = getattr(win, "_reverse_window_scaling", float)
    available_width = max(1, int(unscale(max(1, (work_width or width) - margin_x))))
    available_height = max(1, int(unscale(max(1, (work_height or height) - margin_y))))
    actual_width = min(width, available_width)
    actual_height = min(height, available_height)
    win.geometry(f"{actual_width}x{actual_height}")
    if min_width is not None and min_height is not None:
        win.minsize(min(min_width, available_width), min(min_height, available_height))
    return actual_width, actual_height
