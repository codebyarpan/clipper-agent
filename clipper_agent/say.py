"""Runs in its own small environment, started by speaker.py. Reads {"voice", "folder", "lines"} and saves one sound file each."""
import json
import sys
import wave

import numpy
from kokoro import KPipeline

asked = json.load(sys.stdin)
pipeline = KPipeline(lang_code=asked["voice"][0], repo_id="hexgrad/Kokoro-82M")
for n, line in enumerate(asked["lines"]):
    sound = numpy.concatenate([numpy.asarray(part.audio) for part in pipeline(line, voice=asked["voice"])])
    with wave.open(f"{asked['folder']}/voice{n}.wav", "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(24000)
        out.writeframes((numpy.clip(sound, -1, 1) * 32767).astype("int16").tobytes())
