"""Hear a barcode scanner's "good read" beep through the microphone.

The beep of a handheld scanner is a short, almost pure tone (a Zebra DS4608
beeps at about 3 kHz). Through a PC microphone it can be very quiet, often
barely louder than the room as a whole, but all of its energy sits in one
frequency, so in a spectrum it stands far above its neighbours. Speech,
typing and thuds spread their energy over many frequencies or move in pitch.

For each 32 ms frame (hop 16 ms) the detector takes a 512-point FFT and looks
in 1-6 kHz for a peak that
  * holds at least half of the band's energy in that frame (it is a tone), and
  * is far above what that frequency usually holds in this room (it is new).
Two such frames in a row at the same pitch fire one beep; the detector
re-arms only after the tone has stopped, so one beep never turns two pages.

Pure Python (no numpy): about 5-10 % of one CPU core while listening.
Capture uses the Windows waveIn API (winmm.dll) through ctypes.
"""

from __future__ import annotations

import cmath
import ctypes
import math
import sys
import threading
from array import array
from ctypes import wintypes

SAMPLE_RATE = 16000
FRAME = 512  # 32 ms
HOP = 256  # 16 ms
WARMUP_FRAMES = 40  # ~0.64 s after the mic opens: only learn, never fire

MIN_FREQ = 1000.0
MAX_FREQ = 6000.0


def _fft_plan(n: int):
    bits = n.bit_length() - 1
    rev = [int(format(i, f"0{bits}b")[::-1], 2) for i in range(n)]
    tw = [cmath.exp(-2j * math.pi * k / n) for k in range(n // 2)]
    return rev, tw


def _fft(x: list, rev, tw) -> list:
    n = len(x)
    a = [complex(x[r]) for r in rev]
    size = 2
    while size <= n:
        half = size // 2
        step = n // size
        for start in range(0, n, size):
            k = 0
            for j in range(start, start + half):
                t = tw[k] * a[j + half]
                u = a[j]
                a[j] = u + t
                a[j + half] = u - t
                k += step
        size *= 2
    return a


class BeepDetector:
    """Feed 16-bit mono samples, get back how many beeps started."""

    def __init__(
        self,
        sample_rate: int = SAMPLE_RATE,
        concentration: float = 0.5,
        novelty: float = 12.0,
        min_peak: float = 5.0e4,
        onset_frames: int = 2,
        release_frames: int = 4,
        refractory_s: float = 0.25,
        freq_tolerance_hz: float = 40.0,
    ):
        self.sample_rate = sample_rate
        self.concentration = concentration
        self.novelty = novelty
        self.min_peak = min_peak
        self.onset_frames = onset_frames
        self.release_frames = release_frames
        self.refractory_frames = max(1, round(refractory_s * sample_rate / HOP))
        self.freq_tolerance_hz = freq_tolerance_hz
        self._rev, self._tw = _fft_plan(FRAME)
        self._win = [0.5 - 0.5 * math.cos(2 * math.pi * i / FRAME) for i in range(FRAME)]
        hz_per_bin = sample_rate / FRAME
        self._lo = max(2, int(MIN_FREQ / hz_per_bin))
        self._hi = min(FRAME // 2 - 2, int(MAX_FREQ / hz_per_bin) + 1)
        self._hz_per_bin = hz_per_bin
        self._bg: list[float] | None = None  # long-term power per bin
        self._frames_seen = 0
        self._pending = array("h")
        self._hit_run = 0
        self._run_freq = 0.0
        self._quiet_run = 0
        self._in_tone = False
        self._since_fire = 10**9
        self.last_freq = 0.0
        self._fire_peak = 0.0

    # ------------------------------------------------------------ analysis
    def analyse(self, frame) -> tuple[bool, float, float]:
        """Return (is_beep_like, peak frequency, peak power) for one frame."""
        n = FRAME
        mean = sum(frame) / n
        win = self._win
        spec = _fft([(frame[i] - mean) * win[i] for i in range(n)], self._rev, self._tw)
        lo, hi = self._lo, self._hi
        power = [(c.real * c.real + c.imag * c.imag) for c in spec[lo - 3 : hi + 4]]
        band = power[3:-3]
        k = max(range(len(band)), key=band.__getitem__)
        peak = band[k]
        if k > 0 and k < len(band) - 1:
            peak += max(band[k - 1], band[k + 1])
        freq = (k + lo) * self._hz_per_bin
        total = sum(band) + 1e-9
        # a tone is a spike: two bins either side are far lower. A low thud only leaks a
        # slope into the band, whose "peak" sits at the band edge with more energy below it.
        spike = band[k] >= 4.0 * power[k + 1] and band[k] >= 4.0 * power[k + 5]

        bg = self._bg
        if bg is None:
            self._bg = bg = list(band)
        usual = bg[k] + (bg[k - 1] if k > 0 else 0.0) + 1e-9
        hit = (
            self._frames_seen >= WARMUP_FRAMES  # mic start-up clicks, then learn the room
            and spike
            and peak >= self.min_peak
            and peak >= self.concentration * total
            and peak >= self.novelty * usual
        )
        # Track the room's noise floor per frequency: follow drops at once, rise at most
        # 3 % per frame. A steady hum (fan, monitor whine) is learned in ~1.3 s, while a
        # 100 ms beep (or a loud frame just before it) barely moves the floor.
        warm = self._frames_seen < WARMUP_FRAMES
        for i in range(len(band)):
            v = band[i]
            b = bg[i]
            if v < b or warm:
                bg[i] = v if not warm else b + (v - b) * 0.3
            else:
                bg[i] = min(v, b * 1.03)
        self._frames_seen += 1
        return hit, freq, peak

    # ------------------------------------------------------------ state machine
    def _step(self, frame) -> bool:
        hit, freq, peak = self.analyse(frame)
        self._since_fire += 1
        if self._in_tone:
            # The beep is over only when its pitch is really gone, not when noise hides it
            # for a frame or two (else a steady hum would fire again and again).
            gone = abs(freq - self.last_freq) > self.freq_tolerance_hz or peak < self._fire_peak * 0.1
            self._quiet_run = self._quiet_run + 1 if gone else 0
            if self._quiet_run >= self.release_frames:
                self._in_tone = False
            self._hit_run = 0
            return False

        if not hit:
            self._hit_run = 0
            return False
        if self._hit_run and abs(freq - self._run_freq) > self.freq_tolerance_hz:
            self._hit_run = 0  # pitch jumped: not one steady tone
        self._hit_run += 1
        self._run_freq = freq
        if self._hit_run >= self.onset_frames and self._since_fire >= self.refractory_frames:
            self._in_tone = True
            self._since_fire = 0
            self._quiet_run = 0
            self.last_freq = freq
            self._fire_peak = peak
            return True
        return False

    def feed(self, samples) -> int:
        """Consume samples (any length); return the number of new beeps."""
        self._pending.extend(samples)
        beeps = 0
        while len(self._pending) >= FRAME:
            if self._step(self._pending[:FRAME]):
                beeps += 1
            del self._pending[:HOP]
        return beeps


# ---------------------------------------------------------------- capture
class MicUnavailable(RuntimeError):
    pass


if sys.platform == "win32":

    class WAVEFORMATEX(ctypes.Structure):
        _pack_ = 1
        _fields_ = [
            ("wFormatTag", wintypes.WORD),
            ("nChannels", wintypes.WORD),
            ("nSamplesPerSec", wintypes.DWORD),
            ("nAvgBytesPerSec", wintypes.DWORD),
            ("nBlockAlign", wintypes.WORD),
            ("wBitsPerSample", wintypes.WORD),
            ("cbSize", wintypes.WORD),
        ]

    class WAVEHDR(ctypes.Structure):
        _pack_ = 1
        _fields_ = [
            ("lpData", ctypes.c_void_p),
            ("dwBufferLength", wintypes.DWORD),
            ("dwBytesRecorded", wintypes.DWORD),
            ("dwUser", ctypes.c_size_t),
            ("dwFlags", wintypes.DWORD),
            ("dwLoops", wintypes.DWORD),
            ("lpNext", ctypes.c_void_p),
            ("reserved", ctypes.c_size_t),
        ]


WAVE_MAPPER = 0xFFFFFFFF
WAVE_FORMAT_PCM = 1
CALLBACK_EVENT = 0x00050000
WHDR_DONE = 0x00000001


class MicBeepListener:
    """Listen on the default microphone in a background thread.

    `on_beep` is called from that thread; hand it to the GUI thread yourself.
    """

    def __init__(self, on_beep, detector: BeepDetector | None = None, n_buffers: int = 6, buffer_samples: int = 640):
        self.on_beep = on_beep
        self.detector = detector or BeepDetector()
        self.n_buffers = n_buffers
        self.buffer_samples = buffer_samples
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._error: str | None = None

    def start(self):
        if sys.platform != "win32":
            raise MicUnavailable("仅支持 Windows")
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._ready.clear()
        self._error = None
        self._thread = threading.Thread(target=self._run, name="mic-beep", daemon=True)
        self._thread.start()
        self._ready.wait(3.0)
        if self._error:
            self._thread.join(1.0)
            raise MicUnavailable(self._error)

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(2.0)
        self._thread = None

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def _run(self):
        winmm = ctypes.WinDLL("winmm")
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateEventW.restype = wintypes.HANDLE
        kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        winmm.waveInOpen.argtypes = [
            ctypes.POINTER(wintypes.HANDLE),
            wintypes.UINT,
            ctypes.POINTER(WAVEFORMATEX),
            ctypes.c_size_t,
            ctypes.c_size_t,
            wintypes.DWORD,
        ]
        for name in ("waveInPrepareHeader", "waveInUnprepareHeader", "waveInAddBuffer"):
            getattr(winmm, name).argtypes = [wintypes.HANDLE, ctypes.POINTER(WAVEHDR), wintypes.UINT]
        for name in ("waveInStart", "waveInStop", "waveInReset", "waveInClose"):
            getattr(winmm, name).argtypes = [wintypes.HANDLE]

        fmt = WAVEFORMATEX(
            wFormatTag=WAVE_FORMAT_PCM,
            nChannels=1,
            nSamplesPerSec=SAMPLE_RATE,
            nAvgBytesPerSec=SAMPLE_RATE * 2,
            nBlockAlign=2,
            wBitsPerSample=16,
            cbSize=0,
        )
        event = kernel32.CreateEventW(None, False, False, None)
        handle = wintypes.HANDLE()
        res = winmm.waveInOpen(ctypes.byref(handle), WAVE_MAPPER, ctypes.byref(fmt), event or 0, 0, CALLBACK_EVENT)
        if res != 0:
            kernel32.CloseHandle(event)
            self._error = f"无法打开麦克风（waveInOpen 错误 {res}），请检查是否接入麦克风并允许应用访问"
            self._ready.set()
            return

        nbytes = self.buffer_samples * 2
        buffers = [ctypes.create_string_buffer(nbytes) for _ in range(self.n_buffers)]
        headers = [WAVEHDR() for _ in range(self.n_buffers)]
        hsize = ctypes.sizeof(WAVEHDR)
        try:
            for buf, hdr in zip(buffers, headers):
                hdr.lpData = ctypes.cast(buf, ctypes.c_void_p)
                hdr.dwBufferLength = nbytes
                winmm.waveInPrepareHeader(handle, ctypes.byref(hdr), hsize)
                winmm.waveInAddBuffer(handle, ctypes.byref(hdr), hsize)
            if winmm.waveInStart(handle) != 0:
                self._error = "麦克风启动失败"
                self._ready.set()
                return
            self._ready.set()

            idx = 0
            while not self._stop.is_set():
                hdr = headers[idx]
                if not (hdr.dwFlags & WHDR_DONE):
                    kernel32.WaitForSingleObject(event, 200)
                    continue
                data = ctypes.string_at(hdr.lpData, hdr.dwBytesRecorded)
                hdr.dwFlags &= ~WHDR_DONE
                hdr.dwBytesRecorded = 0
                winmm.waveInAddBuffer(handle, ctypes.byref(hdr), hsize)
                idx = (idx + 1) % self.n_buffers
                if data:
                    samples = array("h")
                    samples.frombytes(data[: len(data) - len(data) % 2])
                    for _ in range(self.detector.feed(samples)):
                        try:
                            self.on_beep()
                        except Exception:
                            pass
        finally:
            winmm.waveInStop(handle)
            winmm.waveInReset(handle)
            for hdr in headers:
                winmm.waveInUnprepareHeader(handle, ctypes.byref(hdr), hsize)
            winmm.waveInClose(handle)
            kernel32.CloseHandle(event)
            self._ready.set()
