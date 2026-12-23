import sys
import math
import random
from datetime import datetime

from PySide6.QtCore import Qt, QTimer, Signal, QSize
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QFrame, QLabel, QPushButton,
    QVBoxLayout, QHBoxLayout, QGridLayout, QScrollArea, QLineEdit,
    QSizePolicy, QGraphicsDropShadowEffect
)

try:
    import psutil
except ImportError:
    psutil = None


BG = "#07111f"
PANEL = "#0b1b2d"
PANEL_ALT = "#0d2238"
CYAN = "#54e7ff"
BLUE = "#398cff"
MUTED = "#7892aa"
WHITE = "#eaf7ff"
GREEN = "#54e6b0"


class Orb(QWidget):
    """Animated ARVIS core visualizer."""
    def __init__(self):
        super().__init__()
        self.setMinimumSize(280, 280)
        self.phase = 0.0
        self.active = False
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.animate)
        self.timer.start(30)

    def set_active(self, active):
        self.active = active

    def animate(self):
        self.phase += 0.045 if self.active else 0.018
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        side = min(self.width(), self.height())
        cx, cy = self.width() / 2, self.height() / 2
        radius = side * 0.31
        pulse = math.sin(self.phase * (2.2 if self.active else 1.0)) * (8 if self.active else 3)

        glow = QRadialGradient(cx, cy, radius * 1.9)
        glow.setColorAt(0.0, QColor(35, 181, 255, 65 if self.active else 35))
        glow.setColorAt(0.55, QColor(20, 104, 190, 22))
        glow.setColorAt(1.0, QColor(7, 17, 31, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(glow)
        p.drawEllipse(int(cx - radius * 1.9), int(cy - radius * 1.9),
                      int(radius * 3.8), int(radius * 3.8))

        for i, factor in enumerate((1.55, 1.34, 1.16)):
            pen = QPen(QColor(84, 231, 255, 75 + i * 35))
            pen.setWidthF(1.2 if i == 0 else 1.7)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            r = radius * factor + (pulse if i == 2 else 0)
            p.drawEllipse(int(cx-r), int(cy-r), int(2*r), int(2*r))

        core = QRadialGradient(cx - radius * .25, cy - radius * .3, radius * 1.35)
        core.setColorAt(0, QColor("#d8fbff"))
        core.setColorAt(.22, QColor("#65eaff"))
        core.setColorAt(.62, QColor("#167cc8"))
        core.setColorAt(1, QColor("#08294d"))
        p.setPen(QPen(QColor(123, 239, 255, 180), 1.5))
        p.setBrush(core)
        core_r = radius * .72 + pulse * .22
        p.drawEllipse(int(cx-core_r), int(cy-core_r), int(2*core_r), int(2*core_r))

        # Small orbiting particles
        for i in range(8):
            angle = self.phase * (0.7 if i % 2 else -0.55) + i * math.tau / 8
            orbit = radius * (1.12 + .08 * math.sin(self.phase + i))
            x = cx + math.cos(angle) * orbit
            y = cy + math.sin(angle) * orbit
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(84, 231, 255, 190))
            p.drawEllipse(int(x-2.2), int(y-2.2), 4, 4)

        p.end()


class MetricCard(QFrame):
    def __init__(self, label, value="--", unit=""):
        super().__init__()
        self.setObjectName("metricCard")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(15, 12, 15, 12)
        layout.setSpacing(5)
        self.name = QLabel(label.upper())
        self.name.setObjectName("metricName")
        self.value = QLabel(value)
        self.value.setObjectName("metricValue")
        self.unit = QLabel(unit)
        self.unit.setObjectName("metricUnit")
        row = QHBoxLayout()
        row.addWidget(self.value)
        row.addWidget(self.unit)
        row.addStretch()
        layout.addWidget(self.name)
        layout.addLayout(row)

    def set_value(self, value, unit=""):
        self.value.setText(str(value))
        self.unit.setText(unit)


class ChatBubble(QFrame):
    def __init__(self, speaker, message, is_user=False):
        super().__init__()
        self.setObjectName("userBubble" if is_user else "arvisBubble")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(13, 10, 13, 10)
        layout.setSpacing(5)
        title = QLabel(speaker.upper())
        title.setObjectName("bubbleSpeaker")
        body = QLabel(message)
        body.setObjectName("bubbleText")
        body.setWordWrap(True)
        body.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(title)
        layout.addWidget(body)


class MainWindow(QMainWindow):
    user_message = Signal(str)
    microphone_requested = Signal(bool)
    stop_requested = Signal()

    def __init__(self):
        super().__init__()
        self.setWindowTitle("ARVIS")
        self.resize(1440, 900)
        self.setMinimumSize(1120, 720)
        self.state = "DEAFENED"
        self.microphone_enabled = True
        self._build_ui()
        self._apply_style()
        self._start_clock()
        self._start_metrics()

    def _build_ui(self):
        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        main = QVBoxLayout(root)
        main.setContentsMargins(28, 22, 28, 22)
        main.setSpacing(18)

        # Header
        header = QHBoxLayout()
        brand_col = QVBoxLayout()
        brand = QLabel("A R V I S")
        brand.setObjectName("brand")
        subtitle = QLabel("PERSONAL INTELLIGENCE SYSTEM")
        subtitle.setObjectName("eyebrow")
        brand_col.addWidget(brand)
        brand_col.addWidget(subtitle)
        header.addLayout(brand_col)
        header.addStretch()
        self.clock = QLabel("--:--:--")
        self.clock.setObjectName("clock")
        header.addWidget(self.clock)
        header.addSpacing(18)
        self.connection = QLabel("●  CLOUD AI (GROQ)")
        self.connection.setObjectName("connection")
        header.addWidget(self.connection)
        main.addLayout(header)

        line = QFrame()
        line.setObjectName("separator")
        line.setFixedHeight(1)
        main.addWidget(line)

        content = QHBoxLayout()
        content.setSpacing(18)
        main.addLayout(content, 1)

        # Left: system monitor
        left = QVBoxLayout()
        left.setSpacing(12)
        left_title = QLabel("SYSTEM OVERVIEW")
        left_title.setObjectName("sectionTitle")
        left.addWidget(left_title)
        self.cpu = MetricCard("CPU", "--", "%")
        self.ram = MetricCard("Memory", "--", "%")
        self.battery = MetricCard("Battery", "--", "%")
        self.network = MetricCard("Network", "ONLINE")
        for card in (self.cpu, self.ram, self.battery, self.network):
            card.setMinimumHeight(86)
            left.addWidget(card)
        left.addStretch()
        left_note = QLabel("SAFETY\nARVIS asks before closing apps.")
        left_note.setObjectName("smallNote")
        left.addWidget(left_note)
        left_wrap = QFrame()
        left_wrap.setObjectName("sidePanel")
        left_wrap.setLayout(left)
        left_wrap.setFixedWidth(220)
        content.addWidget(left_wrap)

        # Center: orb and state
        center = QVBoxLayout()
        center.setSpacing(8)
        center.addStretch(1)
        self.orb = Orb()
        center.addWidget(self.orb, alignment=Qt.AlignmentFlag.AlignCenter)
        self.state_label = QLabel("DEAFENED")
        self.state_label.setObjectName("stateLabel")
        self.state_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        center.addWidget(self.state_label)
        self.state_hint = QLabel('Say "Hey Jarvis" to activate me')
        self.state_hint.setObjectName("stateHint")
        self.state_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        center.addWidget(self.state_hint)
        center.addStretch(1)

        controls = QHBoxLayout()
        controls.setSpacing(10)
        self.mic_button = QPushButton("◉  DEACTIVATE MIC")
        self.mic_button.setObjectName("primaryButton")
        self.mic_button.clicked.connect(self.toggle_microphone)
        self.stop_button = QPushButton("■  STOP")
        self.stop_button.setObjectName("secondaryButton")
        self.stop_button.clicked.connect(self.stop_assistant)
        self.stop_button.setEnabled(False)
        controls.addWidget(self.mic_button)
        controls.addWidget(self.stop_button)
        center.addLayout(controls)

        center_wrap = QFrame()
        center_wrap.setObjectName("centerPanel")
        center_wrap.setLayout(center)
        content.addWidget(center_wrap, 1)

        # Right: conversation
        right = QVBoxLayout()
        right.setSpacing(12)
        title_row = QHBoxLayout()
        chat_title = QLabel("CONVERSATION")
        chat_title.setObjectName("sectionTitle")
        self.clear_button = QPushButton("CLEAR")
        self.clear_button.setObjectName("textButton")
        self.clear_button.clicked.connect(self.clear_chat)
        title_row.addWidget(chat_title)
        title_row.addStretch()
        title_row.addWidget(self.clear_button)
        right.addLayout(title_row)

        self.chat_scroll = QScrollArea()
        self.chat_scroll.setWidgetResizable(True)
        self.chat_scroll.setObjectName("chatScroll")
        self.chat_body = QWidget()
        self.chat_body.setObjectName("chatBody")
        self.chat_layout = QVBoxLayout(self.chat_body)
        self.chat_layout.setContentsMargins(4, 4, 4, 4)
        self.chat_layout.setSpacing(10)
        self.chat_layout.addStretch()
        self.chat_scroll.setWidget(self.chat_body)
        right.addWidget(self.chat_scroll, 1)

        self.input = QLineEdit()
        self.input.setPlaceholderText("Type a message to ARVIS...")
        self.input.returnPressed.connect(self.send_message)
        send_row = QHBoxLayout()
        send_row.addWidget(self.input, 1)
        send = QPushButton("SEND  ➤")
        send.setObjectName("primaryButton")
        send.clicked.connect(self.send_message)
        send_row.addWidget(send)
        right.addLayout(send_row)

        right_wrap = QFrame()
        right_wrap.setObjectName("sidePanel")
        right_wrap.setLayout(right)
        right_wrap.setFixedWidth(340)
        content.addWidget(right_wrap)

        footer = QHBoxLayout()
        footer_text = QLabel("ARVIS CORE  •  VOICE ENGINE  •  COMPUTER CONTROL")
        footer_text.setObjectName("footer")
        footer.addWidget(footer_text)
        footer.addStretch()
        self.footer_status = QLabel("ARVIS CORE  /  CONNECTING...")
        self.footer_status.setObjectName("footer")
        footer.addWidget(self.footer_status)
        main.addLayout(footer)

        self.add_message("ARVIS", "Say \"Hey Jarvis\" or type a message below.")

    def _apply_style(self):
        self.setStyleSheet(f"""
            QWidget#root {{ background: {BG}; color: {WHITE}; }}
            QFrame#sidePanel, QFrame#centerPanel {{
                background: {PANEL}; border: 1px solid #17334c; border-radius: 18px;
            }}
            QFrame#metricCard {{
                background: {PANEL_ALT}; border: 1px solid #173b57; border-radius: 12px;
            }}
            QLabel#brand {{ color: {WHITE}; font-size: 25px; font-weight: 800; letter-spacing: 7px; }}
            QLabel#eyebrow, QLabel#sectionTitle, QLabel#metricName, QLabel#footer {{
                color: {MUTED}; font-size: 10px; font-weight: 700; letter-spacing: 2px;
            }}
            QLabel#clock {{ color: {CYAN}; font-size: 17px; font-weight: 600; }}
            QLabel#connection {{ color: {GREEN}; font-size: 10px; font-weight: 700; letter-spacing: 1px; }}
            QLabel#metricValue {{ color: {WHITE}; font-size: 24px; font-weight: 700; }}
            QLabel#metricUnit {{ color: {CYAN}; font-size: 12px; }}
            QLabel#smallNote {{ color: {MUTED}; font-size: 10px; line-height: 1.5; }}
            QLabel#stateLabel {{ color: {CYAN}; font-size: 15px; font-weight: 800; letter-spacing: 5px; }}
            QLabel#stateHint {{ color: {MUTED}; font-size: 11px; }}
            QFrame#separator {{ background: #17334c; border: none; }}
            QScrollArea#chatScroll {{ background: transparent; border: none; }}
            QWidget#chatBody {{ background: transparent; }}
            QFrame#arvisBubble {{ background: #102b43; border: 1px solid #1c4966; border-radius: 12px; }}
            QFrame#userBubble {{ background: #123b55; border: 1px solid #22698a; border-radius: 12px; }}
            QLabel#bubbleSpeaker {{ color: {CYAN}; font-size: 9px; font-weight: 800; letter-spacing: 1px; }}
            QLabel#bubbleText {{ color: {WHITE}; font-size: 12px; }}
            QLineEdit {{
                background: #081726; color: {WHITE}; border: 1px solid #1d4561;
                border-radius: 10px; padding: 12px; font-size: 12px;
            }}
            QLineEdit:focus {{ border: 1px solid {CYAN}; }}
            QPushButton {{
                border-radius: 10px; padding: 11px 14px; font-size: 10px;
                font-weight: 800; letter-spacing: 1px;
            }}
            QPushButton#primaryButton {{ background: #12618a; color: white; border: 1px solid #36bde9; }}
            QPushButton#primaryButton:hover {{ background: #187eaa; }}
            QPushButton#secondaryButton {{ background: #15283a; color: #b8cddd; border: 1px solid #34516a; }}
            QPushButton#secondaryButton:hover {{ background: #203c54; }}
            QPushButton#secondaryButton:disabled {{ color: #536879; border-color: #263a4b; }}
            QPushButton#textButton {{ background: transparent; color: {MUTED}; padding: 5px; }}
            QPushButton#textButton:hover {{ color: {CYAN}; }}
        """)

    def _start_clock(self):
        timer = QTimer(self)
        timer.timeout.connect(lambda: self.clock.setText(datetime.now().strftime("%H:%M:%S")))
        timer.start(1000)
        self.clock.setText(datetime.now().strftime("%H:%M:%S"))

    def _start_metrics(self):
        timer = QTimer(self)
        timer.timeout.connect(self.update_metrics)
        timer.start(2000)
        self.update_metrics()

    def update_metrics(self):
        if psutil is None:
            self.cpu.set_value("N/A")
            self.ram.set_value("N/A")
            self.battery.set_value("N/A")
            self.network.set_value("PSUTIL NEEDED")
            return
        self.cpu.set_value(int(psutil.cpu_percent()), "%")
        self.ram.set_value(int(psutil.virtual_memory().percent), "%")
        battery = psutil.sensors_battery()
        self.battery.set_value(int(battery.percent) if battery else "N/A", "%" if battery else "")
        net = psutil.net_if_stats()
        online = any(item.isup for item in net.values()) if net else False
        self.network.set_value("ONLINE" if online else "OFFLINE")

    def set_state(self, state, hint=None):
        self.state = state.upper()
        self.state_label.setText(self.state)
        self.state_hint.setText(hint or {
            "STANDBY": 'Say "Hey Jarvis" to activate me',
            "DEAFENED": 'Say "Hey Jarvis" or one of your wake phrases',
            "MIC OFF": "Microphone is disabled.",
            "TEXT ONLY": "No microphone or speaker. Type to me instead.",
            "LISTENING": "I'm listening. Keep talking naturally.",
            "THINKING": "Processing your request...",
            "SPEAKING": "ARVIS is responding...",
        }.get(self.state, ""))
        self.orb.set_active(self.state not in ("STANDBY", "MIC OFF", "TEXT ONLY"))
        self.stop_button.setEnabled(self.state in ("THINKING", "SPEAKING"))

    def toggle_microphone(self):
        self.microphone_enabled = not self.microphone_enabled
        self.mic_button.setText("◉  DEACTIVATE MIC" if self.microphone_enabled else "◉  ACTIVATE MIC")
        # The voice engine replies with its real state.
        self.microphone_requested.emit(self.microphone_enabled)

    def stop_assistant(self):
        self.stop_requested.emit()

    def add_message(self, speaker, message, is_user=False):
        bubble = ChatBubble(speaker, message, is_user)
        bubble.setMaximumWidth(290)
        self.chat_layout.insertWidget(self.chat_layout.count() - 1, bubble)
        QTimer.singleShot(50, lambda: self.chat_scroll.verticalScrollBar().setValue(
            self.chat_scroll.verticalScrollBar().maximum()))

    def send_message(self):
        message = self.input.text().strip()
        if not message:
            return
        self.input.clear()
        self.add_message("YOU", message, True)
        self.user_message.emit(message)

    def add_arvis_reply(self, message):
        self.add_message("ARVIS", message, False)

    def clear_chat(self):
        while self.chat_layout.count() > 1:
            item = self.chat_layout.takeAt(0)
            widget = item.widget()
            if widget:
                widget.deleteLater()


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("ARVIS")
    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
