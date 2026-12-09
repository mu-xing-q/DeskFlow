from dataclasses import dataclass
import sys

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPalette, QPen
from PySide6.QtWidgets import QApplication, QProxyStyle, QStyle


class DeskFlowStyle(QProxyStyle):
    """在 Fusion 基础上自绘抗锯齿圆角勾选框（带白色对勾），零外部图片依赖。"""

    def __init__(self, theme: "Theme"):
        super().__init__("Fusion")
        self.theme = theme

    def drawPrimitive(self, element, option, painter, widget=None):
        if element == QStyle.PrimitiveElement.PE_IndicatorCheckBox:
            role = widget.property("role") if widget is not None else None
            if role in ("chip", "chipWarm"):
                return
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            r = QRectF(option.rect).adjusted(1.0, 1.0, -1.0, -1.0)
            side = min(r.width(), r.height(), 16.0)
            box = QRectF(r.center().x() - side / 2, r.center().y() - side / 2, side, side)
            checked = bool(option.state & QStyle.StateFlag.State_On)
            hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
            if checked:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(self.theme.accent))
                painter.drawRoundedRect(box, 5.0, 5.0)
                pen = QPen(QColor("#FFFFFF"), 1.9, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
                painter.setPen(pen)
                cx, cy = box.center().x(), box.center().y()
                tick = QPainterPath(QPointF(cx - 3.6, cy + 0.2))
                tick.lineTo(QPointF(cx - 1.0, cy + 3.0))
                tick.lineTo(QPointF(cx + 3.9, cy - 2.6))
                painter.drawPath(tick)
            else:
                border = self.theme.accent if hovered else (self.theme.art if self.theme.is_dark else self.theme.line)
                painter.setBrush(QColor(self.theme.surface))
                painter.setPen(QPen(QColor(border), 1.4))
                painter.drawRoundedRect(box, 5.0, 5.0)
            painter.restore()
            return
        super().drawPrimitive(element, option, painter, widget)

UI_FONT_FAMILY = (
    '"PingFang SC", "Hiragino Sans GB", "Helvetica Neue"'
    if sys.platform == "darwin"
    else '"Microsoft YaHei UI", "Segoe UI"'
)


@dataclass(frozen=True)
class Theme:
    key: str
    canvas: str
    side: str
    surface: str
    line: str
    text: str
    muted: str
    accent: str
    accent_bg: str
    action: str
    action_hover: str
    hover: str
    hero: str
    hero_mid: str
    hero_end: str
    art: str
    danger: str
    danger_bg: str
    warn: str
    warn_bg: str
    success: str
    success_bg: str
    subtle: str
    pill_bg: str
    divider: str
    swatch: str
    card_radius: int = 16
    btn_radius: int = 9
    hero_art: str = "clock"
    greeting: str = ""
    is_dark: bool = False


SKINS: dict[str, dict[str, Theme]] = {
    # 1) 暖纸手账（默认 · 简约基础版）
    "paper": {
        "light": Theme(
            key="paper",
            canvas="#F7F4EE",
            side="#FCFBF8",
            surface="#FFFFFF",
            line="#E7E0D5",
            text="#211C17",
            muted="#746B5F",
            accent="#C2593A",
            accent_bg="#FBEFE9",
            action="#C2593A",
            action_hover="#AA492C",
            hover="#F5F0E8",
            hero="#FAF2E6",
            hero_mid="#F8EFE8",
            hero_end="#F2EDE6",
            art="#C9A894",
            danger="#CE3E3E",
            danger_bg="#FDEEEE",
            warn="#B7750A",
            warn_bg="#FDF4E3",
            success="#2C8561",
            success_bg="#EAF7F1",
            subtle="#F9F7F2",
            pill_bg="#EFEAE1",
            divider="#EFE9DF",
            swatch="#C2593A",
            card_radius=16,
            btn_radius=9,
            hero_art="clock",
            greeting="静心记录，按自己的节奏推进今天",
            is_dark=False,
        ),
        "dark": Theme(
            key="paper",
            canvas="#171411",
            side="#1D1915",
            surface="#24201B",
            line="#38322A",
            text="#F4EFE7",
            muted="#A69C8E",
            accent="#EC9377",
            accent_bg="#3A2821",
            action="#C96446",
            action_hover="#B45438",
            hover="#2E2923",
            hero="#28211B",
            hero_mid="#2B231E",
            hero_end="#241F1B",
            art="#927565",
            danger="#FF8D8D",
            danger_bg="#3C2224",
            warn="#F3B84E",
            warn_bg="#382C19",
            success="#57C699",
            success_bg="#1B342A",
            subtle="#1F1B17",
            pill_bg="#2D2822",
            divider="#312B24",
            swatch="#C2593A",
            card_radius=16,
            btn_radius=9,
            hero_art="clock",
            greeting="夜色安静，把零碎想法安放好",
            is_dark=True,
        ),
    },
    # 2) 森林小红菇（沉浸式可爱卡通主题）
    "mushroom": {
        "light": Theme(
            key="mushroom",
            canvas="#FAF4EB",
            side="#FFFBF4",
            surface="#FFFFFF",
            line="#EEDBC8",
            text="#3E242B",
            muted="#85656A",
            accent="#D2454B",
            accent_bg="#FDECEC",
            action="#D2454B",
            action_hover="#B9373D",
            hover="#FBF0E4",
            hero="#FFF0DB",
            hero_mid="#FDE6E4",
            hero_end="#EAF5E2",
            art="#E0948B",
            danger="#C9343E",
            danger_bg="#FDE9EB",
            warn="#C47D18",
            warn_bg="#FEF3DB",
            success="#4E8744",
            success_bg="#EBF6E8",
            subtle="#FDF8F1",
            pill_bg="#F4E9DA",
            divider="#F2E6D8",
            swatch="#D2454B",
            card_radius=20,
            btn_radius=12,
            hero_art="mushroom",
            greeting="小红菇陪你打卡今天，记得多喝水呀 ✦",
            is_dark=False,
        ),
        "dark": Theme(
            key="mushroom",
            canvas="#1C1416",
            side="#23191C",
            surface="#2B2024",
            line="#48353B",
            text="#FCEFF0",
            muted="#BFA0A6",
            accent="#F57F84",
            accent_bg="#42262C",
            action="#D65258",
            action_hover="#C14349",
            hover="#36282D",
            hero="#352326",
            hero_mid="#312422",
            hero_end="#222D21",
            art="#B0686E",
            danger="#FF9198",
            danger_bg="#462229",
            warn="#F3BD5D",
            warn_bg="#3A2D19",
            success="#89C775",
            success_bg="#21341F",
            subtle="#241B1E",
            pill_bg="#35272C",
            divider="#3C2D32",
            swatch="#D2454B",
            card_radius=20,
            btn_radius=12,
            hero_art="mushroom",
            greeting="晚风轻轻，小红菇帮你守着桌面 ✦",
            is_dark=True,
        ),
    },
    # 4) 阳光小海绵（可爱卡通）
    "sponge": {
        "light": Theme(
            key="sponge",
            canvas="#FFFBE8",
            side="#FFFDF3",
            surface="#FFFFFF",
            line="#F1DF9B",
            text="#3E2B10",
            muted="#8A7042",
            accent="#C97700",
            accent_bg="#FFF1BD",
            action="#E08B00",
            action_hover="#C47800",
            hover="#FFF6D1",
            hero="#FFF0A0",
            hero_mid="#FFF7CB",
            hero_end="#D8F3FF",
            art="#5AB7E0",
            danger="#D94141",
            danger_bg="#FFECEC",
            warn="#B96E00",
            warn_bg="#FFF0C4",
            success="#1F94A8",
            success_bg="#E4F7FA",
            subtle="#FFFDF2",
            pill_bg="#FAEEBE",
            divider="#F6E8B4",
            swatch="#F2B818",
            card_radius=20,
            btn_radius=12,
            hero_art="sponge",
            greeting="我准备好了！今天也要像泡泡一样开心 ○°",
            is_dark=False,
        ),
        "dark": Theme(
            key="sponge",
            canvas="#1A160D",
            side="#221D12",
            surface="#2B2518",
            line="#493E23",
            text="#FFF8E2",
            muted="#C5B58B",
            accent="#F7C234",
            accent_bg="#3E3317",
            action="#D9960E",
            action_hover="#C2840A",
            hover="#362E1D",
            hero="#352C15",
            hero_mid="#2E2A1A",
            hero_end="#172C36",
            art="#5BA9CE",
            danger="#FF8D8D",
            danger_bg="#422222",
            warn="#F7C234",
            warn_bg="#3F3216",
            success="#55CCE0",
            success_bg="#17333B",
            subtle="#231E13",
            pill_bg="#362E1D",
            divider="#3C331F",
            swatch="#F2B818",
            card_radius=20,
            btn_radius=12,
            hero_art="sponge",
            greeting="海底亮灯啦，明天继续元气满满 ○°",
            is_dark=True,
        ),
    },
}

# 默认浅色/深色指向基础版「暖纸手账」，保持外部引用与单元测试兼容
LIGHT = SKINS["paper"]["light"]
DARK = SKINS["paper"]["dark"]


def resolve_theme(skin: str, dark: bool) -> Theme:
    pair = SKINS.get(skin, SKINS["paper"])
    return pair["dark"] if dark else pair["light"]


def apply_theme(app: QApplication, theme: Theme) -> None:
    current_style = app.style()
    if isinstance(current_style, DeskFlowStyle):
        current_style.theme = theme
    else:
        app.setStyle(DeskFlowStyle(theme))
    palette = QPalette()
    for role, color in {
        QPalette.ColorRole.Window: theme.canvas,
        QPalette.ColorRole.WindowText: theme.text,
        QPalette.ColorRole.Base: theme.surface,
        QPalette.ColorRole.AlternateBase: theme.subtle,
        QPalette.ColorRole.Text: theme.text,
        QPalette.ColorRole.Button: theme.surface,
        QPalette.ColorRole.ButtonText: theme.text,
        QPalette.ColorRole.Highlight: theme.accent_bg,
        QPalette.ColorRole.HighlightedText: theme.accent,
        QPalette.ColorRole.ToolTipBase: theme.surface,
        QPalette.ColorRole.ToolTipText: theme.text,
        QPalette.ColorRole.PlaceholderText: theme.muted,
    }.items():
        palette.setColor(role, QColor(color))
    app.setPalette(palette)

    cr = theme.card_radius
    br = theme.btn_radius
    hero_r = cr + 4
    is_cartoon = theme.hero_art != "clock"
    border_w = "2px" if is_cartoon else "1px"
    # 卡通模式下让主画布背景透明透出 ThemedCanvas 的手绘场景，卡片按各主题 surface 微透保持文字清晰
    surf_q = QColor(theme.surface)
    card_bg = (
        f"rgba({surf_q.red()}, {surf_q.green()}, {surf_q.blue()}, {232 if not theme.is_dark else 230})"
        if is_cartoon else theme.surface
    )
    primary_bottom = f"border-bottom: 3px solid {theme.action_hover};" if is_cartoon else ""
    check_border = theme.line if not theme.is_dark else theme.art

    app.setStyleSheet(f"""
        * {{ outline: 0; }}
        QWidget {{
            font-family: {UI_FONT_FAMILY};
            font-size: 13px;
            color: {theme.text};
        }}
        QMainWindow {{ background: {theme.canvas}; }}
        QWidget#Canvas, QScrollArea, QWidget#PageViewport {{ background: transparent; }}
        QDialog {{ background: {theme.canvas}; }}
        QScrollArea {{ border: 0; }}

        /* 侧边栏 */
        QFrame#Sidebar {{
            background: {theme.side};
            border-right: 1px solid {theme.line};
        }}
        QLabel[role="navGroup"] {{
            color: {theme.muted};
            font-size: 11px;
            font-weight: 600;
            padding: 6px 12px 2px 12px;
        }}
        QLabel[role="brand"] {{
            font-size: 18px;
            font-weight: 700;
            color: {theme.text};
        }}
        QLabel[role="brandSub"] {{
            font-size: 11px;
            color: {theme.muted};
        }}

        /* 卡片与 Hero */
        QFrame[role="card"] {{
            background: {card_bg};
            border: {border_w} solid {theme.line};
            border-radius: {cr}px;
        }}
        QFrame[role="subtleCard"] {{
            background: {theme.subtle};
            border: 1px solid {theme.divider};
            border-radius: {max(10, cr - 4)}px;
        }}
        QFrame[role="petCard"] {{
            background: {theme.surface};
            border: {border_w} solid {theme.line};
            border-radius: {cr + 2}px;
        }}
        QFrame#Hero {{
            background: qlineargradient(
                x1:0, y1:0, x2:1, y2:1,
                stop:0 {theme.hero}, stop:0.55 {theme.hero_mid}, stop:1 {theme.hero_end}
            );
            border: {border_w} solid {theme.line};
            border-radius: {hero_r}px;
        }}
        QFrame#QuickAddBar {{
            background: {theme.surface};
            border: {border_w} solid {theme.line};
            border-radius: {max(12, cr - 2)}px;
        }}
        QFrame#QuickAddBar:hover {{
            border-color: {theme.art};
        }}
        QFrame#SearchBar {{
            background: {theme.surface};
            border: 1.5px solid {theme.accent};
            border-radius: {max(12, cr - 2)}px;
        }}
        QFrame#SegmentedBar {{
            background: {theme.pill_bg};
            border: 1px solid {theme.divider};
            border-radius: {br + 2}px;
        }}
        QFrame[role="divider"] {{
            background: {theme.divider};
            border: 0;
            max-height: 1px;
            min-height: 1px;
        }}
        QFrame[role="noticeBanner"] {{
            background: {theme.warn_bg};
            border: 1px solid {theme.line};
            border-radius: 12px;
        }}

        /* 排版层级 */
        QLabel[role="title"] {{
            font-size: 26px;
            font-weight: 700;
            color: {theme.text};
        }}
        QLabel[role="subtitle"] {{
            font-size: 12px;
            color: {theme.muted};
        }}
        QLabel[role="greeting"] {{
            font-size: 12.5px;
            color: {theme.muted};
            padding-top: 2px;
        }}
        QLabel[role="section"] {{
            font-size: 15px;
            font-weight: 700;
            color: {theme.text};
        }}
        QLabel[role="cardTitle"] {{
            font-size: 13px;
            font-weight: 600;
            color: {theme.text};
        }}
        QLabel[role="muted"] {{
            color: {theme.muted};
            font-size: 12px;
        }}
        QLabel[role="badge"] {{
            background: {theme.accent_bg};
            color: {theme.accent};
            border-radius: 7px;
            padding: 3px 9px;
            font-size: 11px;
            font-weight: 600;
        }}
        QLabel[role="kbd"] {{
            background: {theme.pill_bg};
            color: {theme.muted};
            border: 1px solid {theme.line};
            border-radius: 5px;
            padding: 1px 6px;
            font-size: 10.5px;
            font-weight: 600;
        }}
        QLabel[role="value"] {{
            font-size: 22px;
            font-weight: 700;
            color: {theme.text};
        }}
        QLabel[role="petValue"] {{
            font-size: 19px;
            font-weight: 700;
            color: {theme.text};
        }}
        QLabel[role="time"] {{
            font-size: 46px;
            font-weight: 700;
            color: {theme.text};
        }}
        QLabel[role="date"] {{
            font-size: 13px;
            color: {theme.accent};
            font-weight: 600;
        }}
        QLabel[role="error"] {{
            color: {theme.danger};
            font-size: 12px;
        }}
        QLabel[role="tile"] {{
            background: {theme.accent_bg};
            border-radius: {max(9, br + 1)}px;
        }}
        QLabel[role="vaultMark"] {{
            background: qlineargradient(
                x1:0, y1:0, x2:1, y2:1,
                stop:0 {theme.accent_bg}, stop:1 {theme.hero_end}
            );
            border: 1px solid {theme.line};
            border-radius: 16px;
        }}

        /* 按钮体系 */
        QPushButton {{
            background: {theme.surface};
            border: 1px solid {theme.line};
            padding: 7px 14px;
            border-radius: {br}px;
            min-height: 20px;
            font-weight: 500;
            text-align: center;
        }}
        QPushButton:hover {{
            background: {theme.hover};
            border-color: {theme.art};
        }}
        QPushButton:pressed {{
            background: {theme.accent_bg};
        }}
        QPushButton[role="primary"] {{
            background: {theme.action};
            border: 1px solid {theme.action};
            {primary_bottom}
            color: #FFFFFF;
            font-weight: 600;
        }}
        QPushButton[role="primary"]:hover {{
            background: {theme.action_hover};
            border-color: {theme.action_hover};
        }}
        QPushButton[role="primary"]:disabled {{
            background: {theme.pill_bg};
            border-color: {theme.line};
            color: {theme.muted};
        }}
        QPushButton[role="ghost"] {{
            background: transparent;
            border: 1px solid transparent;
            color: {theme.muted};
            padding: 5px 10px;
            border-radius: {max(7, br - 1)}px;
            font-size: 12px;
        }}
        QPushButton[role="ghost"]:hover {{
            background: {theme.hover};
            color: {theme.text};
        }}
        QPushButton[role="segment"] {{
            background: transparent;
            border: 0;
            color: {theme.muted};
            padding: 5px 12px;
            border-radius: {max(6, br - 2)}px;
            min-height: 18px;
            font-size: 12px;
            font-weight: 500;
        }}
        QPushButton[role="segment"]:hover {{
            color: {theme.text};
        }}
        QPushButton[role="segment"]:checked {{
            background: {theme.surface};
            color: {theme.text};
            font-weight: 600;
        }}
        QPushButton[role="skinCard"] {{
            background: {theme.subtle};
            border: 1.5px solid {theme.line};
            border-radius: 14px;
            padding: 0px;
            min-height: 132px;
            max-height: 132px;
            text-align: left;
            font-size: 12px;
            font-weight: 500;
        }}
        QPushButton[role="skinCard"]:hover {{
            background: {theme.hover};
            border-color: {theme.art};
        }}
        QPushButton[role="skinCard"]:checked {{
            background: {theme.accent_bg};
            border: 1.5px solid {theme.accent};
            color: {theme.accent};
            font-weight: 700;
        }}
        QPushButton[role="petClose"] {{
            background: transparent;
            border: 1px solid transparent;
            padding: 0;
            min-width: 26px;
            min-height: 26px;
            border-radius: 8px;
            color: {theme.muted};
            font-size: 16px;
        }}
        QPushButton[role="petClose"]:hover {{
            background: {theme.hover};
            color: {theme.text};
        }}
        QPushButton[role="quiet"], QPushButton[role="quietEntry"] {{
            color: {theme.accent};
            background: transparent;
            border: 0;
            padding: 4px 7px;
            border-radius: 7px;
            font-size: 12px;
        }}
        QPushButton[role="quietEntry"] {{
            text-align: left;
            color: {theme.text};
            font-size: 13px;
            padding: 5px 8px;
        }}
        QPushButton[role="quiet"]:hover {{
            background: {theme.accent_bg};
        }}
        QPushButton[role="quietEntry"]:hover {{
            background: {theme.hover};
            color: {theme.accent};
        }}
        QPushButton[role="nav"] {{
            background: transparent;
            border: 1px solid transparent;
            text-align: left;
            padding: 6px 12px;
            border-radius: {br + 1}px;
            font-size: 13.5px;
            font-weight: 500;
            color: {theme.muted};
        }}
        QPushButton[role="nav"]:hover {{
            background: {theme.hover};
            color: {theme.text};
        }}
        QPushButton[role="nav"]:checked {{
            background: {theme.accent_bg};
            color: {theme.accent};
            font-weight: 600;
        }}
        QPushButton[role="searchTrigger"] {{
            background: {theme.subtle};
            border: 1px solid {theme.line};
            text-align: left;
            padding: 7px 10px;
            border-radius: {br + 1}px;
            color: {theme.muted};
            font-size: 12.5px;
        }}
        QPushButton[role="searchTrigger"]:hover {{
            background: {theme.hover};
            border-color: {theme.art};
            color: {theme.text};
        }}
        QPushButton[role="link"] {{
            background: {theme.surface};
            border: {border_w} solid {theme.line};
            padding: 0;
            min-height: 66px;
            border-radius: {cr}px;
        }}
        QPushButton[role="link"]:hover {{
            background: {theme.subtle};
            border-color: {theme.art};
        }}
        QLabel[role="linkArrow"] {{
            background: {theme.subtle};
            border: 1px solid {theme.divider};
            border-radius: {br}px;
        }}
        QPushButton[role="danger"] {{
            color: {theme.danger};
            background: transparent;
            border: 1px solid {theme.line};
        }}
        QPushButton[role="danger"]:hover {{
            background: {theme.danger_bg};
            border-color: {theme.danger};
        }}
        QPushButton[role="danger"]:disabled {{
            color: {theme.muted};
            background: transparent;
            border-color: {theme.divider};
        }}
        QPushButton:disabled {{
            color: {theme.muted};
            background: {theme.subtle};
            border-color: {theme.divider};
        }}

        /* 输入与无框编辑区 */
        QPlainTextEdit, QTextBrowser, QDateTimeEdit, QLineEdit, QSpinBox {{
            background: {theme.surface};
            border: 1px solid {theme.line};
            padding: 7px 11px;
            border-radius: {br + 1}px;
            selection-background-color: {theme.accent_bg};
            selection-color: {theme.text};
        }}
        QPlainTextEdit:focus, QTextBrowser:focus, QDateTimeEdit:focus, QLineEdit:focus, QSpinBox:focus {{
            border-color: {theme.accent};
        }}
        QSpinBox {{
            padding: 6px 28px 6px 11px;
            min-width: 98px;
        }}
        QSpinBox::up-button {{
            subcontrol-origin: border;
            subcontrol-position: top right;
            width: 24px;
            border: 0;
            border-left: 1px solid {theme.divider};
            border-top-right-radius: {br}px;
            background: {theme.subtle};
            margin: 1px 1px 0px 0px;
        }}
        QSpinBox::down-button {{
            subcontrol-origin: border;
            subcontrol-position: bottom right;
            width: 24px;
            border: 0;
            border-left: 1px solid {theme.divider};
            border-top: 1px solid {theme.divider};
            border-bottom-right-radius: {br}px;
            background: {theme.subtle};
            margin: 0px 1px 1px 0px;
        }}
        QSpinBox::up-arrow, QSpinBox::down-arrow {{
            width: 0px;
            height: 0px;
            image: none;
        }}
        QSpinBox::up-button:hover, QSpinBox::down-button:hover {{
            background: {theme.accent_bg};
        }}
        QSpinBox::up-button:pressed, QSpinBox::down-button:pressed {{
            background: {theme.hover};
        }}
        QLineEdit[role="borderless"] {{
            background: transparent;
            border: 0;
            padding: 6px 4px;
            font-size: 14px;
        }}
        QLineEdit[role="searchInput"] {{
            background: transparent;
            border: 0;
            padding: 8px 4px;
            font-size: 16px;
        }}
        QLineEdit[role="noteTitle"] {{
            background: transparent;
            border: 0;
            padding: 4px 0px;
            font-size: 22px;
            font-weight: 700;
            color: {theme.text};
        }}
        QLineEdit[role="noteTitle"]:disabled {{
            color: {theme.muted};
        }}
        QLineEdit[role="noteTags"] {{
            background: {theme.subtle};
            border: 1px solid transparent;
            border-radius: 8px;
            padding: 4px 10px;
            font-size: 12px;
            color: {theme.text};
        }}
        QLineEdit[role="noteTags"]:focus {{
            background: {theme.surface};
            border-color: {theme.accent};
        }}
        QPlainTextEdit[role="noteBody"], QTextBrowser[role="noteBody"] {{
            background: transparent;
            border: 0;
            padding: 6px 2px;
            font-size: 14px;
            color: {theme.text};
        }}

        /* 勾选框与胶囊开关（普通 CheckBox 由 DeskFlowStyle 自绘带白勾的圆角框） */
        QCheckBox {{
            spacing: 7px;
            color: {theme.text};
        }}
        QCheckBox[role="chip"], QCheckBox[role="chipWarm"] {{
            background: {theme.subtle};
            border: 1px solid {theme.line};
            border-radius: 9px;
            padding: 4px 10px;
            font-size: 12px;
            font-weight: 500;
            color: {theme.muted};
            spacing: 0px;
        }}
        QCheckBox[role="chip"]::indicator, QCheckBox[role="chipWarm"]::indicator {{
            width: 0px;
            height: 0px;
            border: 0;
            background: transparent;
        }}
        QCheckBox[role="chip"]:hover {{
            border-color: {theme.art};
            color: {theme.text};
        }}
        QCheckBox[role="chip"]:checked {{
            background: {theme.accent_bg};
            border-color: {theme.accent};
            color: {theme.accent};
            font-weight: 600;
        }}
        QCheckBox[role="chipWarm"]:hover {{
            border-color: {theme.warn};
            color: {theme.text};
        }}
        QCheckBox[role="chipWarm"]:checked {{
            background: {theme.warn_bg};
            border-color: {theme.warn};
            color: {theme.warn};
            font-weight: 600;
        }}

        /* 列表、树与分割条 */
        QSplitter::handle:horizontal {{
            width: 12px;
            background: transparent;
        }}
        QTreeWidget, QListWidget {{
            background: {theme.surface};
            alternate-background-color: {theme.subtle};
            border: {border_w} solid {theme.line};
            border-radius: {cr - 2}px;
            padding: 4px;
        }}
        QListWidget[role="cardList"], QTreeWidget[role="modernList"] {{
            background: {theme.surface};
            border: {border_w} solid {theme.line};
            border-radius: {cr}px;
            padding: 6px;
        }}
        QListWidget[role="searchList"] {{
            background: {theme.surface};
            border: {border_w} solid {theme.line};
            border-radius: {cr - 2}px;
            padding: 6px;
        }}
        QTreeWidget::item {{
            height: 36px;
            border-radius: 8px;
            padding-left: 4px;
        }}
        QTreeWidget::item:hover {{
            background: {theme.hover};
        }}
        QTreeWidget::item:selected {{
            background: {theme.accent_bg};
            color: {theme.accent};
        }}
        QListWidget::item {{
            padding: 7px 10px;
            border-radius: 9px;
        }}
        QListWidget::item:hover {{
            background: {theme.hover};
        }}
        QListWidget::item:selected {{
            background: {theme.accent_bg};
            color: {theme.accent};
        }}
        QHeaderView::section {{
            color: {theme.muted};
            background: {theme.surface};
            border: 0;
            border-bottom: 1px solid {theme.divider};
            padding: 8px 8px;
            font-size: 12px;
            font-weight: 600;
        }}

        /* 下拉框 */
        QComboBox {{
            background: {theme.surface};
            border: 1px solid {theme.line};
            border-radius: {br}px;
            min-height: 20px;
            padding: 6px 28px 6px 11px;
            font-size: 12.5px;
        }}
        QComboBox:hover {{ border-color: {theme.art}; }}
        QComboBox:focus {{ border-color: {theme.accent}; }}
        QComboBox[role="chipCombo"] {{
            background: {theme.subtle};
            border: 1px solid transparent;
            border-radius: 8px;
            min-height: 16px;
            padding: 4px 26px 4px 10px;
            font-size: 12px;
            color: {theme.text};
        }}
        QComboBox[role="chipCombo"]:hover {{ border-color: {theme.line}; }}
        QComboBox::drop-down {{ border: 0; width: 24px; }}
        QComboBox::down-arrow {{ image: none; width: 0; height: 0; }}
        QComboBox QAbstractItemView {{
            background: {theme.surface};
            color: {theme.text};
            border: 1px solid {theme.line};
            border-radius: 10px;
            padding: 4px;
            selection-background-color: {theme.accent_bg};
            selection-color: {theme.accent};
        }}

        /* 滑块、进度条、滚动条与菜单 */
        QSlider::groove:horizontal {{
            background: {theme.pill_bg};
            height: 6px;
            border-radius: 3px;
        }}
        QSlider::sub-page:horizontal {{
            background: {theme.accent};
            border-radius: 3px;
        }}
        QSlider::handle:horizontal {{
            background: {theme.accent};
            width: 16px;
            margin: -5px 0;
            border-radius: 8px;
        }}
        QProgressBar[role="mini"] {{
            background: {theme.pill_bg};
            border: 0;
            border-radius: 3px;
            max-height: 5px;
            min-height: 5px;
        }}
        QProgressBar[role="mini"]::chunk {{
            background: {theme.accent};
            border-radius: 3px;
        }}
        QScrollBar:vertical {{
            background: transparent;
            width: 7px;
            margin: 4px 1px;
        }}
        QScrollBar::handle:vertical {{
            background: {theme.line};
            border-radius: 3px;
            min-height: 28px;
        }}
        QScrollBar::handle:vertical:hover {{ background: {theme.art}; }}
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0px; }}
        QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
        QMenu {{
            background: {theme.surface};
            border: 1px solid {theme.line};
            border-radius: 10px;
            padding: 5px;
        }}
        QMenu::item {{ padding: 7px 20px; border-radius: 6px; }}
        QMenu::item:selected {{ background: {theme.accent_bg}; color: {theme.accent}; }}
        QMenu::separator {{ height: 1px; background: {theme.divider}; margin: 4px 8px; }}
        QToolTip {{
            background: {theme.surface};
            color: {theme.text};
            border: 1px solid {theme.line};
            border-radius: 7px;
            padding: 5px 8px;
        }}
    """)


def markdown_css(theme: Theme) -> str:
    """为备忘录 Markdown 预览提供现代阅读排版样式。"""
    code_bg = theme.subtle if not theme.is_dark else theme.pill_bg
    return f"""
        body {{
            color: {theme.text};
            font-size: 14px;
            line-height: 1.7;
        }}
        h1 {{ font-size: 21px; font-weight: 700; margin-top: 14px; margin-bottom: 8px; }}
        h2 {{ font-size: 17px; font-weight: 700; margin-top: 12px; margin-bottom: 6px; }}
        h3 {{ font-size: 15px; font-weight: 600; margin-top: 10px; margin-bottom: 4px; }}
        p {{ margin-top: 4px; margin-bottom: 8px; }}
        ul, ol {{ margin-top: 4px; margin-bottom: 8px; }}
        li {{ margin-bottom: 3px; }}
        code {{
            background-color: {code_bg};
            color: {theme.accent};
            padding: 1px 4px;
            font-size: 12.5px;
        }}
        pre {{
            background-color: {code_bg};
            padding: 10px 12px;
            border-radius: 8px;
            font-size: 12.5px;
        }}
        blockquote {{
            color: {theme.muted};
            border-left: 3px solid {theme.accent};
            margin-left: 2px;
            padding-left: 10px;
        }}
        hr {{ border: 0; border-top: 1px solid {theme.divider}; margin: 12px 0; }}
    """
