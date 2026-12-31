"""Vector SVG servicing icons and per-brand colored monogram emblems."""

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

_LINES = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
    '<path d="{path}" fill="none" stroke="{color}" stroke-width="2.1" '
    'stroke-linecap="round" stroke-linejoin="round"/></svg>'
)

_PATHS = {
    "info": "M2 12a10 10 0 1 0 20 0 10 10 0 1 0-20 0M12 11v6M12 7v.1",
    "chip": "M6 6h12v12H6zM9 2v4M15 2v4M9 18v4M15 18v4M2 9h4M2 15h4M18 9h4M18 15h4",
    "battery": "M2 8h17v8H2zM22 11v2M6 11v2M10 11v2M14 11v2",
    "restart": "M20 12a8 8 0 1 1-2.5-5.8M20 3v5h-5",
    "phone": "M6 2h12v20H6zM10 18.5h4",
    "power": "M12 2v10M6.500 6a8.500 8.500 0 1 0 11 0",
    "link": "M10 14a4.500 4.500 0 0 0 6.400 0l4-4A4.500 4.500 0 0 0 14 3.600l-1.500 1.500"
            "M14 10a4.500 4.500 0 0 0-6.400 0l-4 4a4.500 4.500 0 0 0 6.400 6.400l1.500-1.500",
    "usb": "M12 21V3M9 6l3-3 3 3M12 17l-6-4V9M12 14l6-3V8",
    "stop": "M4 4h16v16H4z",
    "trash": "M3 6h18M9 6V3h6v3M5.500 6l1 15h11l1-15",
    "gear": "M8 12a4 4 0 1 0 8 0 4 4 0 1 0-8 0M12 2v4M12 18v4M2 12h4M18 12h4M5 5l2.800 2.800"
            "M16.200 16.200L19 19M5 19l2.800-2.800M16.200 7.800L19 5",
    "shield": "M12 2l7 3v6c0 5-3.2 9.2-7 11-3.8-1.8-7-6-7-11V5l7-3zM9 12l2 2 4-4",
    "flash": "M13 2L4 14h7l-1 8 10-12h-7l0-8z",
    "backup": "M4 4h13l3 3v13H4V4zM8 4v5h7V4M8 20v-6h8v6",
    "models": "M3 5h7v6H3V5zM14 5h7v6h-7V5zM3 14h7v5H3v-5zM14 14h7v5h-7v-5z",
    "logs": "M4 5h16M4 10h16M4 15h11M4 20h8",
    "folder": "M3 6h6l2 2h10v11H3V6z",
    "download": "M12 3v12M7 10l5 5 5-5M4 19h16",
    "unlock": "M7 11V7a5 5 0 0 1 9.5-2M5 11h14v10H5V11zM12 15v2",
    "check": "M4 12l5 5L20 6",
}

BRAND_STYLES: dict[str, tuple[str, str]] = {
    "Samsung": ("#1428A0", "S"),
    "Xiaomi": ("#FF6900", "Mi"),
    "OPPO": ("#1B8E3E", "OP"),
    "Vivo": ("#3B5BFF", "V"),
    "Honor": ("#0099E5", "H"),
    "Tecno": ("#0066FF", "TC"),
    "Infinix": ("#00A859", "IX"),
    "Itel": ("#E60012", "it"),
    "Realme": ("#D49400", "RM"),
    "Motorola": ("#1D3C6A", "M"),
}

_BRAND_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 28 28">'
    '<rect x="1" y="1" width="26" height="26" rx="7" fill="{bg}" stroke="#ffffff" stroke-opacity="0.35" stroke-width="1.2"/>'
    '<text x="14" y="19" text-anchor="middle" fill="#ffffff" '
    'font-family="Segoe UI, Arial, sans-serif" font-weight="800" font-size="{fs}">{code}</text>'
    '</svg>'
)

_LOGO = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 52 46">
<path fill="#1fb4f2" d="M47 3C36 1 20 1 14 8c-6 7-1 13 8 15 7 1.500 10 3 7 6-4 4-14 4-22 2
5 7 13 11 22 10 10-1 17-7 16-14-1-6-7-8-14-9.500-6-1.300-8-3-5-5.500C30 8.500 40 9 47 3z"/>
<path fill="#0e77d8" d="M5 14c-2 5-1 10 4 13l5 1c-6-4-9-8-9-14zM48 21c2 6 0 13-6 17l-6 3
c8-5 12-11 12-20z"/></svg>"""

_CONNECT = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 82 146">
<rect width="82" height="146" rx="13" fill="#0a66c2"/>
<path fill="#eef3fd" d="M10 17h13l4 4h28l4-4h13v101H10z"/>
<rect x="24" y="9" width="34" height="6" rx="3" fill="#eef3fd"/>
<circle cx="41" cy="131" r="6" fill="#eef3fd"/></svg>"""


def icon(name: str, color: str = "#ffffff") -> QIcon:
    path = _PATHS.get(name, _PATHS["info"])
    return QIcon(_pixmap(_LINES.format(path=path, color=color), 22, 22))


def brand_badge(brand: str, size: int = 28) -> QPixmap:
    bg, code = BRAND_STYLES.get(brand, ("#0660bf", (brand[:2] or "ST").upper()))
    fs = 13 if len(code) == 1 else 11
    return _pixmap(_BRAND_SVG.format(bg=bg, code=code, fs=fs), size, size)


def brand_icon(brand: str, size: int = 18) -> QIcon:
    return QIcon(brand_badge(brand, size))


def logo() -> QPixmap:
    return _pixmap(_LOGO, 36, 32)


def app_icon() -> QIcon:
    """The application / taskbar / window icon, from the bundled logo.png.

    Returns an empty QIcon if the asset can't be loaded, so it never breaks startup."""
    try:
        from importlib.resources import files
        return QIcon(str(files("sryatool.assets").joinpath("logo.png")))
    except Exception:
        return QIcon()


def connect_picture() -> QPixmap:
    return _pixmap(_CONNECT, 44, 78)


def _pixmap(svg: str, width: int, height: int) -> QPixmap:
    scale = 2  # stays sharp on a scaled display
    pixmap = QPixmap(width * scale, height * scale)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    QSvgRenderer(QByteArray(svg.encode())).render(
        painter, QRectF(0, 0, width * scale, height * scale))
    painter.end()
    pixmap.setDevicePixelRatio(scale)
    return pixmap
