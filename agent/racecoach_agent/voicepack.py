"""Nagrywa typowe frazy trenera do paczki dla stanowisk. Uruchamia je centrala: python -m racecoach_agent.voicepack <folder> <głos>."""
from __future__ import annotations

import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .voice import DEFAULT_VOICE, PRESETS, cache_name, pack_phrases


def record(folder, voice=DEFAULT_VOICE, phrases=None):
    import edge_tts
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    phrases = phrases or pack_phrases()
    name, rate, pitch = PRESETS[voice]
    done = [0]

    def one(text):
        target = folder / cache_name(voice, text)
        if not target.exists() or not target.stat().st_size:
            temporary = target.with_suffix(".part")
            for attempt in (1, 2, 3):
                try:
                    edge_tts.Communicate(text, name, rate=rate, pitch=pitch, connect_timeout=10, receive_timeout=30).save_sync(str(temporary))
                    break
                except Exception:
                    if attempt == 3:
                        raise
            temporary.replace(target)
        done[0] += 1
        print(round(done[0] * 100 / len(phrases)), flush=True)
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(one, phrases))
    return len(phrases)


if __name__ == "__main__":
    record(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else DEFAULT_VOICE)
