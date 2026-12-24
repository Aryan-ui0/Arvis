"""The drawn and reusable pieces of the ARVIS window."""

import html
import math
from collections import deque

from PySide6.QtCore import QPoint, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QGuiApplication, QImage, QPainter, QPainterPath, QPen, QRadialGradient, QTextOption
from PySide6.QtWidgets import QDialog, QFrame, QHBoxLayout, QLabel, QProgressBar, QPushButton, QSizePolicy, QTextEdit, QVBoxLayout, QWidget

CYAN = "#54e7ff"
GREEN = "#54e6b0"
VIOLET = "#a78bfa"
AMBER = "#ffc46b"
SLATE = "#5b7288"
WHITE = "#eaf7ff"
MUTED = "#7892aa"

STATE_COLORS = {
    "LISTENING": CYAN,
    "THINKING": VIOLET,
    "SPEAKING": GREEN,
    "TYPING": AMBER,
    "TEXT ONLY": AMBER,
    "MIC OFF": SLATE,
    "STANDBY": SLATE,
    "DEAFENED": "#3f8fd8",
}


def _blend(old, new, amount):
    return QColor(*(
        round(a + (b - a) * amount)
        for a, b in zip(old.getRgb()[:3], new.getRgb()[:3])
    ))


class Orb(QWidget):
    """The ARVIS core. Moves with the microphone and ARVIS's own voice."""

    clicked = Signal()
    BARS = 72

    def __init__(self):
        super().__init__()
        self.setMinimumSize(170, 170)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName("Wake ARVIS or stop it talking")
        self.state = "DEAFENED"
        self.color = QColor(STATE_COLORS[self.state])
        self.level_source = lambda: (0.0, 0.0)
        self.level = 0.0
        self.history = deque([0.0] * (self.BARS // 2), maxlen=self.BARS // 2)
        self.phase = 0.0
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.animate)
        self.timer.start(33)

    def set_state(self, state):
        self.state = state

    def animate(self):
        if not self.isVisible() or self.window().isMinimized():
            return
        microphone, voice = self.level_source()
        target = {"SPEAKING": voice, "LISTENING": microphone, "TYPING": microphone,
                  "DEAFENED": microphone * 0.5}.get(self.state, 0.0)
        # Quiet speech should still be visible.
        target = min(1.0, target) ** 0.5
        self.level += (target - self.level) * (0.6 if target > self.level else 0.18)
        self.history.appendleft(self.level)
        self.color = _blend(self.color, QColor(STATE_COLORS.get(self.state, CYAN)), 0.12)
        self.phase += {"THINKING": 0.09, "SPEAKING": 0.05, "LISTENING": 0.04}.get(self.state, 0.015)
        self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.pos()):
            self.clicked.emit()

    def _shade(self, alpha):
        color = QColor(self.color)
        color.setAlpha(alpha)
        return color

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        center = QPointF(self.width() / 2, self.height() / 2)
        size = min(self.width(), self.height())
        radius = size * 0.2 * (1 + 0.03 * math.sin(self.phase * 1.7) + 0.16 * self.level)

        glow = QRadialGradient(center, size * 0.5)
        glow.setColorAt(0, self._shade(80 + int(70 * self.level)))
        glow.setColorAt(0.55, self._shade(22))
        glow.setColorAt(1, self._shade(0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(glow)
        p.drawEllipse(center, size * 0.5, size * 0.5)

        # Sound bars. New sound starts at the top and travels down both sides.
        inner = size * 0.315
        for i in range(self.BARS):
            step = i if i < self.BARS // 2 else self.BARS - 1 - i
            value = self.history[step]
            angle = math.tau * (i + 0.5) / self.BARS - math.pi / 2
            length = size * (0.008 + 0.13 * value * (0.65 + 0.35 * math.sin(i * 2.4 + self.phase * 3)))
            pen = QPen(self._shade(70 + int(170 * value)), max(1.6, size * 0.007))
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            way = QPointF(math.cos(angle), math.sin(angle))
            p.drawLine(center + way * inner, center + way * (inner + length))

        # Turning arcs, faster while thinking.
        p.setBrush(Qt.BrushStyle.NoBrush)
        for factor, speed, span, alpha in ((0.285, 1.0, 100, 200), (0.265, -0.7, 60, 130)):
            pen = QPen(self._shade(alpha), 2)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            r = size * factor
            box = QRectF(center.x() - r, center.y() - r, 2 * r, 2 * r)
            start = math.degrees(self.phase * speed)
            for turn in (0, 180):
                p.drawArc(box, int((start + turn) * 16), span * 16)

        core = QRadialGradient(center - QPointF(radius * 0.3, radius * 0.35), radius * 1.5)
        core.setColorAt(0, QColor("#f4feff"))
        core.setColorAt(0.25, self.color.lighter(130))
        core.setColorAt(0.7, self.color.darker(190))
        core.setColorAt(1, self.color.darker(420))
        p.setPen(QPen(self._shade(200), 1.4))
        p.setBrush(core)
        p.drawEllipse(center, radius, radius)
        p.end()


class Gauge(QWidget):
    """A ring that fills up, with a line of recent values below."""

    def __init__(self, name, color=CYAN):
        super().__init__()
        self.setFixedHeight(104)
        self.name = name
        self.color = color
        self.value = None
        self.recent = deque(maxlen=30)
        self.note = ""

    def set_value(self, value, note="", color=None):
        self.value = value
        self.note = note
        self.color = color or self.color
        if value is not None:
            self.recent.append(value)
        self.setAccessibleName(f"{self.name} {'unknown' if value is None else f'{value:.0f} percent'}")
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        size = 58
        box = QRectF((self.width() - size) / 2, 4, size, size)

        pen = QPen(QColor("#16304a"), 5)
        p.setPen(pen)
        p.drawEllipse(box)

        if self.value is not None:
            pen = QPen(QColor(self.color), 5)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.drawArc(box, 90 * 16, -int(self.value * 3.6 * 16))

        font = QFont(self.font())
        font.setPixelSize(15)
        font.setBold(True)
        p.setFont(font)
        p.setPen(QColor(WHITE))
        p.drawText(box, Qt.AlignmentFlag.AlignCenter,
                   "--" if self.value is None else f"{self.value:.0f}%")

        font.setPixelSize(10)
        p.setFont(font)
        p.setPen(QColor(MUTED))
        p.drawText(QRectF(0, 66, self.width(), 14), Qt.AlignmentFlag.AlignCenter, self.name)

        if self.note:
            p.drawText(QRectF(0, 84, self.width(), 14), Qt.AlignmentFlag.AlignCenter, self.note)
        elif len(self.recent) > 1:
            left, width, top, height = 8, self.width() - 16, 84, 16
            path = QPainterPath()
            for i, value in enumerate(self.recent):
                x = left + width * i / (self.recent.maxlen - 1)
                y = top + height * (1 - value / 100)
                path.lineTo(x, y) if i else path.moveTo(x, y)
            p.setPen(QPen(QColor(self.color), 1.3))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(path)
        p.end()


class ChatBubble(QFrame):
    def __init__(self, speaker, message, time_text="", is_user=False):
        super().__init__()
        self.setObjectName("userBubble" if is_user else "arvisBubble")
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Maximum)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(13, 9, 13, 10)
        layout.setSpacing(4)
        top = QHBoxLayout()
        title = QLabel(speaker.upper())
        title.setObjectName("bubbleSpeaker")
        when = QLabel(time_text)
        when.setObjectName("bubbleTime")
        top.addWidget(title)
        top.addStretch()
        top.addWidget(when)
        # Plain text, so nothing in a message can turn into a link or picture.
        self.body = QTextEdit()
        self.body.setObjectName("bubbleText")
        self.body.setReadOnly(True)
        self.body.setPlainText(message)
        self.body.setAccessibleName(f"{speaker}: {message}")
        self.body.setFrameShape(QFrame.Shape.NoFrame)
        self.body.document().setDocumentMargin(0)
        self.body.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.body.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.body.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        layout.addLayout(top)
        layout.addWidget(self.body)

    def fit(self, widest):
        """Make the bubble just big enough for its text."""

        self.body.ensurePolished()
        document = self.body.document()
        document.setDefaultFont(self.body.font())
        document.setTextWidth(-1)
        width = max(90, min(widest, math.ceil(document.idealWidth()) + 2))
        document.setTextWidth(width)
        self.body.setFixedSize(width, math.ceil(document.size().height()) + 1)


class ThinkingDots(QFrame):
    def __init__(self):
        super().__init__()
        self.setObjectName("arvisBubble")
        self.setFixedSize(66, 34)
        self.step = 0
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._next)

    def _next(self):
        self.step += 1
        self.update()

    def showEvent(self, event):
        self.timer.start(220)

    def hideEvent(self, event):
        self.timer.stop()

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        for i in range(3):
            color = QColor(VIOLET)
            color.setAlpha(255 if self.step % 3 == i else 90)
            p.setBrush(color)
            p.drawEllipse(QPointF(19 + i * 14, 17), 3.6, 3.6)
        p.end()


class ListRow(QFrame):
    """A line of text with a button to remove it."""

    removed = Signal()

    def __init__(self, title, detail, remove_text):
        super().__init__()
        self.setObjectName("listRow")
        row = QHBoxLayout(self)
        row.setContentsMargins(11, 8, 6, 8)
        words = QVBoxLayout()
        words.setSpacing(2)
        text = QLabel(title)
        text.setObjectName("rowTitle")
        text.setWordWrap(True)
        text.setTextFormat(Qt.TextFormat.PlainText)
        self.detail = QLabel(detail)
        self.detail.setObjectName("rowDetail")
        words.addWidget(text)
        words.addWidget(self.detail)
        button = QPushButton("\u2715")
        button.setObjectName("removeButton")
        button.setFixedSize(26, 26)
        button.setToolTip(remove_text)
        button.setAccessibleName(remove_text)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(self.removed)
        row.addLayout(words, 1)
        row.addWidget(button, alignment=Qt.AlignmentFlag.AlignTop)


class CameraView(QWidget):
    """The live camera picture. It is only kept while it is on the screen."""

    # Called for the latest picture, as rows of red, green and blue, or None.
    source = None
    # True while a screenshot is taken, so your camera is never in it.
    covered = False

    def __init__(self, width):
        super().__init__()
        # It gets smaller when the window has less room.
        self.setMinimumSize(width // 2, width * 3 // 8)
        self.setMaximumSize(width, width * 3 // 4)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.wanted = QSize(width, width * 3 // 4)
        self.image = None
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)

    def sizeHint(self):
        return self.wanted

    def showEvent(self, event):
        self.timer.start(66)

    def hideEvent(self, event):
        self.timer.stop()
        self.image = None

    def refresh(self):
        source = CameraView.source
        picture = source() if source and not CameraView.covered else None
        if picture is None:
            self.image = None
        else:
            height, width = picture.shape[:2]
            self.image = QImage(
                picture.data, width, height, width * 3, QImage.Format.Format_RGB888
            ).copy()
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing
                         | QPainter.RenderHint.SmoothPixmapTransform)
        shown = self.image.size() if self.image else self.wanted
        size = shown.scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio)
        area = QRectF((self.width() - size.width()) / 2, (self.height() - size.height()) / 2,
                      size.width(), size.height())
        shape = QPainterPath()
        shape.addRoundedRect(area.adjusted(1, 1, -1, -1), 10, 10)
        p.fillPath(shape, QColor("#050c16"))
        if self.image is not None:
            p.setClipPath(shape)
            p.drawImage(area, self.image)
            p.setClipping(False)
        p.setPen(QPen(QColor("#24506b"), 1))
        p.drawPath(shape)
        p.end()


class HandPreview(QWidget):
    """A small camera view in the corner, on top of every app while it is on."""

    def __init__(self):
        super().__init__(None, Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool
                         | Qt.WindowType.WindowTransparentForInput
                         | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)
        self.view = CameraView(200)
        self.text = QLabel()
        self.text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.text.setStyleSheet("color: #d8fbff; font-size: 12px; font-weight: 600;")
        layout.addWidget(self.view)
        layout.addWidget(self.text)

    def show_status(self, text):
        if not text:
            self.hide()
            return
        self.text.setText(f"<span style='color:#ff6b6b'>\u25cf</span>&nbsp; {text}")
        if not self.isVisible():
            self.adjustSize()
            corner = QGuiApplication.primaryScreen().availableGeometry().bottomRight()
            self.move(corner.x() - self.width() - 20, corner.y() - self.height() - 20)
            self.show()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(CYAN), 1))
        p.setBrush(QColor("#0b1826"))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 14, 14)
        p.end()


class PointerRing(QWidget):
    """A ring around the pointer while the finger mouse is on."""

    SIZE = 54

    def __init__(self):
        super().__init__(None, Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool
                         | Qt.WindowType.WindowTransparentForInput
                         | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFixedSize(self.SIZE, self.SIZE)
        self.flash = 0.0
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.follow)

    def show_status(self, text, pointing):
        """Shown while the finger is pointing. It fills for a moment on a click."""
        if not (pointing and text in ("Pointing", "Pinch", "Click!")):
            self.timer.stop()
            self.hide()
            return
        if text == "Click!":
            self.flash = 1.0
        if not self.isVisible():
            self.follow()
            self.show()
            self.timer.start(16)

    def follow(self):
        self.move(QCursor.pos() - QPoint(self.SIZE // 2, self.SIZE // 2))
        if self.flash > 0:
            self.flash = max(0.0, self.flash - 0.06)
            self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        middle = QPointF(self.SIZE / 2, self.SIZE / 2)
        radius = self.SIZE / 2 - 5 - 8 * self.flash
        fill = QColor(CYAN)
        fill.setAlpha(int(40 + 150 * self.flash))
        p.setBrush(fill)
        # A dark edge keeps it visible on white pages.
        p.setPen(QPen(QColor(6, 36, 51, 200), 5))
        p.drawEllipse(middle, radius, radius)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(CYAN), 2.5))
        p.drawEllipse(middle, radius, radius)
        p.end()


class TypingLabel(QWidget):
    """Shows on top of everything that ARVIS is typing what it hears."""

    def __init__(self):
        super().__init__(None, Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool
                         | Qt.WindowType.WindowTransparentForInput
                         | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 9, 18, 9)
        self.text = QLabel()
        self.text.setStyleSheet("color: #d8fbff; font-size: 13px; font-weight: 600;")
        layout.addWidget(self.text)

    def show_status(self, on, problem=""):
        if not on:
            self.hide()
            return
        color = AMBER if problem else GREEN
        text = problem or "Typing what you say. Say \"stop typing\" to finish"
        self.text.setText(f"<span style='color:{color}'>\u25cf</span>&nbsp; {html.escape(text)}")
        self.adjustSize()
        screen = QGuiApplication.primaryScreen().availableGeometry()
        self.move(screen.center().x() - self.width() // 2, screen.top() + 14)
        self.show()

    paintEvent = HandPreview.paintEvent


class NumberLabels(QWidget):
    """Numbers drawn over the browser. The mouse goes straight through them."""

    def __init__(self):
        super().__init__(None, Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool
                         | Qt.WindowType.WindowTransparentForInput
                         | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.spots = []
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.hide)

    def show_areas(self, areas, seconds):
        """Areas are in real pixels, as Windows gives them."""
        self.timer.stop()
        if not areas:
            self.hide()
            return
        x = sum(a[0] + a[2] for a in areas) / len(areas) / 2
        y = sum(a[1] + a[3] for a in areas) / len(areas) / 2
        screen = self._screen_at(x, y)
        shape, scale = screen.geometry(), screen.devicePixelRatio()
        # A screen's corner is in real pixels, but its size is scaled.
        self.spots = [QPointF((a[0] - shape.x()) / scale, (a[1] - shape.y()) / scale)
                      for a in areas]
        self.setGeometry(shape)
        self.show()
        self.update()
        self.timer.start(int(seconds * 1000))

    def _screen_at(self, x, y):
        for screen in QGuiApplication.screens():
            shape, scale = screen.geometry(), screen.devicePixelRatio()
            if 0 <= x - shape.x() < shape.width() * scale \
                    and 0 <= y - shape.y() < shape.height() * scale:
                return screen
        return QGuiApplication.primaryScreen()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        font = QFont(self.font())
        font.setPixelSize(13)
        font.setBold(True)
        p.setFont(font)
        for number, spot in enumerate(self.spots, 1):
            box = QRectF(max(0, spot.x() - 6), max(0, spot.y() - 8), 17 + 8 * (number > 9), 18)
            p.setPen(QPen(QColor("#062433"), 1))
            p.setBrush(QColor(CYAN))
            p.drawRoundedRect(box, 5, 5)
            p.drawText(box, Qt.AlignmentFlag.AlignCenter, str(number))
        p.end()


class PracticeDialog(QDialog):
    """Shows the sentences to read while ARVIS learns the user's voice."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Teach ARVIS your voice")
        self.setObjectName("settings")
        self.setMinimumWidth(520)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 24, 28, 22)
        layout.setSpacing(14)

        self.count = QLabel()
        self.count.setObjectName("sectionTitle")
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(6)
        self.bar.setStyleSheet(
            f"QProgressBar {{background: #14283c; border: 0; border-radius: 3px;}}"
            f"QProgressBar::chunk {{background: {CYAN}; border-radius: 3px;}}")
        self.note = QLabel()
        self.note.setObjectName("rowDetail")
        self.sentence = QLabel()
        self.sentence.setWordWrap(True)
        self.sentence.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.sentence.setMinimumHeight(110)
        self.sentence.setStyleSheet("font-size: 23px; font-weight: 600; color: #f4feff;")
        self.problem = QLabel()
        self.problem.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.problem.setStyleSheet(f"color: {AMBER}; font-weight: 600;")
        tip = QLabel("Read it, then wait a second. It goes on by itself. "
                     "Only you should talk. The recordings are not saved.")
        tip.setObjectName("rowDetail")
        tip.setWordWrap(True)
        cancel = QPushButton("Cancel")
        cancel.setObjectName("secondaryButton")
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        for item in (self.count, self.bar, self.note, self.sentence, self.problem, tip):
            layout.addWidget(item)
        layout.addWidget(cancel, 0, Qt.AlignmentFlag.AlignRight)

    def update_step(self, step):
        if step.get("loading"):
            self.count.setText("GETTING READY")
            self.sentence.setText("Downloading the voice model, 26 MB...")
            self.bar.setValue(0)
            return
        self.count.setText(f"{step['step']} OF {step['total']}")
        self.bar.setRange(0, step["total"])
        self.bar.setValue(step["step"] - 1)
        self.note.setText(step["note"])
        self.sentence.setText(f"\u201c{step['text']}\u201d")
        self.problem.setText(step["problem"])
