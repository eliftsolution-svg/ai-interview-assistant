import re
import time
import threading
import numpy as np
from typing import Callable, Optional

TARGET_STT_RATE = 16000
PARTIAL_EVERY_SEC = 0.45
SILENCE_END_SEC = 1.0  # show the answer 1s after interviewer stops
PREFETCH_SEC = 0.25  # start Grok thinking during that 1s pause
SPEECH_START_SEC = 0.08
MIN_UTTERANCE_SEC = 0.35
RMS_SPEECH = 45.0
PARTIAL_WINDOW_SEC = 6.0

QUESTION_HINTS = (
    "?", "tell me", "can you", "could you", "would you", "how would", "how do",
    "how does", "what is", "what are", "what would", "why ", "walk me", "explain",
    "describe", "implement", "write a", "write an", "write the", "code ",
    "function", "algorithm", "complexity", "design", "experience", "resume",
    "project", "leetcode", "solve",
    "کیا", "کیوں", "کیسے", "بتائیں", "بتاؤ", "وضاحت", "تجربہ", "پروجیکٹ",
    "لکھیں", "مسئلہ", "سوال",
)


def looks_like_interview_question(text: str) -> bool:
    """Any real utterance after the speaker stops is worth answering."""
    t = (text or "").strip()
    if len(t) < 8:
        return False
    return len(t.split()) >= 3 or any(h in t.lower() or h in t for h in QUESTION_HINTS)


_whisper_model = None
_whisper_lock = threading.Lock()


def _get_whisper():
    """Load Whisper once. Prefer CPU int8; CUDA is skipped unless cublas is available."""
    global _whisper_model
    if _whisper_model is not None:
        return _whisper_model
    with _whisper_lock:
        if _whisper_model is not None:
            return _whisper_model
        from faster_whisper import WhisperModel

        last_error = None
        for device, compute in (("cpu", "int8"), ("cpu", "float32")):
            try:
                _whisper_model = WhisperModel("base", device=device, compute_type=compute)
                print(f"[AudioTranscriber] Speech model ready ({device}/{compute})")
                return _whisper_model
            except Exception as e:
                last_error = e
                print(f"[AudioTranscriber] {device}/{compute} failed: {e}")
        raise last_error or RuntimeError("Could not load speech model")


class AudioTranscriber:
    """Live speaker-loopback transcription (Urdu / English) with sub-second partials."""

    def __init__(self, config: dict):
        self.config = config
        self.is_recording = False
        self.thread: Optional[threading.Thread] = None
        self.on_transcription_callback: Optional[Callable[[str], None]] = None
        self.on_partial_callback: Optional[Callable[[str], None]] = None
        self.on_prefetch_callback: Optional[Callable[[str], None]] = None
        self.on_status_callback: Optional[Callable[[str], None]] = None
        self.device_name = ""
        self._lang: Optional[str] = None
        self._infer_lock = threading.Lock()
        self._last_partial_text = ""
        self._utt_id = 0

    def start(
        self,
        on_transcription: Callable[[str], None],
        on_status: Optional[Callable[[str], None]] = None,
        on_partial: Optional[Callable[[str], None]] = None,
        on_prefetch: Optional[Callable[[str], None]] = None,
    ):
        if self.is_recording:
            return
        self.is_recording = True
        self.on_transcription_callback = on_transcription
        self.on_partial_callback = on_partial
        self.on_prefetch_callback = on_prefetch
        self.on_status_callback = on_status
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def stop(self):
        self.is_recording = False
        if self.thread and self.thread.is_alive():
            self.thread.join(timeout=2.0)
        if self.on_status_callback:
            self.on_status_callback("Audio capture stopped.")

    def _status(self, msg: str):
        print(f"[AudioTranscriber] {msg}")
        if self.on_status_callback:
            self.on_status_callback(msg)

    def _run(self):
        try:
            import pyaudiowpatch as pyaudio
        except ImportError:
            self._status("PyAudioWPatch is missing — cannot capture speaker audio.")
            self.is_recording = False
            return

        self._status("Loading live speech model (Urdu + English)...")
        try:
            _get_whisper()
        except Exception as e:
            self._status(f"Speech model failed: {e}")
            self.is_recording = False
            return

        pa = pyaudio.PyAudio()
        stream = None
        try:
            device = self._pick_loopback_device(pa)
            if not device:
                self._status("No speaker loopback device found.")
                self.is_recording = False
                return

            cap_rate = int(device["defaultSampleRate"]) or 48000
            channels = max(1, int(device["maxInputChannels"]))
            self.device_name = device.get("name", "Speakers")
            self._status(f"Live listening - {self.device_name}")

            stream = pa.open(
                format=pyaudio.paInt16,
                channels=channels,
                rate=cap_rate,
                input=True,
                input_device_index=int(device["index"]),
                frames_per_buffer=512,
            )

            speech = False
            uttered = []
            silent_samples = 0
            voiced_samples = 0
            last_partial = 0.0
            self._last_partial_text = ""
            max_partial = int(TARGET_STT_RATE * PARTIAL_WINDOW_SEC)
            prefetch_sent = False
            prefetch_samples = int(TARGET_STT_RATE * PREFETCH_SEC)

            while self.is_recording:
                try:
                    data = stream.read(512, exception_on_overflow=False)
                except Exception as e:
                    self._status(f"Audio Error: {e}")
                    time.sleep(0.05)
                    continue

                raw = np.frombuffer(data, dtype=np.int16)
                mono = self._to_mono_int16(raw, channels)
                pcm = self._resample_int16(mono, cap_rate, TARGET_STT_RATE)

                rms = float(np.sqrt(np.mean(pcm.astype(np.float32) ** 2))) if len(pcm) else 0.0
                is_loud = rms >= RMS_SPEECH

                if is_loud:
                    if prefetch_sent and speech:
                        prefetch_sent = False
                        if self.on_prefetch_callback:
                            self.on_prefetch_callback("")
                    voiced_samples += len(pcm)
                    silent_samples = 0
                    uttered.append(pcm)
                    if not speech and voiced_samples >= int(TARGET_STT_RATE * SPEECH_START_SEC):
                        speech = True
                        prefetch_sent = False
                        self._utt_id += 1
                    now = time.time()
                    if speech and (now - last_partial) >= PARTIAL_EVERY_SEC:
                        last_partial = now
                        audio = np.concatenate(uttered)
                        if len(audio) > max_partial:
                            audio = audio[-max_partial:]
                        self._transcribe_async(audio, final=False, utt_id=self._utt_id)
                else:
                    silent_samples += len(pcm)
                    voiced_samples = 0
                    if speech and (not prefetch_sent) and silent_samples >= prefetch_samples:
                        early = self._clean(self._last_partial_text)
                        if early:
                            prefetch_sent = True
                            if self.on_prefetch_callback:
                                self.on_prefetch_callback(early)
                    if speech and silent_samples >= int(TARGET_STT_RATE * SILENCE_END_SEC):
                        # Speaker stopped for 1s — answer from the live line immediately.
                        # Do not re-run Whisper on the full clip (that caused the ~10s delay).
                        clip = np.concatenate(uttered) if uttered else None
                        speech = False
                        uttered = []
                        silent_samples = 0
                        prefetch_sent = False
                        threading.Thread(
                            target=self._commit_after_silence,
                            args=(clip, self._utt_id),
                            daemon=True,
                        ).start()
                    elif not speech:
                        uttered = []
                        if silent_samples > TARGET_STT_RATE * 8:
                            self._lang = None

        except Exception as e:
            self._status(f"Speaker capture failed: {e}")
        finally:
            if stream is not None:
                try:
                    stream.stop_stream()
                    stream.close()
                except Exception:
                    pass
            try:
                pa.terminate()
            except Exception:
                pass

    def _commit_after_silence(self, clip: Optional[np.ndarray], utt_id: int):
        """1s after they stop: fire the last live transcript. Skip a full re-transcribe."""
        if utt_id != self._utt_id:
            return
        if not self._clean(self._last_partial_text):
            # Last Whisper pass may still be running — wait briefly, then use it.
            acquired = self._infer_lock.acquire(timeout=0.9)
            if acquired:
                self._infer_lock.release()
        if utt_id != self._utt_id:
            return
        text = self._clean(self._last_partial_text)
        self._last_partial_text = ""
        self._utt_id += 1  # drop leftover partial jobs for this clip
        if text and self.on_transcription_callback:
            self.on_transcription_callback(text)
        elif clip is not None and len(clip) >= int(TARGET_STT_RATE * MIN_UTTERANCE_SEC):
            max_s = int(TARGET_STT_RATE * 4)
            audio = clip[-max_s:] if len(clip) > max_s else clip
            self._transcribe_async(audio, final=True, utt_id=self._utt_id)
        if self.on_partial_callback:
            self.on_partial_callback("")

    def _transcribe_async(self, audio_int16: np.ndarray, final: bool, utt_id: Optional[int] = None):
        if not final and self._infer_lock.locked():
            return
        if utt_id is None:
            utt_id = self._utt_id
        threading.Thread(
            target=self._transcribe_job,
            args=(audio_int16.copy(), final, utt_id),
            daemon=True,
        ).start()

    def _transcribe_job(self, audio_int16: np.ndarray, final: bool, utt_id: int):
        acquired = False
        try:
            if final:
                acquired = self._infer_lock.acquire(timeout=6)
            else:
                acquired = self._infer_lock.acquire(blocking=False)
            if not acquired:
                return
            if utt_id != self._utt_id:
                return
            text, lang = self._whisper(audio_int16)
            text = self._clean(text)
            if lang:
                self._lang = lang
            if not text:
                return
            if utt_id != self._utt_id:
                return
            if final:
                if self.on_transcription_callback:
                    self.on_transcription_callback(text)
                if self.on_partial_callback:
                    self.on_partial_callback("")
            else:
                self._last_partial_text = text
                if self.on_partial_callback:
                    tag = f"[{lang}] " if lang else ""
                    self.on_partial_callback(tag + text)
        except Exception as e:
            print(f"[STT]: {e}")
        finally:
            if acquired:
                self._infer_lock.release()

    def _whisper(self, audio_int16: np.ndarray) -> tuple:
        model = _get_whisper()
        audio = audio_int16.astype(np.float32) / 32768.0
        peak = float(np.max(np.abs(audio))) if len(audio) else 0.0
        if peak > 0.02:
            audio = audio * min(0.95 / peak, 4.0)
        kwargs = {
            "language": self._lang,
            "beam_size": 1,
            "vad_filter": False,
            "without_timestamps": True,
            "condition_on_previous_text": False,
            "temperature": 0.0,
        }
        segments, info = model.transcribe(audio, **kwargs)
        text = "".join(seg.text for seg in segments).strip()
        lang = getattr(info, "language", None)
        prob = float(getattr(info, "language_probability", 0) or 0)
        if lang and prob < 0.45:
            lang = self._lang
        return text, lang

    def _pick_loopback_device(self, pa) -> Optional[dict]:
        try:
            device = pa.get_default_wasapi_loopback()
            if device and int(device.get("maxInputChannels") or 0) > 0:
                return device
        except Exception:
            pass
        try:
            for loopback in pa.get_loopback_device_info_generator():
                name = (loopback.get("name") or "").lower()
                if "headphone" in name or "speaker" in name:
                    return loopback
            for loopback in pa.get_loopback_device_info_generator():
                if int(loopback.get("maxInputChannels") or 0) > 0:
                    return loopback
        except Exception:
            pass
        return None

    def _to_mono_int16(self, audio: np.ndarray, channels: int) -> np.ndarray:
        if channels <= 1:
            return audio.astype(np.int16, copy=False)
        usable = audio[: len(audio) - (len(audio) % channels)]
        if len(usable) == 0:
            return np.zeros(0, dtype=np.int16)
        return usable.reshape(-1, channels).mean(axis=1).astype(np.int16)

    def _resample_int16(self, audio: np.ndarray, src_rate: int, dst_rate: int) -> np.ndarray:
        if src_rate == dst_rate or len(audio) == 0:
            return audio
        n_dst = max(1, int(round(len(audio) * dst_rate / src_rate)))
        x_old = np.linspace(0.0, 1.0, num=len(audio), endpoint=False)
        x_new = np.linspace(0.0, 1.0, num=n_dst, endpoint=False)
        resampled = np.interp(x_new, x_old, audio.astype(np.float32))
        return np.clip(resampled, -32768, 32767).astype(np.int16)

    def _clean(self, text: str) -> str:
        text = re.sub(r"\s+", " ", (text or "")).strip()
        if len(text) < 2:
            return ""
        low = text.lower().strip(" .")
        if low in {"um", "uh", "hmm", "you", "the", "a", "thank you"}:
            return ""
        return text
