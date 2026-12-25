import os
import sys
import threading
import time
from datetime import datetime

from PySide6.QtCore import QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QIcon, QImage, QImageReader, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QApplication, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMainWindow,
    QPushButton, QSizePolicy, QScrollArea, QStackedWidget, QToolButton, QVBoxLayout, QWidget
)

try:
    import psutil
except ImportError:
    psutil = None

from arvis.control import computer_control as control
from arvis.window.ui_settings import SettingsDialog
from arvis.window.ui_widgets import (
    AMBER, CYAN, GREEN, MUTED, STATE_COLORS, WHITE, ChatBubble, Gauge, ListRow, Orb,
    CameraView, ThinkingDots
)

BG = "#060d18"
PANEL = "#0b1726"
RAISED = "#0f2236"
LINE = "#18314a"

MAX_BUBBLES = 200
SHOTS_SHOWN = 6

# What the button says, and what it asks ARVIS.
QUICK_ACTIONS = (
    ("Screenshot", "take a screenshot"),
    ("Read my screen", "what's on my screen"),
    ("Explain copied", "explain what I copied"),
    ("5 min timer", "set a timer for 5 minutes"),
    ("Weather", "what's the weather"),
    ("Today's news", "what are the top news stories today"),
    ("Hand control", "hand control"),
)


def countdown(due):
    seconds = max(0, round(due - time.time()))
    days, rest = divmod(seconds, 86400)
    hours, rest = divmod(rest, 3600)
    minutes, seconds = divmod(rest, 60)
    if days:
        return f"in {days}d {hours}h"
    if hours:
        return f"in {hours}h {minutes:02}m"
    return f"in {minutes}:{seconds:02}"


def greeting(hour):
    if 5 <= hour < 12:
        return "Good morning"
    if 12 <= hour < 17:
        return "Good afternoon"
    return "Good evening"


class MainWindow(QMainWindow):
    user_message = Signal(str)
    camera_off_requested = Signal()
    learn_voice_requested = Signal()
    microphone_requested = Signal(bool)
    stop_requested = Signal()
    wake_requested = Signal()
    preview_requested = Signal()
    thumbnail_ready = Signal(str, QImage)

    def __init__(self):
        super().__init__()
        self.setWindowTitle("ARVIS")
        self.setMinimumSize(1060, 600)
        screen = QApplication.primaryScreen().availableGeometry()
        self.resize(min(1360, screen.width() - 40), min(860, screen.height() - 60))
        self.state = "DEAFENED"
        self.microphone_enabled = True
        self.sent = []
        self.sent_position = 0
        self.shots = []
        self.thumbnails = {}
        self.shown = {}
        self._build_ui()
        self._apply_style()
        self._add_shortcuts()
        self.thumbnail_ready.connect(self._show_thumbnail)
        self._every(1000, self._tick)
        self._every(2000, self.update_metrics)
        self._every(3000, self.refresh_panels)

    def _every(self, milliseconds, action):
        timer = QTimer(self)
        timer.timeout.connect(action)
        timer.start(milliseconds)
        action()

    # ==================================================
    # LAYOUT
    # ==================================================

    def _build_ui(self):
        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        main = QVBoxLayout(root)
        main.setContentsMargins(24, 18, 24, 14)
        main.setSpacing(16)
        main.addLayout(self._build_header())

        content = QHBoxLayout()
        content.setSpacing(16)
        content.addWidget(self._build_left())
        content.addWidget(self._build_center(), 1)
        right = QVBoxLayout()
        right.setSpacing(16)
        right.addWidget(self._build_camera())
        right.addWidget(self._build_chat(), 1)
        content.addLayout(right)
        main.addLayout(content, 1)

        footer = QHBoxLayout()
        hotkey = control.SETTINGS["hotkey"].strip()
        anywhere = f"{hotkey.title()}  open from anywhere     " if hotkey else ""
        keys = QLabel(anywhere + "Ctrl+M  microphone     Esc  stop talking     Ctrl+K  type     \u2191  last message")
        keys.setObjectName("footer")
        self.footer_status = QLabel("ARVIS CORE  /  CONNECTING...")
        self.footer_status.setObjectName("footer")
        footer.addWidget(keys)
        footer.addStretch()
        footer.addWidget(self.footer_status)
        main.addLayout(footer)

        self.add_message("ARVIS", "Say \"Hey Jarvis\", click the orb, or type a message below.")

    def _build_header(self):
        header = QHBoxLayout()
        header.setSpacing(16)
        brand = QLabel("ARVIS")
        brand.setObjectName("brand")
        self.greeting = QLabel()
        self.greeting.setObjectName("greeting")
        self.clock = QLabel()
        self.clock.setObjectName("clock")
        self.connection = QLabel()
        self.connection.setObjectName("connection")
        settings = self._button("Settings", "secondaryButton", self.open_settings)
        header.addWidget(brand)
        header.addWidget(self.greeting)
        header.addStretch()
        header.addWidget(self.connection)
        header.addWidget(self.clock)
        header.addWidget(settings)
        return header

    def _build_left(self):
        side = QVBoxLayout()
        side.setSpacing(16)

        system, box = self._panel("SYSTEM")
        gauges = QHBoxLayout()
        gauges.setSpacing(4)
        self.cpu = Gauge("CPU")
        self.ram = Gauge("MEMORY")
        self.battery = Gauge("BATTERY", GREEN)
        for gauge in (self.cpu, self.ram, self.battery):
            gauges.addWidget(gauge)
        box.addLayout(gauges)
        side.addWidget(system)

        shots, box = self._panel("SCREENSHOTS", ("Open folder", self.open_screenshots))
        self.shot_grid = QGridLayout()
        self.shot_grid.setSpacing(8)
        self.shot_buttons = []
        for i in range(SHOTS_SHOWN):
            button = QToolButton()
            button.setObjectName("shot")
            button.setFixedSize(82, 54)
            button.setIconSize(QSize(78, 50))
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _=False, n=i: self.open_shot(n))
            button.hide()
            self.shot_buttons.append(button)
            self.shot_grid.addWidget(button, i // 3, i % 3, Qt.AlignmentFlag.AlignLeft)
        self.shot_grid.setColumnStretch(3, 1)
        self.no_shots = self._hint("None yet. Say \"take a screenshot\".")
        box.addWidget(self.no_shots)
        box.addLayout(self.shot_grid)
        side.addWidget(shots)

        lists, box = self._panel()
        tabs = QHBoxLayout()
        tabs.setSpacing(6)
        self.list_stack = QStackedWidget()
        self.reminder_tab = self._tab("Reminders", 0, tabs)
        self.memory_tab = self._tab("Memory", 1, tabs)
        tabs.addStretch()
        box.addLayout(tabs)
        self.reminder_rows = self._scroll_list()
        self.memory_rows = self._scroll_list()
        box.addWidget(self.list_stack, 1)
        self.reminder_tab.setChecked(True)
        side.addWidget(lists, 1)

        wrap = QWidget()
        wrap.setLayout(side)
        side.setContentsMargins(0, 0, 0, 0)
        wrap.setFixedWidth(300)
        return wrap

    def _build_center(self):
        panel, box = self._panel()
        self.orb = Orb()
        self.orb.clicked.connect(self.orb_clicked)
        self.orb.setToolTip("Click to wake ARVIS, or to stop it talking")
        self.state_label = QLabel()
        self.state_label.setObjectName("stateLabel")
        self.state_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.state_hint = QLabel()
        self.state_hint.setObjectName("stateHint")
        self.state_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        box.addWidget(self.orb, 1)
        box.addWidget(self.state_label)
        box.addWidget(self.state_hint)
        box.addSpacing(10)

        grid = QGridLayout()
        grid.setSpacing(8)
        actions = list(QUICK_ACTIONS) + [
            (f"{name.capitalize()} mode", f"{name} mode")
            for name in list(control.SETTINGS["modes"])[:3]
        ]
        for i, (label, command) in enumerate(actions):
            grid.addWidget(self._button(
                label, "chip", lambda _=False, text=command: self.send_text(text)
            ), i // 3, i % 3)
        box.addLayout(grid)
        box.addSpacing(6)

        controls = QHBoxLayout()
        controls.setSpacing(8)
        self.mic_button = self._button("Turn microphone off", "secondaryButton", self.toggle_microphone)
        self.stop_button = self._button("Stop talking", "secondaryButton", self.stop_assistant)
        controls.addWidget(self.mic_button)
        controls.addWidget(self.stop_button)
        box.addLayout(controls)
        self.set_state(self.state)
        return panel

    def _build_camera(self):
        """Only there while the camera is on."""
        self.camera_panel, box = self._panel(
            "CAMERA", ("Turn off", self.camera_off_requested.emit))
        self.camera_text = QLabel()
        self.camera_text.setObjectName("rowTitle")
        self.camera_text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        view = CameraView(300)
        box.addWidget(view, 1)
        box.addWidget(self.camera_text)
        self.camera_tips = self._hint(self.GESTURE_TIPS)
        self.camera_tips.setAlignment(Qt.AlignmentFlag.AlignCenter)
        box.addWidget(self.camera_tips)
        self.mouse_button = self._button(
            "Finger mouse", "chip", lambda: self.send_text("finger mouse"))
        box.addWidget(self.mouse_button)
        self.camera_panel.setFixedWidth(340)
        self.camera_panel.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Maximum)
        self.camera_panel.hide()
        return self.camera_panel

    GESTURE_TIPS = ("1 finger: up  \u00b7  2: down  \u00b7  3: next tab\n"
                    "Palm: pause  \u00b7  pinch: volume  \u00b7  fist: quiet")
    MOUSE_TIPS = ("Point: move  \u00b7  touch with thumb: click\n"
                  "2 fingers: down  \u00b7  3: up  \u00b7  fist: quiet")

    def show_camera(self, text, mouse=False):
        """Show what the camera sees and understood. Empty when it is off."""
        self.camera_tips.setText(self.MOUSE_TIPS if mouse else self.GESTURE_TIPS)
        self.mouse_button.setText("Back to gestures" if mouse else "Finger mouse")
        self.camera_text.setText(text)
        self.camera_panel.setVisible(bool(text))

    def _build_chat(self):
        panel, box = self._panel("CONVERSATION", ("Clear", self.clear_chat))
        self.chat_scroll = QScrollArea()
        self.chat_scroll.setWidgetResizable(True)
        self.chat_scroll.setObjectName("plainScroll")
        self.chat_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        body.setObjectName("plainBody")
        self.chat_layout = QVBoxLayout(body)
        self.chat_layout.setContentsMargins(0, 0, 6, 0)
        self.chat_layout.setSpacing(10)
        self.dots = ThinkingDots()
        self.dots.hide()
        self.chat_layout.addWidget(self.dots)
        self.chat_layout.addStretch()
        self.chat_scroll.setWidget(body)
        # Follow new messages, unless the user has scrolled up to read.
        self.follow = True
        bar = self.chat_scroll.verticalScrollBar()
        bar.rangeChanged.connect(lambda _, top: self.follow and bar.setValue(top))
        bar.valueChanged.connect(self._scrolled)
        box.addWidget(self.chat_scroll, 1)

        row = QHBoxLayout()
        row.setSpacing(8)
        self.input = QLineEdit()
        self.input.setPlaceholderText("Type a message...")
        self.input.returnPressed.connect(self.send_message)
        self.input.installEventFilter(self)
        row.addWidget(self.input, 1)
        row.addWidget(self._button("Send", "primaryButton", self.send_message))
        box.addLayout(row)
        panel.setFixedWidth(340)
        return panel

    # Small helpers for building the layout.

    def _panel(self, title="", action=None):
        panel = QFrame()
        panel.setObjectName("panel")
        box = QVBoxLayout(panel)
        box.setContentsMargins(16, 14, 16, 16)
        box.setSpacing(10)
        if title:
            top = QHBoxLayout()
            label = QLabel(title)
            label.setObjectName("sectionTitle")
            top.addWidget(label)
            top.addStretch()
            if action:
                top.addWidget(self._button(action[0], "textButton", action[1]))
            box.addLayout(top)
        return panel, box

    def _button(self, text, name, action):
        button = QPushButton(text)
        button.setObjectName(name)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(action)
        return button

    def _hint(self, text):
        label = QLabel(text)
        label.setObjectName("rowDetail")
        label.setWordWrap(True)
        return label

    def _tab(self, text, page, layout):
        button = self._button(text, "tab", lambda: self.list_stack.setCurrentIndex(page))
        button.setCheckable(True)
        button.setAutoExclusive(True)
        layout.addWidget(button)
        return button

    def _scroll_list(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setObjectName("plainScroll")
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        body.setObjectName("plainBody")
        rows = QVBoxLayout(body)
        rows.setContentsMargins(0, 0, 4, 0)
        rows.setSpacing(8)
        scroll.setWidget(body)
        self.list_stack.addWidget(scroll)
        return rows

    def _apply_style(self):
        self.setStyleSheet(f"""
            QWidget {{ color: {WHITE}; font-family: "Segoe UI", "Inter", sans-serif; font-size: 13px; }}
            QWidget#root, QDialog#settings {{ background: {BG}; }}
            QFrame#panel {{ background: {PANEL}; border: 1px solid {LINE}; border-radius: 14px; }}
            QLabel#brand {{ font-size: 24px; font-weight: 800; letter-spacing: 5px; }}
            QLabel#greeting {{ color: {MUTED}; font-size: 14px; }}
            QLabel#clock {{ color: {CYAN}; font-size: 15px; font-weight: 600; }}
            QLabel#connection {{ color: {GREEN}; font-size: 12px; }}
            QLabel#sectionTitle {{ color: {MUTED}; font-size: 11px; font-weight: 700; letter-spacing: 1px; }}
            QLabel#footer {{ color: {MUTED}; font-size: 11px; }}
            QLabel#stateLabel {{ font-size: 17px; font-weight: 800; letter-spacing: 4px; }}
            QLabel#stateHint {{ color: {MUTED}; }}
            QScrollArea#plainScroll, QWidget#plainBody, QStackedWidget {{ background: transparent; border: none; }}
            QFrame#listRow {{ background: {RAISED}; border-radius: 9px; }}
            QLabel#rowDetail {{ color: {MUTED}; font-size: 12px; }}
            QFrame#arvisBubble {{ background: {RAISED}; border: 1px solid {LINE}; border-radius: 12px; }}
            QFrame#userBubble {{ background: #11486a; border: 1px solid #1c6189; border-radius: 12px; }}
            QLabel#bubbleSpeaker {{ color: {CYAN}; font-size: 10px; font-weight: 800; letter-spacing: 1px; }}
            QTextEdit#bubbleText {{ background: transparent; border: none; padding: 0; }}
            QLabel#bubbleTime {{ color: #8fa9bf; font-size: 10px; }}
            QLineEdit, QComboBox, QSpinBox {{
                background: #081320; border: 1px solid #1d4561; border-radius: 9px; padding: 9px 11px;
                selection-background-color: #1c6189;
            }}
            QLineEdit:focus, QComboBox:focus, QSpinBox:focus {{ border-color: {CYAN}; }}
            QComboBox QAbstractItemView {{ background: {PANEL}; selection-background-color: #11486a; }}
            QPushButton {{ border-radius: 9px; padding: 9px 14px; font-weight: 600; }}
            QPushButton#primaryButton {{ background: #12709f; border: 1px solid #2fa9d6; }}
            QPushButton#primaryButton:hover {{ background: #1886bd; }}
            QPushButton#secondaryButton, QPushButton#chip {{ background: {RAISED}; border: 1px solid {LINE}; }}
            QPushButton#secondaryButton:hover, QPushButton#chip:hover {{ background: #163450; border-color: #2b6b93; }}
            QPushButton#secondaryButton:disabled {{ color: #4c6377; background: {PANEL}; }}
            QPushButton#chip {{ font-weight: 500; font-size: 12px; padding: 11px 4px; }}
            QPushButton:pressed {{ background: #0c1c2d; }}
            QPushButton:focus, QToolButton:focus {{ border: 1px solid {CYAN}; }}
            QPushButton#textButton {{ color: {CYAN}; background: transparent; border: none; padding: 2px 4px; font-size: 12px; }}
            QPushButton#textButton:hover {{ color: {WHITE}; }}
            QPushButton#tab {{ color: {MUTED}; background: transparent; border: 1px solid transparent; padding: 5px 10px; font-size: 12px; }}
            QPushButton#tab:hover {{ color: {WHITE}; }}
            QPushButton#tab:checked {{ color: {WHITE}; background: {RAISED}; border-color: {LINE}; }}
            QPushButton#removeButton {{ color: {MUTED}; background: transparent; border: none; padding: 0; }}
            QPushButton#removeButton:hover {{ color: #ff8f8f; }}
            QToolButton#shot {{ background: {RAISED}; border: 1px solid {LINE}; border-radius: 7px; padding: 1px; }}
            QToolButton#shot:hover {{ border-color: {CYAN}; }}
            QToolTip {{ color: {WHITE}; background: {RAISED}; border: 1px solid {LINE}; padding: 4px; }}
            QScrollBar:vertical {{ background: transparent; width: 8px; }}
            QScrollBar::handle:vertical {{ background: #1f3d58; border-radius: 4px; min-height: 28px; }}
            QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{
                background: transparent; height: 0;
            }}
            QCheckBox {{ spacing: 9px; }}
            QCheckBox::indicator {{ width: 16px; height: 16px; border: 1px solid #2b6b93; border-radius: 4px; background: #081320; }}
            QCheckBox::indicator:checked {{ background: {CYAN}; border-color: {CYAN}; }}
            QCheckBox:disabled {{ color: #4c6377; }}
            QSlider::groove:horizontal {{ background: {LINE}; height: 4px; border-radius: 2px; }}
            QSlider::handle:horizontal {{ background: {CYAN}; width: 14px; margin: -5px 0; border-radius: 7px; }}
        """)

    def _add_shortcuts(self):
        for keys, action in (
            ("Ctrl+M", self.toggle_microphone),
            ("Esc", self.stop_button.click),
            ("Ctrl+K", self.input.setFocus),
        ):
            QShortcut(QKeySequence(keys), self, activated=action)

    def eventFilter(self, source, event):
        # Up and down bring back earlier messages.
        if source is self.input and event.type() == event.Type.KeyPress and self.sent:
            step = {Qt.Key.Key_Up: -1, Qt.Key.Key_Down: 1}.get(event.key())
            if step:
                self.sent_position = max(0, min(len(self.sent), self.sent_position + step))
                chosen = self.sent[self.sent_position:self.sent_position + 1]
                self.input.setText(chosen[0] if chosen else "")
                return True
        return super().eventFilter(source, event)

    # ==================================================
    # LIVE INFORMATION
    # ==================================================

    def _tick(self):
        now = datetime.now()
        self.clock.setText(now.strftime("%a %d %b   %H:%M:%S"))
        self.greeting.setText(greeting(now.hour))
        for item, row in self.shown.get("reminders", ()):
            row.detail.setText(countdown(item["due"]))

    def update_metrics(self):
        if psutil is None:
            self.connection.setText("Install psutil to see system details")
            return
        self.cpu.set_value(psutil.cpu_percent())
        self.ram.set_value(psutil.virtual_memory().percent)
        battery = psutil.sensors_battery()
        if battery:
            low = battery.percent <= 20 and not battery.power_plugged
            self.battery.set_value(
                battery.percent, "Charging" if battery.power_plugged else "On battery",
                AMBER if low else GREEN
            )
        else:
            self.battery.set_value(None, "No battery")
        net = psutil.net_if_stats()
        online = any(card.isup for name, card in net.items() if not name.lower().startswith("lo"))
        self.connection.setText("\u25cf  Network connected" if online else "\u25cf  No network")
        self.connection.setStyleSheet(f"color: {GREEN if online else AMBER};")

    def refresh_panels(self):
        self._refresh_list(
            "reminders", self.reminder_rows, control.REMINDERS.items,
            lambda item: (item["message"], countdown(item["due"])),
            control.REMINDERS, "Cancel this reminder",
            "Nothing set. Try \"remind me in 20 minutes to drink water\"."
        )
        self._refresh_list(
            "memory", self.memory_rows, control.MEMORY.facts,
            lambda item: (item["fact"], f"Saved {item['saved']}"),
            control.MEMORY, "Forget this",
            "Nothing saved. Try \"remember that my exam is on Friday\"."
        )
        self.refresh_shots()

    def _refresh_list(self, key, layout, items, describe, store, remove_text, empty):
        items = [dict(item) for item in items]
        if key in self.shown and [item for item, _ in self.shown[key]] == items:
            return

        while layout.count():
            widget = layout.takeAt(0).widget()
            if widget:
                widget.deleteLater()

        rows = []
        for item in items:
            row = ListRow(*describe(item), remove_text)
            row.removed.connect(lambda item=item: self._remove(store, item))
            layout.addWidget(row)
            rows.append((item, row))
        if not items:
            layout.addWidget(self._hint(empty))
        layout.addStretch()
        self.shown[key] = rows

    def _remove(self, store, item):
        try:
            store.remove([item])
        except OSError as error:
            self.add_message("ARVIS", f"I couldn't save that change: {error}")
        # After the click has finished, because this deletes the button.
        QTimer.singleShot(0, self.refresh_panels)

    # Screenshots

    def refresh_shots(self):
        try:
            with os.scandir(control.screenshots_folder()) as files:
                found = sorted(
                    ((f.stat().st_mtime, f.path) for f in files if f.name.lower().endswith(".png")),
                    reverse=True
                )[:SHOTS_SHOWN]
        except OSError:
            found = []

        shots = [path for _, path in found]
        if shots == self.shots:
            return
        self.shots = shots
        self.no_shots.setVisible(not shots)
        self.thumbnails = {p: t for p, t in self.thumbnails.items() if p in shots}

        for button, path in zip(self.shot_buttons, shots):
            button.setIcon(self.thumbnails.get(path, QIcon()))
            button.setToolTip(os.path.basename(path))
            button.setAccessibleName(f"Open {os.path.basename(path)}")
            button.show()
        for button in self.shot_buttons[len(shots):]:
            button.hide()

        missing = [path for path in shots if path not in self.thumbnails]
        if missing:
            threading.Thread(target=self._load_thumbnails, args=(missing,), daemon=True).start()

    def _load_thumbnails(self, paths):
        # In the background, because a big screenshot takes a moment to open.
        for path in paths:
            image = QImageReader(path).read()
            if not image.isNull():
                image = image.scaled(156, 100, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                     Qt.TransformationMode.SmoothTransformation).copy(0, 0, 156, 100)
                try:
                    self.thumbnail_ready.emit(path, image)
                except RuntimeError:
                    return  # the window was closed

    def _show_thumbnail(self, path, image):
        if path in self.shots:
            self.thumbnails[path] = QIcon(QPixmap.fromImage(image))
            self.shot_buttons[self.shots.index(path)].setIcon(self.thumbnails[path])

    def open_shot(self, number):
        if number < len(self.shots):
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.shots[number]))

    def open_screenshots(self):
        folder = control.screenshots_folder()
        try:
            os.makedirs(folder, exist_ok=True)
        except OSError as error:
            self.add_message("ARVIS", f"I couldn't open that folder: {error}")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(folder))

    # ==================================================
    # ARVIS'S STATE
    # ==================================================

    def set_state(self, state, hint=None):
        self.state = state.upper()
        name = {"DEAFENED": "ASLEEP"}.get(self.state, self.state)
        self.state_label.setText(name)
        self.state_label.setStyleSheet(f"color: {STATE_COLORS.get(self.state, CYAN)};")
        self.state_hint.setText(hint or {
            "STANDBY": "Not running",
            "DEAFENED": "Say \"Hey Jarvis\" or a wake phrase, or click the orb",
            "MIC OFF": "I can't hear you. You can still type.",
            "TEXT ONLY": "No microphone or speaker. Type to me instead.",
            "LISTENING": "Go ahead. Click the orb to send me to sleep.",
            "TYPING": "Typing what you say. Click the orb to stop.",
            "THINKING": "Working on it...",
            "SPEAKING": "Click the orb or talk over me to stop",
        }.get(self.state, ""))
        self.orb.set_state(self.state)
        self.stop_button.setEnabled(self.state in ("THINKING", "SPEAKING"))
        if hasattr(self, "dots"):
            self.dots.setVisible(self.state == "THINKING")

    def orb_clicked(self):
        if self.state in ("THINKING", "SPEAKING"):
            self.stop_assistant()
        elif self.state == "MIC OFF":
            self.toggle_microphone()
        elif self.state in ("DEAFENED", "LISTENING", "TYPING"):
            self.wake_requested.emit()

    def toggle_microphone(self):
        self.microphone_enabled = not self.microphone_enabled
        self.mic_button.setText(
            "Turn microphone off" if self.microphone_enabled else "Turn microphone on"
        )
        # The voice engine replies with its real state.
        self.microphone_requested.emit(self.microphone_enabled)

    def bring_to_front(self):
        self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        self.show()
        self.raise_()
        self.activateWindow()

    def stop_assistant(self):
        self.stop_requested.emit()

    def open_settings(self):
        dialog = SettingsDialog(control.SETTINGS, self)
        dialog.preview = self.preview_requested.emit
        dialog.learn = self.learn_voice_requested.emit
        dialog.exec()

    # ==================================================
    # CONVERSATION
    # ==================================================

    def _scrolled(self, value):
        self.follow = value >= self.chat_scroll.verticalScrollBar().maximum() - 40

    def add_message(self, speaker, message, is_user=False):
        bubble = ChatBubble(speaker, message, datetime.now().strftime("%H:%M"), is_user)
        # Before the thinking dots and the empty space at the end.
        self.chat_layout.insertWidget(
            self.chat_layout.count() - 2, bubble,
            alignment=Qt.AlignmentFlag.AlignRight if is_user else Qt.AlignmentFlag.AlignLeft
        )
        bubble.fit(250)
        if self.chat_layout.count() - 2 > MAX_BUBBLES:
            self.chat_layout.takeAt(0).widget().deleteLater()
        if not is_user:
            # A reply may have changed a list or saved a screenshot.
            QTimer.singleShot(0, self.refresh_panels)

    def send_text(self, message):
        self.follow = True
        self.add_message("You", message, True)
        self.user_message.emit(message)

    def send_message(self):
        message = self.input.text().strip()
        if not message:
            return
        self.input.clear()
        self.sent = (self.sent + [message])[-50:]
        self.sent_position = len(self.sent)
        self.send_text(message)

    def add_arvis_reply(self, message):
        self.add_message("ARVIS", message, False)

    def clear_chat(self):
        while self.chat_layout.count() > 2:
            self.chat_layout.takeAt(0).widget().deleteLater()


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("ARVIS")
    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
