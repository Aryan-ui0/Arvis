"""The settings window. Changes apply straight away and are saved."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QSlider, QSpinBox, QVBoxLayout
)

from arvis.control import desktop
from arvis.storage.arvis_settings import save_settings
from arvis.voice.voiceprint import exists as voiceprint_exists

VOICES = (
    ("Jenny - American, female", "en-US-JennyNeural"),
    ("Aria - American, female", "en-US-AriaNeural"),
    ("Neerja - Indian, female", "en-IN-NeerjaNeural"),
    ("Sonia - British, female", "en-GB-SoniaNeural"),
    ("Guy - American, male", "en-US-GuyNeural"),
    ("Prabhat - Indian, male", "en-IN-PrabhatNeural"),
    ("Ryan - British, male", "en-GB-RyanNeural"),
)


class SettingsDialog(QDialog):

    def __init__(self, settings, parent=None, path=None):
        super().__init__(parent)
        self.settings = settings
        self.path = path
        self.preview = None  # called to hear the chosen voice
        self.learn = None    # called to start practising
        self.setWindowTitle("ARVIS settings")
        self.setObjectName("settings")
        self.setMinimumWidth(430)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(16)
        form = QFormLayout()
        form.setVerticalSpacing(16)
        form.setHorizontalSpacing(18)
        layout.addLayout(form)

        self.voice = QComboBox()
        for name, value in VOICES:
            self.voice.addItem(name, value)
        if self.voice.findData(settings["voice"]) < 0:
            self.voice.addItem(settings["voice"], settings["voice"])
        self.voice.setCurrentIndex(self.voice.findData(settings["voice"]))
        form.addRow("Voice", self.voice)

        self.speed = self._slider(form, "Talking speed", -30, 30, int(settings["voice_speed"]),
                                  lambda v: "Normal" if v == 0 else f"{abs(v)}% {'faster' if v > 0 else 'slower'}")
        # Shown the other way round: a low threshold means it wakes easily.
        self.ease = self._slider(form, "Wakes up", 0, 50, round(60 - settings["wake_threshold"] * 100),
                                 lambda v: "Only when sure" if v < 20 else "Normally" if v < 45 else "Very easily")

        self.strict = self._slider(form, "Voice check", -10, 10, int(settings["voice_strictness"]),
                                   lambda v: "Relaxed" if v < -3 else "Normal" if v < 4 else "Strict")

        self.sleep = QSpinBox()
        self.sleep.setRange(0, 120)
        self.sleep.setSuffix(" quiet minutes")
        self.sleep.setSpecialValueText("Never")
        self.sleep.setValue(int(settings["auto_sleep_minutes"]))
        form.addRow("Go to sleep after", self.sleep)

        self.city = QLineEdit(settings["city"])
        self.city.setPlaceholderText("For the weather, e.g. Delhi")
        form.addRow("Your city", self.city)

        self.tray = QCheckBox("Keep listening when I close the window")
        self.tray.setChecked(settings["stay_in_tray"])
        self.startup = QCheckBox("Start with Windows, hidden near the clock")
        self.startup.setChecked(desktop.starts_with_windows())
        self.startup.setEnabled(desktop.on_windows)
        self.browser = QCheckBox("Click, type and scroll in my browser when I ask")
        self.browser.setChecked(settings["browser_control"])
        layout.addWidget(self.browser)
        self.whispers = QCheckBox("Hear me when I whisper or talk quietly")
        self.whispers.setChecked(settings["hear_whispers"])
        layout.addWidget(self.whispers)
        self.only_me = QCheckBox("Only reply to my voice")
        self.only_me.setChecked(settings["voice_lock"] and voiceprint_exists())
        self.only_me.setEnabled(voiceprint_exists())
        learn = QPushButton("Learn my voice again" if voiceprint_exists() else "Learn my voice")
        learn.setObjectName("secondaryButton")
        learn.clicked.connect(self._learn)
        row = QHBoxLayout()
        row.addWidget(self.only_me, 1)
        row.addWidget(learn)
        layout.addLayout(row)
        layout.addWidget(self.tray)
        layout.addWidget(self.startup)

        self.message = QLabel("Other settings are in arvis_settings.json.")
        self.message.setObjectName("rowDetail")
        self.message.setWordWrap(True)
        layout.addWidget(self.message)

        buttons = QHBoxLayout()
        self.hear = QPushButton("Hear this voice")
        self.hear.setObjectName("secondaryButton")
        self.hear.clicked.connect(self._hear)
        cancel = QPushButton("Cancel")
        cancel.setObjectName("secondaryButton")
        cancel.clicked.connect(self.reject)
        save = QPushButton("Save")
        save.setObjectName("primaryButton")
        save.setDefault(True)
        save.clicked.connect(self._save)
        buttons.addWidget(self.hear)
        buttons.addStretch()
        buttons.addWidget(cancel)
        buttons.addWidget(save)
        layout.addLayout(buttons)

        self.start = self.values()
        self.before = {name: settings[name] for name in self.values()}

    def _slider(self, form, name, low, high, value, describe):
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setRange(low, high)
        slider.setValue(value)
        slider.setAccessibleName(name)
        label = QLabel(describe(slider.value()))
        label.setFixedWidth(104)
        slider.valueChanged.connect(lambda v: label.setText(describe(v)))
        row = QHBoxLayout()
        row.setSpacing(12)
        row.addWidget(slider, 1)
        row.addWidget(label)
        form.addRow(name, row)
        return slider

    def values(self):
        return {
            "voice": self.voice.currentData(),
            "voice_speed": self.speed.value(),
            "wake_threshold": round(0.6 - self.ease.value() / 100, 2),
            "auto_sleep_minutes": self.sleep.value(),
            "city": self.city.text().strip(),
            "stay_in_tray": self.tray.isChecked(),
            "browser_control": self.browser.isChecked(),
            "voice_strictness": self.strict.value(),
            "hear_whispers": self.whispers.isChecked(),
            **({"voice_lock": self.only_me.isChecked()} if self.only_me.isEnabled() else {}),
        }

    def _hear(self):
        # Used for the test only. Cancel puts the old voice back.
        self.settings.update({
            k: v for k, v in self.values().items()
            if k in ("voice", "voice_speed")
        })
        if self.preview:
            self.preview()

    def _learn(self):
        self.reject()
        if self.learn:
            self.learn()

    def _save(self):
        # Only what was changed here, so values typed into the file stay exact.
        values = {k: v for k, v in self.values().items() if v != self.start[k]}
        try:
            if self.startup.isChecked() != desktop.starts_with_windows():
                desktop.set_start_with_windows(self.startup.isChecked())
            save_settings(values, **({"path": self.path} if self.path else {}))
        except (OSError, ValueError) as error:
            self.message.setText(f"Couldn't save: {error}")
            return
        self.settings.update({**self.before, **values})
        self.accept()

    def reject(self):
        self.settings.update(self.before)
        super().reject()
