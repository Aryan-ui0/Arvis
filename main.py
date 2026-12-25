import json
import os
import sys
import threading
import traceback

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QIcon
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox, QSystemTrayIcon

from arvis.voice import arvis_voice
from arvis.control import computer_control
from arvis.control import desktop
from arvis.control import browser
from arvis.paths import ROOT
from arvis.window.arvis_ui import MainWindow
from arvis.vision import hand_control
from arvis.window.ui_widgets import CameraView, HandPreview, NumberLabels, PointerRing, PracticeDialog, TypingLabel


class UIEventBridge(QObject):
    event_received = Signal(str, str)
    engine_failed = Signal(str)
    look_started = Signal(object)
    look_finished = Signal()
    hotkey_pressed = Signal()
    labels_changed = Signal(object)
    hands_changed = Signal(str)


class ARVISWindow(MainWindow):
    def __init__(self, worker_thread, background=False):
        super().__init__()
        self.background = background
        self.quitting = False
        self.stopped = False
        self.told_hidden = False
        self.tray = None
        self.worker_thread = worker_thread
        self.footer_status.setText("ARVIS CORE  /  STARTING VOICE ENGINE")

    def add_tray(self):
        """The icon near the clock."""

        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        menu = QMenu(self)
        for text, action in (
            ("Open ARVIS", self.bring_to_front),
            ("Microphone on or off", self.toggle_microphone),
            ("Quit", self.quit),
        ):
            item = QAction(text, menu)
            item.triggered.connect(action)
            menu.addAction(item)
        self.tray = QSystemTrayIcon(self.windowIcon(), self)
        self.tray.setToolTip("ARVIS")
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(
            lambda reason: reason != QSystemTrayIcon.ActivationReason.Context
            and self.bring_to_front()
        )
        self.tray.messageClicked.connect(self.bring_to_front)
        self.tray.show()

    def tell(self, text):
        if self.tray and not self.isVisible():
            self.tray.showMessage("ARVIS", text, self.windowIcon(), 8000)

    def let_windows_close(self):
        self.quitting = True

    def quit(self):
        self.quitting = True
        if self.stopped:  # quitting also closes the window, which asks again
            return
        self.stopped = True
        self.hide()
        if self.tray:
            self.tray.hide()
        hand_control.turn_off()
        arvis_voice.request_shutdown()
        if self.worker_thread.is_alive():
            self.worker_thread.join(timeout=6)
        QApplication.quit()

    def closeEvent(self, event):
        stay = self.background or computer_control.SETTINGS["stay_in_tray"]
        if self.tray and stay and not self.quitting:
            event.ignore()
            self.hide()
            if not self.told_hidden:
                self.told_hidden = True
                self.tell("I'm still here and listening. Right-click this icon to quit.")
            return
        event.accept()
        self.quit()


def keep_a_log():
    """Without a console, messages go to a file. It starts fresh every time."""

    if sys.stdout is not None:
        for stream in (sys.stdout, sys.stderr):
            # Some terminals can't show every letter, such as Hindi ones.
            if hasattr(stream, "reconfigure"):
                stream.reconfigure(errors="replace")
        return
    folder = os.path.join(ROOT, "arvis_data")
    os.makedirs(folder, exist_ok=True)
    sys.stdout = sys.stderr = open(
        os.path.join(folder, "arvis.log"), "w", encoding="utf-8", buffering=1
    )


def run_voice_engine(bridge, background=False):
    try:
        arvis_voice.set_ui_callback(
            lambda event, value="": bridge.event_received.emit(event, str(value))
        )
        arvis_voice.start_arvis(patient=background)
    except arvis_voice.SetupError as error:
        bridge.engine_failed.emit(str(error))
    except Exception:
        bridge.engine_failed.emit(traceback.format_exc())


def main():
    background = "--background" in sys.argv
    keep_a_log()
    app = QApplication(sys.argv)
    app.setApplicationName("ARVIS")

    instance = desktop.SingleInstance()
    if instance.already_running(show=not background):
        print("ARVIS is already running. I've opened its window.")
        return
    instance.listen()

    app.setWindowIcon(QIcon(os.path.join(ROOT, "assets", "arvis.ico")))
    # The window decides, because it may only be hidden.
    app.setQuitOnLastWindowClosed(False)

    bridge = UIEventBridge()
    worker = threading.Thread(
        target=run_voice_engine,
        args=(bridge, background),
        name="ARVIS-Voice-Engine",
        daemon=True
    )
    window = ARVISWindow(worker, background)
    window.setWindowIcon(app.windowIcon())
    window.add_tray()
    # Never keep the laptop from shutting down.
    app.commitDataRequest.connect(window.let_windows_close)
    instance.show_requested.connect(window.bring_to_front)

    def open_and_wake():
        window.bring_to_front()
        window.input.setFocus()
        arvis_voice.wake()

    bridge.hotkey_pressed.connect(open_and_wake)
    desktop.watch_hotkey(computer_control.SETTINGS["hotkey"], bridge.hotkey_pressed.emit)

    window.user_message.connect(arvis_voice.submit_text)
    window.microphone_requested.connect(arvis_voice.set_microphone_enabled)
    window.stop_requested.connect(arvis_voice.stop_speaking)
    window.wake_requested.connect(arvis_voice.toggle_awake)
    window.preview_requested.connect(arvis_voice.preview_voice)
    window.learn_voice_requested.connect(arvis_voice.ask_for_practice)
    window.orb.level_source = arvis_voice.get_sound_levels

    lessons = PracticeDialog(window)
    lessons.rejected.connect(arvis_voice.cancel_practice)

    typing_label = TypingLabel()

    def show_practice(step):
        if step.get("closed"):
            lessons.hide()  # unlike closing it, this doesn't cancel anything
            return
        lessons.update_step(step)
        if not lessons.isVisible():
            window.bring_to_front()
            lessons.show()

    def handle_engine_event(event, value):
        if event == "state":
            window.set_state(value)
            statuses = {
                "LISTENING": "ARVIS CORE  /  VOICE ENGINE ONLINE",
                "TYPING": "ARVIS CORE  /  TYPING FOR YOU",
                "THINKING": "ARVIS CORE  /  PROCESSING",
                "SPEAKING": "ARVIS CORE  /  SPEAKING",
                "STANDBY": "ARVIS CORE  /  STANDBY",
                "DEAFENED": "ARVIS CORE  /  WAKE WORD ACTIVE",
                "TEXT ONLY": "ARVIS CORE  /  TEXT ONLY",
                "MIC OFF": "ARVIS CORE  /  MICROPHONE OFF",
            }
            window.footer_status.setText(statuses.get(value, "ARVIS CORE"))
        elif event == "user":
            window.add_message("You", value, True)
        elif event in ("assistant", "notice"):
            window.add_arvis_reply(value)
        elif event == "practice":
            show_practice(json.loads(value))
        elif event == "typing":
            status = json.loads(value)
            typing_label.show_status(status["on"], status["problem"])
        elif event == "stranger":
            window.footer_status.setText("ARVIS CORE  /  HEARD ANOTHER VOICE")
        elif event == "attention":
            # Flashes the taskbar button if the window is in the background.
            QApplication.alert(window)
            window.tell("You have a reminder.")

    bridge.event_received.connect(handle_engine_event)

    # When ARVIS looks at the screen, its own window should not be in the way.
    saved_state = []

    def make_way(ready):
        CameraView.covered = True  # pictures of you stay out of screenshots
        if window.isActiveWindow():
            saved_state.append(window.windowState())
            window.showMinimized()
            QTimer.singleShot(500, ready.set)  # let the animation finish
        elif hand_control.is_on():
            QTimer.singleShot(200, ready.set)
        else:
            ready.set()

    def come_back():
        CameraView.covered = False
        if saved_state:
            state = saved_state.pop()
            window.setWindowState(state & ~Qt.WindowState.WindowMinimized)
            window.activateWindow()

    def before_look():
        ready = threading.Event()
        bridge.look_started.emit(ready)
        ready.wait(2)

    # Numbers over the browser, for "show numbers".
    labels = NumberLabels()
    bridge.labels_changed.connect(
        lambda areas: labels.show_areas(areas, browser.NUMBERS_SECONDS)
    )
    browser.show_labels = bridge.labels_changed.emit

    # Shows that the camera is on, and what it understood.
    preview = HandPreview()
    ring = PointerRing()
    CameraView.source = lambda: hand_control.picture

    def show_hands(text=None):
        text = window.camera_text.text() if text is None else text
        window.show_camera(text, hand_control.mouse)
        ring.show_status(text, hand_control.is_pointing())
        # In ARVIS's own window the camera is already in view.
        preview.show_status("" if window.isActiveWindow() else text)

    bridge.hands_changed.connect(show_hands)
    app.focusWindowChanged.connect(lambda _: show_hands())
    window.camera_off_requested.connect(hand_control.ask_to_stop)
    hand_control.show_status = bridge.hands_changed.emit

    def stop_talking():
        talking = arvis_voice.speaking_event.is_set()
        if talking:
            arvis_voice.stop_speaking()
        return talking

    computer_control.stop_talking = stop_talking

    bridge.look_started.connect(make_way)
    bridge.look_finished.connect(come_back)
    computer_control.before_look = before_look
    computer_control.after_look = bridge.look_finished.emit

    def handle_engine_error(details):
        window.footer_status.setText("ARVIS CORE  /  ENGINE ERROR")
        window.set_state("STANDBY", "The voice engine encountered an error.")
        window.bring_to_front()
        QMessageBox.critical(window, "ARVIS voice engine error", details)

    bridge.engine_failed.connect(handle_engine_error)

    if not background or window.tray is None:
        window.show()
    worker.start()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
