"""One-shot desktop capture for on-screen interview questions. Not a live stream."""
from PyQt6.QtCore import Qt, QBuffer, QIODevice
from PyQt6.QtGui import QPainter, QPixmap
from PyQt6.QtWidgets import QApplication


def grab_desktop_jpeg(max_width: int = 1600, quality: int = 78) -> bytes:
    """Capture every monitor as one JPEG. Caller should hide the overlay first."""
    app = QApplication.instance()
    if app is None:
        raise RuntimeError("App is not running.")
    screens = app.screens()
    if not screens:
        raise RuntimeError("No screen found to capture.")

    pixmaps = [screen.grabWindow(0) for screen in screens]
    pixmaps = [p for p in pixmaps if p is not None and not p.isNull()]
    if not pixmaps:
        raise RuntimeError("Screen capture came back empty.")

    total_w = sum(p.width() for p in pixmaps)
    total_h = max(p.height() for p in pixmaps)
    canvas = QPixmap(total_w, total_h)
    canvas.fill(Qt.GlobalColor.black)
    painter = QPainter(canvas)
    x = 0
    for pixmap in pixmaps:
        painter.drawPixmap(x, 0, pixmap)
        x += pixmap.width()
    painter.end()

    image = canvas.toImage()
    if image.width() > max_width:
        image = image.scaledToWidth(max_width, Qt.TransformationMode.SmoothTransformation)

    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    if not image.save(buffer, "JPEG", quality):
        raise RuntimeError("Could not encode the screenshot.")
    data = bytes(buffer.data())
    if len(data) < 800:
        raise RuntimeError("Screenshot is too small to read a question.")
    return data
