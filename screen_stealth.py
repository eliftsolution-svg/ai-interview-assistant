"""Hide the overlay from Zoom / Meet / Teams screen share and extra OS popups."""
import sys
import ctypes
from typing import Callable, Optional

from PyQt6.QtCore import QObject, QEvent, QTimer, Qt
from PyQt6.QtWidgets import QApplication, QWidget, QMessageBox

WDA_NONE = 0x00000000
WDA_EXCLUDEFROMCAPTURE = 0x00000011  # Win10 2004+ / Win11: omit window from captures

CREATE_NO_WINDOW = 0x08000000  # Hide subprocess consoles during a meeting


def _user32():
    dll = ctypes.WinDLL("user32", use_last_error=True)
    hwnd_t = ctypes.c_void_p
    dll.SetWindowDisplayAffinity.argtypes = [hwnd_t, ctypes.c_uint]
    dll.SetWindowDisplayAffinity.restype = ctypes.c_int
    return dll


def exclude_hwnd_from_capture(hwnd: int) -> bool:
    """Tell Windows not to include this HWND in screen / window capture."""
    if sys.platform != "win32" or not hwnd:
        return False
    try:
        return bool(_user32().SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE))
    except Exception:
        return False


def include_hwnd_in_capture(hwnd: int) -> None:
    if sys.platform != "win32" or not hwnd:
        return
    try:
        _user32().SetWindowDisplayAffinity(hwnd, WDA_NONE)
    except Exception:
        pass


def apply_stealth(widget: QWidget, enabled: bool = True, hide_alt_tab: bool = True) -> bool:
    """Exclude a Qt window from meeting screen-share. Safe to call repeatedly."""
    if widget is None:
        return False
    try:
        hwnd = int(widget.winId())
    except Exception:
        return False
    if not hwnd:
        return False
    if not enabled:
        include_hwnd_in_capture(hwnd)
        return True
    return exclude_hwnd_from_capture(hwnd)


def apply_stealth_to_all_windows(enabled: bool = True) -> None:
    app = QApplication.instance()
    if app is None:
        return
    for widget in app.topLevelWidgets():
        if widget.isWindow() and widget.isVisible():
            apply_stealth(widget, enabled=enabled)


class StealthEventFilter(QObject):
    """Re-apply capture exclusion after any app window is shown.

    Qt recreates the HWND after setWindowFlags / opacity changes. Meeting
    software must never see this overlay or extra dialogs. Native style
    tweaks are deferred so we never touch an HWND mid-creation.
    """

    def __init__(self, enabled_getter: Callable[[], bool], parent: Optional[QObject] = None):
        super().__init__(parent)
        self._enabled_getter = enabled_getter

    def eventFilter(self, obj, event):
        if event.type() != QEvent.Type.Show:
            return False
        if not isinstance(obj, QWidget) or not obj.isWindow():
            return False
        widget = obj
        QTimer.singleShot(0, lambda w=widget: self._apply_later(w))
        return False

    def _apply_later(self, widget: QWidget) -> None:
        try:
            if widget is None or not widget.isVisible():
                return
            if self._enabled_getter():
                apply_stealth(widget, enabled=True)
        except Exception:
            pass


def install_app_stealth(app: QApplication, enabled_getter: Callable[[], bool]) -> StealthEventFilter:
    filt = StealthEventFilter(enabled_getter, parent=app)
    app.installEventFilter(filt)
    return filt


def silent_message(parent: Optional[QWidget], title: str, text: str, error: bool = False) -> None:
    """Last-resort dialog that is still capture-excluded. Prefer in-window status."""
    box = QMessageBox(parent)
    box.setWindowTitle(title)
    box.setText(text)
    box.setIcon(QMessageBox.Icon.Critical if error else QMessageBox.Icon.Information)
    box.setWindowFlag(Qt.WindowType.Tool, True)
    box.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
    apply_stealth(box, enabled=True)
    box.exec()
