"""PySide6 / PySide2 compatibility layer for Nuke 13, 14, 15, and 16+."""

try:
    from PySide6 import QtCore, QtGui, QtWidgets
    QT_BINDING = "PySide6"
except ImportError:
    from PySide2 import QtCore, QtGui, QtWidgets
    QT_BINDING = "PySide2"


def exec_dialog(dialog):
    """Run a modal QDialog across PySide2 (exec_) and PySide6 (exec)."""
    if hasattr(dialog, "exec"):
        return dialog.exec()
    return dialog.exec_()


def get_clipboard_image():
    """Return QImage from clipboard if available, else None."""
    cb = QtWidgets.QApplication.clipboard()
    if cb is None:
        return None
    img = cb.image()
    if img is not None and not img.isNull():
        return img
    return None


__all__ = ["QtCore", "QtGui", "QtWidgets", "QT_BINDING", "exec_dialog", "get_clipboard_image"]
