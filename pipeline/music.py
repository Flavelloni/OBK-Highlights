"""Render an original, instrumental roots backing loop; no third-party samples."""
import argparse
from pathlib import Path
import subprocess
import wave
import numpy as np


def render(destination):
    sr = 44100; bpm = 96; beat = 60 / bpm; bars = 16; duration = bars * 4 * beat
    music = np.zeros(round((duration + 2) * sr), np.float64)
    rng = np.random.default_rng(41)
    def note(t, frequency, length, gain, guitar=True):
        n = round(length * sr); x = np.arange(n) / sr
        if guitar:
            wavelet = sum(np.sin(2 * np.pi * frequency * harmonic * x + .01 * harmonic) / harmonic**1.5 for harmonic in range(1, 7))
            wavelet *= np.exp(-x * 4.2) * np.minimum(x * 250, 1)
        else:
            wavelet = np.sin(2 * np.pi * frequency * x) * np.exp(-x * 5) * np.minimum(x * 150, 1)
        index = round(t * sr); music[index:index+n] += wavelet * gain
    # An original twelve-bar-style progression in G, extended to a loop.
    chords = [(98, [196,246.94,293.66]), (130.81,[196,261.63,329.63]), (98,[196,246.94,293.66]), (146.83,[220,293.66,369.99])]
    for bar in range(bars):
        root, chord = chords[(bar // 4) % 4]
        for b in range(4):
            t = (bar * 4 + b) * beat
            note(t, root if b % 2 == 0 else root * 1.5, .45, .12, False)
            for i, f in enumerate(chord): note(t + .015 * i, f, .8, .035 if b % 2 == 0 else .05)
            # Soft original brush/percussion, generated from noise.
            n = round(.13 * sr); env = np.exp(-np.arange(n) / (sr * .025))
            noise = rng.standard_normal(n); noise = np.diff(noise, prepend=0)
            index = round((t + beat * .5) * sr); music[index:index+n] += noise * env * .014
            if b in (1, 3):
                index = round(t * sr); music[index:index+n] += rng.standard_normal(n) * env * .027
    # Fold instrument tails into the start so the loop boundary stays continuous.
    body = music[:round(duration * sr)].copy(); tail = music[len(body):]; body[:len(tail)] += tail
    body = np.tanh(body * 1.4) * .8
    destination = Path(destination); destination.parent.mkdir(parents=True, exist_ok=True)
    wav = destination.with_suffix('.wav')
    with wave.open(str(wav), 'wb') as stream:
        stream.setnchannels(1); stream.setsampwidth(2); stream.setframerate(sr)
        stream.writeframes((body * 32767).astype('<i2').tobytes())
    subprocess.run(['ffmpeg','-v','error','-y','-i',str(wav),'-c:a','aac','-b:a','128k','-movflags','+faststart',str(destination)],check=True)
    wav.unlink()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(); parser.add_argument('output'); render(parser.parse_args().output)
