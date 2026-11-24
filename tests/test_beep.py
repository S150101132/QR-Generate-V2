import math
import random
import unittest
import wave
from array import array
from pathlib import Path

from qrgen.beep import SAMPLE_RATE as SR, WARMUP_FRAMES, BeepDetector


def tone(freq, ms, amp=8000):
    return [int(amp * math.sin(2 * math.pi * freq * i / SR)) for i in range(SR * ms // 1000)]


def noise(ms, amp=300, seed=1):
    rnd = random.Random(seed)
    return [int(rnd.gauss(0, amp)) for _ in range(SR * ms // 1000)]


def mix(a, b):
    return [max(-32768, min(32767, x + y)) for x, y in zip(a, b)]


def listening(room=None):
    """A detector that has had its mic open for a second, as in the app."""
    d = BeepDetector()
    d.feed(room if room is not None else noise(1000, seed=99))
    return d


def voice(ms, f0=150):
    # harmonic-rich, like speech: energy spread over many partials, no single tone
    return [
        int(sum(3000 / k * math.sin(2 * math.pi * f0 * k * i / SR + k) for k in range(1, 21)))
        for i in range(SR * ms // 1000)
    ]


class BeepDetectorTests(unittest.TestCase):
    def test_scanner_beeps_across_common_pitches(self):
        for freq in (1500, 2700, 4000, 5500):
            d = listening()
            sig = noise(500) + mix(tone(freq, 120), noise(120, seed=2)) + noise(300, seed=3)
            self.assertEqual(d.feed(sig), 1, f"{freq} Hz beep must count once")
            self.assertAlmostEqual(d.last_freq, freq, delta=60)

    def test_noise_and_voice_do_not_turn_pages(self):
        self.assertEqual(listening().feed(noise(3000, amp=3000)), 0, "loud noise is not a beep")
        self.assertEqual(listening().feed(voice(3000)), 0, "talking is not a beep")

    def test_steady_hum_does_not_keep_turning_pages(self):
        # a fan or monitor whine is a steady tone: at most one page, then it is learned as room noise
        self.assertLessEqual(listening().feed(mix(tone(3000, 5000, amp=400), noise(5000))), 1)

    def test_one_beep_is_one_page(self):
        d = listening()
        self.assertEqual(d.feed(noise(200) + tone(2700, 1000) + noise(200, seed=4)), 1, "a long beep turns one page")
        d = listening()
        self.assertEqual(d.feed(noise(200) + tone(2000, 60) + tone(3000, 60) + noise(200)), 1, "two-tone beep turns one page")

    def test_consecutive_scans_each_count(self):
        d = listening()
        gap = noise(150, seed=5)
        self.assertEqual(d.feed(noise(200) + tone(2700, 80) + gap + tone(2700, 80) + gap), 2)

    def test_mic_start_up_sounds_are_ignored(self):
        # on site a ~1 kHz click came right after the mic opened (2026-11-24); never a page turn
        d = BeepDetector()
        warmup_ms = WARMUP_FRAMES * 256 * 1000 // SR
        self.assertEqual(d.feed(noise(200) + tone(1050, 80) + noise(warmup_ms - 300, seed=7)), 0)
        self.assertEqual(d.feed(noise(300, seed=9) + tone(2700, 100) + noise(300, seed=8)), 1, "after warm-up beeps count again")

    def test_feed_accepts_any_chunking(self):
        sig = noise(300) + tone(3000, 100) + noise(300, seed=6)
        d = listening()
        self.assertEqual(sum(d.feed(sig[i:i + 137]) for i in range(0, len(sig), 137)), 1)


FIXTURES = Path(__file__).parent / "fixtures"


def load(name):
    with wave.open(str(FIXTURES / name)) as w:
        assert w.getframerate() == SR and w.getsampwidth() == 2 and w.getnchannels() == 1
        a = array("h")
        a.frombytes(w.readframes(w.getnframes()))
    return a


class RealRecordingTests(unittest.TestCase):
    """Recorded on site through the PC microphone (2026-11-24) with a Zebra DS4608.

    The beep is ~3 kHz and very quiet at the mic: often barely above the room noise.
    If a change makes one of these fail, the app stops turning pages on real scans
    (or turns them on room noise); re-tune BeepDetector's thresholds, don't loosen the test.
    """

    def test_every_real_beep_is_heard(self):
        d = listening(load("room_no_beep.wav")[:SR])
        self.assertEqual(d.feed(load("ds4608_beeps_x7.wav")), 7, "all 7 recorded DS4608 beeps must be detected")
        self.assertAlmostEqual(d.last_freq, 3000, delta=60)

    def test_half_volume_beeps_still_heard(self):
        beeps, room = load("ds4608_beeps_x7.wav"), load("room_no_beep.wav")
        quieter = [max(-32768, min(32767, b // 2 + room[i % len(room)])) for i, b in enumerate(beeps)]
        self.assertEqual(listening(room[:SR]).feed(quieter), 7, "scanner a bit further from the mic must still work")

    def test_real_room_sounds_are_not_beeps(self):
        self.assertEqual(listening().feed(load("room_no_beep.wav")), 0, "16 s of the real room must not turn pages")
        self.assertEqual(listening().feed(load("room_bump_no_beep.wav")), 0, "a loud thud must not turn a page")


if __name__ == "__main__":
    unittest.main()
