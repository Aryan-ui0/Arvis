import sys
import threading
import traceback

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import QApplication, QMessageBox

import arvis_voice
import computer_control
from arvis_ui import MainWindow


class UIEventBridge(QObject):
    event_received = Signal(str, str)
    engine_failed = Signal(str)
    look_started = Signal(object)
    look_finished = Signal()


class ARVISWindow(MainWindow):
    def __init__(self, worker_thread):
        super().__init__()
        self.worker_thread = worker_thread
        self.footer_status.setText("ARVIS CORE  /  STARTING VOICE ENGINE")

    def closeEvent(self, event):
        arvis_voice.request_shutdown()
        if self.worker_thread.is_alive():
            self.worker_thread.join(timeout=6)
        event.accept()


def run_voice_engine(bridge):
    try:
        arvis_voice.set_ui_callback(
            lambda event, value="": bridge.event_received.emit(event, str(value))
        )
        arvis_voice.start_arvis()
    except arvis_voice.SetupError as error:
        bridge.engine_failed.emit(str(error))
    except Exception:
        bridge.engine_failed.emit(traceback.format_exc())


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("ARVIS")

    bridge = UIEventBridge()
    worker = threading.Thread(
        target=run_voice_engine,
        args=(bridge,),
        name="ARVIS-Voice-Engine",
        daemon=True
    )
    window = ARVISWindow(worker)

    window.user_message.connect(arvis_voice.submit_text)
    window.microphone_requested.connect(arvis_voice.set_microphone_enabled)
    window.stop_requested.connect(arvis_voice.stop_speaking)
    window.wake_requested.connect(arvis_voice.toggle_awake)
    window.preview_requested.connect(arvis_voice.preview_voice)
    window.orb.level_source = arvis_voice.get_sound_levels

    def handle_engine_event(event, value):
        if event == "state":
            window.set_state(value)
            statuses = {
                "LISTENING": "ARVIS CORE  /  VOICE ENGINE ONLINE",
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
        elif event == "attention":
            # Flashes the taskbar button if the window is in the background.
            QApplication.alert(window)

    bridge.event_received.connect(handle_engine_event)

    # When ARVIS looks at the screen, its own window should not be in the way.
    saved_state = []

    def make_way(ready):
        if window.isActiveWindow():
            saved_state.append(window.windowState())
            window.showMinimized()
            QTimer.singleShot(500, ready.set)  # let the animation finish
        else:
            ready.set()

    def come_back():
        if saved_state:
            state = saved_state.pop()
            window.setWindowState(state & ~Qt.WindowState.WindowMinimized)
            window.activateWindow()

    def before_look():
        ready = threading.Event()
        bridge.look_started.emit(ready)
        ready.wait(2)

    bridge.look_started.connect(make_way)
    bridge.look_finished.connect(come_back)
    computer_control.before_look = before_look
    computer_control.after_look = bridge.look_finished.emit

    def handle_engine_error(details):
        window.footer_status.setText("ARVIS CORE  /  ENGINE ERROR")
        window.set_state("STANDBY", "The voice engine encountered an error.")
        QMessageBox.critical(window, "ARVIS voice engine error", details)

    bridge.engine_failed.connect(handle_engine_error)

    window.show()
    worker.start()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
