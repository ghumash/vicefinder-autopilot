"""Звук игры под диктором Vice Explained: только звуки игры - без голоса стримера и без музыки (радио, треки).

Зачем (по опыту Live From Vice, pipeline/mute_music.py там): игровое радио и музыка стрима - Content ID; голос стримера
под нашим диктором - каша и признак «чужого контента». Demucs (htdemucs, CPU) делит звук на голос / ударные / бас /
прочее: голос выбрасываем целиком, а там, где бас и ударные звучат вместе и долго (музыка), глушим и остальное.
Запуск - Python из venv demucs (%LOCALAPPDATA%/claude-venvs/demucs):
  python game_audio.py <in.wav> <out.wav> [--report game_audio.json]
"""
import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
import soundfile as sf

FRAME, MUSIC_DB, HOLD, FADE = 0.5, -38.0, 6, 0.25     # как в Live From Vice: шаг 0,5 с, порог музыки, сглаживание 3 с


def rms_db(x, sr):
    n = int(sr * FRAME)
    mono = x.mean(axis=1)
    frames = mono[: len(mono) // n * n].reshape(-1, n)
    return 20 * np.log10(np.sqrt((frames ** 2).mean(axis=1)) + 1e-9)


def median_filter(v, k):
    pad = np.pad(v, (k // 2, k - 1 - k // 2), mode="edge")
    return np.array([np.median(pad[i:i + k]) for i in range(len(v))])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("inp")
    ap.add_argument("out")
    ap.add_argument("--report")
    a = ap.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run([sys.executable, "-m", "demucs", "-n", "htdemucs", "-d", "cpu", "-o", tmp, a.inp],
                       check=True, capture_output=True)
        sd = next(Path(tmp).glob("htdemucs/*"))
        st = {s: sf.read(sd / f"{s}.wav", always_2d=True) for s in ("drums", "bass", "other")}
    sr = st["drums"][1]
    d, b, o = (st[s][0] for s in ("drums", "bass", "other"))
    music = median_filter(((rms_db(b, sr) > MUSIC_DB) & (rms_db(d, sr) > MUSIC_DB)).astype(float), HOLD) > 0.5
    n = int(sr * FRAME)
    gate = np.repeat(music.astype(float), n)
    gate = np.pad(gate, (0, max(0, len(d) - len(gate))), mode="edge")[: len(d)]
    k = max(1, int(sr * FADE))
    gate = np.convolve(gate, np.ones(k) / k, mode="same")
    clean = (d + b + o) * (1 - gate)[:, None]               # голос стримера не берём совсем
    peak = np.abs(clean).max()
    if peak > 0.99:
        clean *= 0.99 / peak
    sf.write(a.out, clean, sr)
    rep = {"music_seconds": round(music.sum() * FRAME, 1), "voice_removed": True}
    if a.report:
        Path(a.report).write_text(json.dumps(rep, ensure_ascii=False), encoding="utf-8")
    print(f"ok: {a.out} - голос стримера убран, музыка заглушена {rep['music_seconds']} с")


if __name__ == "__main__":
    main()
