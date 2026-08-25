import sys
import os
import re
import time
import threading
from PyQt6.QtCore import Qt, QTimer, pyqtSignal, QObject, QThread
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QPushButton, QTextEdit, QFileDialog, QTabWidget,
    QCheckBox, QSlider, QComboBox, QGroupBox, QSplitter, QFrame
)
from PyQt6.QtGui import QFont, QTextCursor

from cv_parser import CVParser
from audio_transcriber import AudioTranscriber, looks_like_interview_question
from llm_assistant import LLMAssistant
from bridge_line import spoken_bridge
import screen_capture
import config
import subscription_auth
import screen_stealth

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except AttributeError:
        pass


class WorkerSignals(QObject):
    transcription_received = pyqtSignal(str)
    transcription_partial = pyqtSignal(str)
    answer_prefetch = pyqtSignal(str)
    audio_status_changed = pyqtSignal(str)
    answer_chunk_received = pyqtSignal(str)
    answer_completed = pyqtSignal(str)
    answer_error = pyqtSignal(str)


class LinkWorker(QThread):
    """Opens official subscription login; polls until credentials appear."""
    status = pyqtSignal(str)
    finished_ok = pyqtSignal(str)
    finished_fail = pyqtSignal(str)

    def __init__(self, provider: str):
        super().__init__()
        self.provider = provider

    def run(self):
        already = subscription_auth.get_provider_status(self.provider)
        msg = subscription_auth.start_link_flow(self.provider, on_status=self.status.emit)
        self.status.emit(msg)
        if subscription_auth.get_provider_status(self.provider).linked:
            st = subscription_auth.get_provider_status(self.provider)
            self.finished_ok.emit(st.detail or "Linked")
            return
        if not already.cli_found:
            self.finished_fail.emit(msg)
            return
        if subscription_auth.wait_until_linked(self.provider, timeout_sec=90):
            st = subscription_auth.get_provider_status(self.provider)
            self.finished_ok.emit(st.detail or "Linked")
        else:
            self.finished_fail.emit(
                "Still waiting. Finish signing in with your subscription, then click Refresh."
            )


class InterviewAssistantGUI(QMainWindow):
    def __init__(self):
        super().__init__()
        self.config_data = config.load_config()
        self.cv_parser = CVParser()
        self.transcriber = AudioTranscriber(self.config_data)
        self.llm_assistant = LLMAssistant(self.config_data)
        self.signals = WorkerSignals()
        self._link_worker = None
        self._toast_timer = QTimer(self)
        self._toast_timer.setSingleShot(True)
        self._toast_timer.timeout.connect(self._restore_status)

        self.cv_text = ""
        self.is_compact = False
        self._provider_cards = {}
        self._answering = False
        self._last_auto_answer_at = 0.0
        self._current_q = ""
        self._pending_partial = ""
        self._type_queue = []
        self._typing_started = False
        self._partial_timer = QTimer(self)
        self._partial_timer.setSingleShot(True)
        self._partial_timer.timeout.connect(self._fire_pending_partial)
        self._type_timer = QTimer(self)
        self._type_timer.setInterval(22)
        self._type_timer.timeout.connect(self._type_next_word)
        self._pending_space = False
        self._bridge_open = False

        self.signals.transcription_received.connect(self._on_transcription_received)
        self.signals.transcription_partial.connect(self._on_transcription_partial)
        self.signals.answer_prefetch.connect(self._on_answer_prefetch)
        self.signals.audio_status_changed.connect(self._on_audio_status_changed)
        self.signals.answer_chunk_received.connect(self._on_answer_chunk_received)
        self.signals.answer_completed.connect(self._on_answer_completed)
        self.signals.answer_error.connect(self._on_answer_error)

        self._init_ui()
        self._apply_theme()

    def _stealth_on(self) -> bool:
        return bool(self.config_data.get("hide_from_screen_share", True))

    def _apply_stealth(self):
        screen_stealth.apply_stealth(self, enabled=self._stealth_on())
        screen_stealth.apply_stealth_to_all_windows(enabled=self._stealth_on())

    def showEvent(self, event):
        super().showEvent(event)
        # HWND exists only after show — apply capture exclusion now
        QTimer.singleShot(0, self._apply_stealth)
        QTimer.singleShot(200, self._apply_stealth)

    def _init_ui(self):
        self.setWindowTitle("Live Notes")
        self.resize(600, 740)

        flags = Qt.WindowType.Window | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool
        self.setWindowFlags(flags)
        self.setWindowOpacity(self.config_data.get("opacity", 0.92))

        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        main_layout = QVBoxLayout(central_widget)
        main_layout.setContentsMargins(12, 12, 12, 12)
        main_layout.setSpacing(10)

        header_layout = QHBoxLayout()

        app_title = QLabel("⚡ Interview Assistant")
        app_title.setFont(QFont("Segoe UI", 11, QFont.Weight.Bold))
        app_title.setStyleSheet("color: #6366F1;")
        header_layout.addWidget(app_title)
        header_layout.addStretch()

        header_layout.addWidget(QLabel("Opacity:"))
        self.opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self.opacity_slider.setRange(35, 100)
        self.opacity_slider.setValue(int(self.config_data.get("opacity", 0.92) * 100))
        self.opacity_slider.setFixedWidth(80)
        self.opacity_slider.valueChanged.connect(self._change_opacity)
        header_layout.addWidget(self.opacity_slider)

        self.always_top_cb = QCheckBox("Top Most")
        self.always_top_cb.setChecked(self.config_data.get("always_on_top", True))
        self.always_top_cb.toggled.connect(self._toggle_always_on_top)
        header_layout.addWidget(self.always_top_cb)

        self.stealth_cb = QCheckBox("Hide from share")
        self.stealth_cb.setChecked(self.config_data.get("hide_from_screen_share", True))
        self.stealth_cb.setToolTip(
            "Keeps this overlay (and any extra windows) out of Zoom / Meet / Teams screen share."
        )
        self.stealth_cb.toggled.connect(self._toggle_stealth)
        header_layout.addWidget(self.stealth_cb)

        self.compact_btn = QPushButton("🗗 Compact")
        self.compact_btn.setFixedWidth(85)
        self.compact_btn.clicked.connect(self._toggle_compact)
        header_layout.addWidget(self.compact_btn)

        close_btn = QPushButton("✕")
        close_btn.setFixedWidth(32)
        close_btn.setToolTip("Close overlay")
        close_btn.clicked.connect(self.close)
        header_layout.addWidget(close_btn)

        main_layout.addLayout(header_layout)

        self.tabs = QTabWidget()
        main_layout.addWidget(self.tabs, stretch=1)

        self.tab_assistant = QWidget()
        self._setup_assistant_tab()
        self.tabs.addTab(self.tab_assistant, "🎙 Live Assistant")

        self.tab_cv = QWidget()
        self._setup_cv_tab()
        self.tabs.addTab(self.tab_cv, "📄 CV & Profile")

        self.tab_settings = QWidget()
        self._setup_settings_tab()
        self.tabs.addTab(self.tab_settings, "🔗 Link Subscriptions")

        self.status_label = QLabel(self._default_status())
        self.status_label.setStyleSheet("color: #9CA3AF; font-size: 11px;")
        main_layout.addWidget(self.status_label)

    def _default_status(self) -> str:
        provider_name = self.config_data.get("llm_provider", "claude").upper()
        linked = subscription_auth.get_provider_status(self.config_data.get("llm_provider", "claude")).linked
        link_str = "subscription linked" if linked else "not linked — open Settings"
        stealth = "hidden from screen share" if self._stealth_on() else "visible in screen share"
        return f"Ready | {provider_name} ({link_str}) | {stealth}"

    def _setup_assistant_tab(self):
        layout = QVBoxLayout(self.tab_assistant)
        layout.setSpacing(8)

        mode_bar = QHBoxLayout()
        self.coding_mode_cb = QCheckBox("💻 Coding Mode")
        self.coding_mode_cb.setChecked(self.config_data.get("coding_mode", True))
        self.coding_mode_cb.toggled.connect(self._toggle_coding_mode)
        mode_bar.addWidget(self.coding_mode_cb)
        mode_bar.addStretch()
        mode_bar.addWidget(QLabel("Language:"))
        self.lang_combo = QComboBox()
        self.lang_combo.addItems(["Python", "JavaScript", "TypeScript", "C++", "Java", "Go", "SQL"])
        self.lang_combo.setCurrentText(self.config_data.get("preferred_language", "Python"))
        self.lang_combo.currentTextChanged.connect(self._change_language)
        mode_bar.addWidget(self.lang_combo)
        layout.addLayout(mode_bar)

        ctrl_layout = QHBoxLayout()
        self.listen_btn = QPushButton("▶ Start Listening")
        self.listen_btn.setStyleSheet(
            "QPushButton { background-color: #10B981; color: white; font-weight: bold; "
            "padding: 8px 14px; border-radius: 6px; }"
            "QPushButton:hover { background-color: #059669; }"
        )
        self.listen_btn.clicked.connect(self._toggle_listening)
        ctrl_layout.addWidget(self.listen_btn)

        self.generate_btn = QPushButton("💡 Generate Answer / Code")
        self.generate_btn.setStyleSheet(
            "QPushButton { background-color: #6366F1; color: white; font-weight: bold; "
            "padding: 8px 14px; border-radius: 6px; }"
            "QPushButton:hover { background-color: #4F46E5; }"
        )
        self.generate_btn.clicked.connect(self._trigger_manual_answer)
        ctrl_layout.addWidget(self.generate_btn)

        self.capture_btn = QPushButton("📷 Capture screen")
        self.capture_btn.setToolTip("Takes one screenshot of the interview screen and answers only that. Not live.")
        self.capture_btn.setStyleSheet(
            "QPushButton { background-color: #F59E0B; color: #111827; font-weight: bold; "
            "padding: 8px 14px; border-radius: 6px; }"
            "QPushButton:hover { background-color: #D97706; color: white; }"
        )
        self.capture_btn.clicked.connect(self._capture_screen_and_answer)
        ctrl_layout.addWidget(self.capture_btn)

        self.clear_btn = QPushButton("🗑 Clear")
        self.clear_btn.setFixedWidth(60)
        self.clear_btn.clicked.connect(self._clear_transcript)
        ctrl_layout.addWidget(self.clear_btn)
        layout.addLayout(ctrl_layout)

        splitter = QSplitter(Qt.Orientation.Vertical)
        layout.addWidget(splitter, stretch=1)

        transcript_container = QWidget()
        t_layout = QVBoxLayout(transcript_container)
        t_layout.setContentsMargins(0, 0, 0, 0)
        t_layout.addWidget(QLabel("Live Interviewer Question / Transcript:"))
        self.live_line = QLabel("Live: waiting for interviewer…")
        self.live_line.setStyleSheet("color: #A5B4FC; font-size: 12px;")
        self.live_line.setWordWrap(True)
        t_layout.addWidget(self.live_line)
        self.transcript_box = QTextEdit()
        self.transcript_box.setPlaceholderText(
            "Transcribed spoken questions or coding prompts will appear here live..."
        )
        self.transcript_box.setAcceptRichText(True)
        t_layout.addWidget(self.transcript_box)
        splitter.addWidget(transcript_container)

        answer_container = QWidget()
        a_layout = QVBoxLayout(answer_container)
        a_layout.setContentsMargins(0, 0, 0, 0)

        a_header = QHBoxLayout()
        self.answer_lbl = QLabel("Suggested answer:")
        a_header.addWidget(self.answer_lbl)
        a_header.addStretch()
        self.auto_ans_cb = QCheckBox("Auto-answer (1s after they stop)")
        self.auto_ans_cb.setChecked(self.config_data.get("auto_generate_answer", True))
        a_header.addWidget(self.auto_ans_cb)
        self.copy_btn = QPushButton("📋 Copy Code")
        self.copy_btn.setFixedWidth(85)
        self.copy_btn.clicked.connect(self._copy_answer)
        a_header.addWidget(self.copy_btn)
        a_layout.addLayout(a_header)

        self.answer_box = QTextEdit()
        self.answer_box.setPlaceholderText("Live solutions stream here. Link a subscription in Settings first.")
        self.answer_box.setAcceptRichText(False)
        self.answer_box.setStyleSheet(
            "background-color: #1E1E2E; color: #A6E3A1; font-family: 'Consolas', monospace; font-size: 13px;"
        )
        a_layout.addWidget(self.answer_box)
        splitter.addWidget(answer_container)
        splitter.setSizes([200, 340])

    def _setup_cv_tab(self):
        layout = QVBoxLayout(self.tab_cv)
        lbl = QLabel("Upload Candidate Resume / CV (PDF, DOCX, TXT)")
        lbl.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        layout.addWidget(lbl)

        btn_layout = QHBoxLayout()
        self.upload_btn = QPushButton("📁 Browse & Upload CV")
        self.upload_btn.setStyleSheet("padding: 8px 16px; background-color: #3B82F6; color: white; border-radius: 6px;")
        self.upload_btn.clicked.connect(self._browse_cv)
        btn_layout.addWidget(self.upload_btn)
        self.cv_status = QLabel("No CV loaded.")
        self.cv_status.setStyleSheet("color: #F59E0B;")
        btn_layout.addWidget(self.cv_status)
        btn_layout.addStretch()
        layout.addLayout(btn_layout)

        layout.addWidget(QLabel("Extracted CV Text Context:"))
        self.cv_preview_box = QTextEdit()
        self.cv_preview_box.setPlaceholderText("Parsed CV content will appear here...")
        layout.addWidget(self.cv_preview_box, stretch=1)

    def _setup_settings_tab(self):
        layout = QVBoxLayout(self.tab_settings)

        intro = QLabel(
            "Link the ChatGPT, Claude, Gemini, or Grok subscription you already pay for. "
            "This app never asks for API keys."
        )
        intro.setWordWrap(True)
        intro.setStyleSheet("color: #D1D5DB; padding-bottom: 4px;")
        layout.addWidget(intro)

        engine = QGroupBox("Active subscription for answers")
        e_layout = QHBoxLayout(engine)
        e_layout.addWidget(QLabel("Use:"))
        self.llm_provider_combo = QComboBox()
        self.llm_provider_combo.addItems(["claude", "chatgpt", "gemini", "grok"])
        self.llm_provider_combo.setCurrentText(self.config_data.get("llm_provider", "claude"))
        self.llm_provider_combo.currentTextChanged.connect(self._on_provider_changed)
        e_layout.addWidget(self.llm_provider_combo)
        e_layout.addWidget(QLabel("Transcription:"))
        self.stt_combo = QComboBox()
        self.stt_combo.addItems(["auto", "gemini", "local"])
        self.stt_combo.setCurrentText(self.config_data.get("stt_provider", "auto"))
        e_layout.addWidget(self.stt_combo)
        e_layout.addStretch()
        self.refresh_links_btn = QPushButton("↻ Refresh")
        self.refresh_links_btn.clicked.connect(self._refresh_subscription_cards)
        e_layout.addWidget(self.refresh_links_btn)
        layout.addWidget(engine)

        self.cards_host = QWidget()
        self.cards_layout = QVBoxLayout(self.cards_host)
        self.cards_layout.setContentsMargins(0, 0, 0, 0)
        self.cards_layout.setSpacing(8)
        layout.addWidget(self.cards_host)

        stealth_note = QLabel(
            "Meeting stealth: with “Hide from share” on, this overlay is excluded from "
            "Zoom / Google Meet / Teams screen capture. No extra popup windows are shown."
        )
        stealth_note.setWordWrap(True)
        stealth_note.setStyleSheet("color: #9CA3AF; font-size: 11px;")
        layout.addWidget(stealth_note)
        layout.addStretch()
        self._rebuild_subscription_cards()

    def _rebuild_subscription_cards(self):
        while self.cards_layout.count():
            item = self.cards_layout.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()
        self._provider_cards = {}
        for st in subscription_auth.list_provider_statuses():
            self.cards_layout.addWidget(self._make_provider_card(st))

    def _make_provider_card(self, st: subscription_auth.ProviderStatus) -> QFrame:
        card = QFrame()
        card.setObjectName("subCard")
        card.setStyleSheet(
            "#subCard { background-color: #111827; border: 1px solid #374151; border-radius: 8px; }"
        )
        v = QVBoxLayout(card)
        v.setContentsMargins(12, 10, 12, 10)

        row = QHBoxLayout()
        title = QLabel(st.name)
        title.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        row.addWidget(title)
        row.addStretch()
        badge = QLabel("Connected" if st.linked else "Not linked")
        badge.setStyleSheet(
            "color: #10B981; font-weight: bold;" if st.linked else "color: #F59E0B; font-weight: bold;"
        )
        row.addWidget(badge)
        v.addLayout(row)

        detail = QLabel(st.detail)
        detail.setWordWrap(True)
        detail.setStyleSheet("color: #9CA3AF; font-size: 12px;")
        v.addWidget(detail)

        btns = QHBoxLayout()
        connect_btn = QPushButton("Connect" if not st.linked else "Reconnect")
        connect_btn.setStyleSheet(
            "padding: 6px 14px; background-color: #4F46E5; color: white; border-radius: 6px; font-weight: bold;"
        )
        connect_btn.clicked.connect(lambda _=False, p=st.id: self._connect_subscription(p))
        btns.addWidget(connect_btn)
        if st.linked:
            unlink_btn = QPushButton("Unlink")
            unlink_btn.clicked.connect(lambda _=False, p=st.id: self._unlink_subscription(p))
            btns.addWidget(unlink_btn)
        btns.addStretch()
        v.addLayout(btns)

        self._provider_cards[st.id] = {"badge": badge, "detail": detail, "card": card}
        return card

    def _refresh_subscription_cards(self):
        if subscription_auth.get_provider_status("grok").cli_found or subscription_auth.read_grok_auth():
            subscription_auth.sync_grok_link_to_app()
        self._rebuild_subscription_cards()
        self._toast("Checked linked subscriptions.")
        self.status_label.setText(self._default_status())

    def _connect_subscription(self, provider: str):
        if self._link_worker and self._link_worker.isRunning():
            self._toast("A sign-in is already in progress.")
            return
        self._toast(f"Opening {provider} subscription login…")
        self._link_worker = LinkWorker(provider)
        self._link_worker.status.connect(self._toast)
        self._link_worker.finished_ok.connect(lambda msg: self._on_link_done(provider, True, msg))
        self._link_worker.finished_fail.connect(lambda msg: self._on_link_done(provider, False, msg))
        self._link_worker.start()

    def _on_link_done(self, provider: str, ok: bool, msg: str):
        self._rebuild_subscription_cards()
        self._toast(msg)
        if ok:
            self.config_data["llm_provider"] = provider
            self.llm_provider_combo.setCurrentText(provider)
            config.save_config(self.config_data)
            self.status_label.setText(self._default_status())

    def _unlink_subscription(self, provider: str):
        subscription_auth.unlink_provider(provider)
        self._rebuild_subscription_cards()
        self._toast(f"Unlinked {provider} from this app. Your official CLI login is unchanged.")

    def _on_provider_changed(self, provider: str):
        self.config_data["llm_provider"] = provider
        config.save_config(self.config_data)
        self.status_label.setText(self._default_status())

    def _apply_theme(self):
        qss = """
            QMainWindow { background-color: #111827; }
            QWidget { color: #E5E7EB; font-family: 'Segoe UI', sans-serif; }
            QTabWidget::pane { border: 1px solid #374151; background-color: #1F2937; border-radius: 6px; }
            QTabBar::tab { background: #374151; color: #9CA3AF; padding: 8px 14px; border-top-left-radius: 6px; border-top-right-radius: 6px; }
            QTabBar::tab:selected { background: #4F46E5; color: white; font-weight: bold; }
            QTextEdit { background-color: #111827; color: #F3F4F6; border: 1px solid #374151; border-radius: 6px; font-size: 13px; }
            QLineEdit { background-color: #1F2937; color: white; border: 1px solid #374151; padding: 6px; border-radius: 4px; }
            QGroupBox { border: 1px solid #374151; font-weight: bold; margin-top: 8px; border-radius: 6px; padding: 8px; }
            QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 5px; color: #818CF8; }
            QComboBox { background-color: #1F2937; color: white; border: 1px solid #374151; padding: 4px; border-radius: 4px; }
            QPushButton { padding: 4px 10px; }
        """
        self.setStyleSheet(qss)

    def _toast(self, message: str):
        """In-window status only — never a floating OS popup."""
        self.status_label.setText(message)
        self._toast_timer.start(6000)

    def _restore_status(self):
        self.status_label.setText(self._default_status())

    def _change_opacity(self, val: int):
        op = val / 100.0
        self.setWindowOpacity(op)
        self.config_data["opacity"] = op
        QTimer.singleShot(0, self._apply_stealth)

    def _toggle_always_on_top(self, checked: bool):
        self.config_data["always_on_top"] = checked
        flags = Qt.WindowType.Window | Qt.WindowType.Tool
        if checked:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        self.setWindowFlags(flags)
        self.show()
        QTimer.singleShot(0, self._apply_stealth)

    def _toggle_stealth(self, checked: bool):
        self.config_data["hide_from_screen_share"] = checked
        config.save_config(self.config_data)
        self._apply_stealth()
        self.status_label.setText(self._default_status())

    def _toggle_compact(self):
        self.is_compact = not self.is_compact
        if self.is_compact:
            self.tabs.setCurrentIndex(0)
            self.resize(460, 360)
            self.compact_btn.setText("🗖 Expand")
        else:
            self.resize(600, 740)
            self.compact_btn.setText("🗗 Compact")

    def _toggle_coding_mode(self, checked: bool):
        self.config_data["coding_mode"] = checked
        config.save_config(self.config_data)
        self._toast("Coding Mode" if checked else "General Mode")

    def _change_language(self, lang: str):
        self.config_data["preferred_language"] = lang
        config.save_config(self.config_data)

    def _browse_cv(self):
        dialog = QFileDialog(self, "Select Resume / CV File", "", "CV Files (*.pdf *.docx *.txt)")
        dialog.setFileMode(QFileDialog.FileMode.ExistingFile)
        dialog.setOption(QFileDialog.Option.DontUseNativeDialog, True)
        dialog.setWindowFlag(Qt.WindowType.Tool, True)
        screen_stealth.apply_stealth(dialog, enabled=self._stealth_on())
        file_path = dialog.selectedFiles()[0] if dialog.exec() and dialog.selectedFiles() else ""
        if not file_path:
            return
        try:
            text = self.cv_parser.parse_file(file_path)
            self.cv_text = self.cv_parser.get_formatted_context()
            self.cv_preview_box.setText(text)
            self.cv_status.setText(f"[OK] Loaded ({len(text)} chars)")
            self.cv_status.setStyleSheet("color: #10B981;")
            self._toast(f"CV loaded: {os.path.basename(file_path)}")
        except Exception as e:
            self.cv_status.setText(f"Error: {e}")
            self.cv_status.setStyleSheet("color: #F87171;")
            self._toast(f"Could not read CV: {e}")

    def _toggle_listening(self):
        if not self.transcriber.is_recording:
            self.transcriber.config = self.config_data
            threading.Thread(target=self.llm_assistant.warm, daemon=True).start()
            self.transcriber.start(
                on_transcription=lambda txt: self.signals.transcription_received.emit(txt),
                on_status=lambda st: self.signals.audio_status_changed.emit(st),
                on_partial=lambda txt: self.signals.transcription_partial.emit(txt),
                on_prefetch=lambda txt: self.signals.answer_prefetch.emit(txt),
            )
            self.listen_btn.setText("⏸ Pause Listening")
            self.listen_btn.setStyleSheet(
                "background-color: #EF4444; color: white; font-weight: bold; padding: 8px 14px; border-radius: 6px;"
            )
        else:
            self.transcriber.stop()
            self.listen_btn.setText("▶ Start Listening")
            self.listen_btn.setStyleSheet(
                "background-color: #10B981; color: white; font-weight: bold; padding: 8px 14px; border-radius: 6px;"
            )

    def _strip_lang_tag(self, text: str) -> str:
        return re.sub(r"^\[[a-zA-Z-]{2,8}\]\s*", "", (text or "")).strip()

    def _maybe_instant_answer(self, question: str):
        q = self._strip_lang_tag(question)
        if not self.auto_ans_cb.isChecked() or not looks_like_interview_question(q):
            return
        if self._answering and self._current_q and (
            q.startswith(self._current_q[:32]) or self._current_q.startswith(q[:32])
        ):
            return
        self._current_q = q
        self._trigger_from_text(q)

    def _fire_pending_partial(self):
        # Live captions only while they speak. Answers start 1s after silence.
        return

    def _on_transcription_partial(self, text: str):
        shown = text if text else "listening…"
        self.live_line.setText("Live: " + shown)

    def _on_transcription_received(self, text: str):
        self.live_line.setText("Live: listening…")
        self.transcript_box.append(f"💬 {text}")
        self.status_label.setText("Answering…")
        self._maybe_instant_answer(text)

    def _on_audio_status_changed(self, status: str):
        self.status_label.setText(f"Audio Status: {status}")

    def _clear_transcript(self):
        self.transcript_box.clear()
        self.answer_box.clear()
        self._type_queue.clear()
        self._type_timer.stop()
        self._typing_started = False
        self._pending_space = False
        self._bridge_open = False
        self._current_q = ""
        self._pending_partial = ""

    def _trigger_manual_answer(self):
        question = self.transcript_box.toPlainText().strip()
        if not question:
            self._toast("Transcript is empty. Speak or type a question.")
            return
        lines = [l for l in question.split("\n") if l.strip()]
        self._trigger_from_text("\n".join(lines[-4:]))

    def _capture_screen_and_answer(self):
        provider = (self.config_data.get("llm_provider") or "claude").lower()
        if not subscription_auth.get_provider_status(provider).linked:
            self._toast(f"Link your {provider} subscription in Settings first (not an API key).")
            self.tabs.setCurrentIndex(2)
            return
        if provider == "gemini":
            self._toast("Screen capture needs Claude, Grok, or ChatGPT.")
            return
        self.capture_btn.setEnabled(False)
        self.status_label.setText("Capturing screen…")
        self.hide()
        QTimer.singleShot(90, self._finish_screen_capture)

    def _finish_screen_capture(self):
        jpeg = None
        err = None
        try:
            QApplication.processEvents()
            jpeg = screen_capture.grab_desktop_jpeg()
        except Exception as e:
            err = str(e)
        self.show()
        self.raise_()
        QTimer.singleShot(0, self._apply_stealth)
        self.capture_btn.setEnabled(True)
        if err or not jpeg:
            self.status_label.setText(f"Capture failed: {err or 'empty shot'}")
            self._toast(err or "Could not capture the screen.")
            return
        spoken = re.sub(r"^Live:\s*", "", self.live_line.text() or "").strip()
        if spoken in ("waiting for interviewer…", "listening…"):
            spoken = ""
        lines = [l.strip() for l in self.transcript_box.toPlainText().split("\n") if l.strip()]
        context = spoken or (lines[-1] if lines else "")
        question = context or "Solve the question or coding problem shown on the interview screen."
        self.transcript_box.append("📷 Screen captured — answering the on-screen problem.")
        self._current_q = question
        self._trigger_from_text(
            question,
            image_jpeg=jpeg,
            bridge_hint="the coding problem or question on the screen",
        )

    def _trigger_from_text(self, question: str, image_jpeg=None, bridge_hint=None):
        question = (question or "").strip()
        if not question:
            return

        provider = self.config_data.get("llm_provider", "claude")
        if not subscription_auth.get_provider_status(provider).linked:
            self._toast(f"Link your {provider} subscription in Settings first (not an API key).")
            self.tabs.setCurrentIndex(2)
            return

        self.answer_box.clear()
        self._type_queue.clear()
        self._type_timer.stop()
        self._typing_started = False
        self._pending_space = False
        self._bridge_open = True
        bridge = spoken_bridge(bridge_hint or question)
        self.answer_box.setPlainText(bridge + "\n\n")
        self.status_label.setText("Answering…")
        self._answering = True
        self._last_auto_answer_at = time.time()

        self.config_data["stt_provider"] = self.stt_combo.currentText()
        self.llm_assistant.config = self.config_data
        self.llm_assistant.generate_answer_async(
            cv_context=self.cv_text or "No CV context uploaded.",
            question=question,
            stream_callback=lambda token: self.signals.answer_chunk_received.emit(token),
            complete_callback=lambda full: self.signals.answer_completed.emit(full),
            error_callback=lambda err: self.signals.answer_error.emit(err),
            image_jpeg=image_jpeg,
        )

    def _on_answer_prefetch(self, text: str):
        if not text:
            if self._answering:
                self.llm_assistant._gen_id += 1
                self._answering = False
                self._type_queue.clear()
                self._type_timer.stop()
                self._typing_started = False
                self._pending_space = False
                self._bridge_open = False
                self.answer_box.clear()
                self._current_q = ""
            return
        self.status_label.setText("Answering…")
        self._maybe_instant_answer(text)

    def _on_answer_chunk_received(self, token: str):
        if not token:
            return
        if self._bridge_open:
            self._bridge_open = False
            self.status_label.setText("Answering…")
        # Stream fragments stay glued (Rugged, not R ugged).
        # Only split when the model already included spaces.
        if re.search(r"\s", token):
            parts = re.findall(r"\S+\s*|\s+", token) or [token]
        else:
            parts = [token]
        self._type_queue.extend(parts)
        if not self._typing_started:
            self._typing_started = True
            self._type_next_word()
        if self._type_queue and not self._type_timer.isActive():
            self._type_timer.start()

    def _type_next_word(self):
        while self._type_queue:
            piece = self._type_queue.pop(0)
            if piece.isspace() and "\n" not in piece:
                self._pending_space = True
                continue
            self._append_answer_text(piece)
            break
        if not self._type_queue:
            self._type_timer.stop()

    def _append_answer_text(self, piece: str):
        if not piece:
            return
        if piece.isspace() and "\n" not in piece:
            self._pending_space = True
            return
        if "\n" in piece and not piece.strip():
            self._pending_space = False
            self._insert_at_end(piece)
            return
        if self._pending_space:
            # Don't put a space before punctuation or hyphens (weather-resistant).
            if piece[:1] not in " \t\n,.;:!?)]}'\"”’-":
                piece = " " + piece
            self._pending_space = False
        if piece[-1:] in " \t" and piece.strip():
            self._pending_space = True
            piece = piece.rstrip(" \t")
        self._insert_at_end(piece)

    def _insert_at_end(self, piece: str):
        cursor = self.answer_box.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.insertText(piece)
        self.answer_box.setTextCursor(cursor)
        self.answer_box.ensureCursorVisible()

    def _on_answer_completed(self, full_text: str):
        self._answering = False
        self.status_label.setText("Solution generation complete.")

    def _on_answer_error(self, err: str):
        self._answering = False
        self._type_queue.clear()
        self._type_timer.stop()
        self._typing_started = False
        self._pending_space = False
        self._bridge_open = False
        self.answer_box.append(f"\n[Error]: {err}")
        self.status_label.setText(f"Error: {err}")

    def _copy_answer(self):
        text = self.answer_box.toPlainText()
        if text:
            QApplication.clipboard().setText(text)
            self._toast("Copied to clipboard.")


def main():
    app = QApplication(sys.argv)
    gui = InterviewAssistantGUI()
    screen_stealth.install_app_stealth(app, gui._stealth_on)
    gui.show()
    gui._apply_stealth()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
