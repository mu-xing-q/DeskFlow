from pathlib import Path
import struct

from PySide6.QtCore import QBuffer, QIODevice, Qt
from PySide6.QtGui import QIcon, QImage, QPainter, QPixmap

from app.ui.pet_art import mushroom_frame


ICON_SIZES = (16, 20, 24, 32, 40, 48, 64, 96, 128, 256)


def app_icon_image(size: int) -> QImage:
    margin = max(1, size // 20)
    artwork_size = size - margin * 2
    artwork = mushroom_frame(False, False).scaled(
        artwork_size, artwork_size, Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.FastTransformation,
    )
    image = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.drawImage((size - artwork.width()) // 2, (size - artwork.height()) // 2, artwork)
    painter.end()
    return image


def app_icon() -> QIcon:
    result = QIcon()
    for size in ICON_SIZES:
        result.addPixmap(QPixmap.fromImage(app_icon_image(size)))
    return result


def write_app_icon(path: Path) -> None:
    entries = []
    images = []
    # The ICO directory uses zero for a 256-pixel dimension.
    offset = 6 + len(ICON_SIZES) * 16
    for size in ICON_SIZES:
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        if not app_icon_image(size).save(buffer, "PNG"):
            raise OSError(f"Could not render the {size}-pixel executable icon")
        png = bytes(buffer.data())
        dimension = size % 256
        entries.append(struct.pack("<BBBBHHII", dimension, dimension, 0, 0, 1, 32, len(png), offset))
        images.append(png)
        offset += len(png)
    path.write_bytes(struct.pack("<HHH", 0, 1, len(ICON_SIZES)) + b"".join(entries + images))
