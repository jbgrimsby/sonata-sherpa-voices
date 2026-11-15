"""Lightweight TinyTTS ONNX backend used only by the external speech helper."""
import re
import runpy
from pathlib import Path

import numpy as np
import onnxruntime as ort

SAMPLE_RATE = 44100
_SYLLABLE_RE = re.compile(r"([A-Z]+)(\d?)$")
_TOKEN_RE = re.compile(r"[A-Za-z']+|[.,!?;:-]")
_NUMBER_RE = re.compile(r"\d+")
_LETTER_NAMES = {
    "a":"ay","b":"bee","c":"see","d":"dee","e":"ee","f":"ef","g":"gee",
    "h":"aitch","i":"eye","j":"jay","k":"kay","l":"el","m":"em","n":"en",
    "o":"oh","p":"pee","q":"cue","r":"are","s":"ess","t":"tee","u":"you",
    "v":"vee","w":"double you","x":"ex","y":"why","z":"zee",
}
_SMALL = [
    "zero","one","two","three","four","five","six","seven","eight","nine",
    "ten","eleven","twelve","thirteen","fourteen","fifteen","sixteen",
    "seventeen","eighteen","nineteen",
]
_TENS = ["","","twenty","thirty","forty","fifty","sixty","seventy","eighty","ninety"]


def _integer_words(value):
    if value < 20:
        return _SMALL[value]
    if value < 100:
        return _TENS[value // 10] + ("" if value % 10 == 0 else " " + _SMALL[value % 10])
    if value < 1000:
        return _SMALL[value // 100] + " hundred" + (
            "" if value % 100 == 0 else " " + _integer_words(value % 100)
        )
    for amount, name in ((1_000_000_000, "billion"), (1_000_000, "million"), (1000, "thousand")):
        if value >= amount:
            return _integer_words(value // amount) + " " + name + (
                "" if value % amount == 0 else " " + _integer_words(value % amount)
            )
    return " ".join(_SMALL[int(digit)] for digit in str(value))


def _expand_numbers(text):
    def replace(match):
        digits = match.group(0)
        try:
            value = int(digits)
        except ValueError:
            return digits
        return _integer_words(value) if value < 1_000_000_000_000 else " ".join(
            _SMALL[int(digit)] for digit in digits
        )
    return _NUMBER_RE.sub(replace, text)


def _insert_blanks(values):
    result = [0] * (len(values) * 2 + 1)
    result[1::2] = values
    return result


class TinyTTSEngine:
    def __init__(self, model_dir, cmu_path, symbols_path):
        self.model_dir = Path(model_dir)
        self.cmu = self._load_cmu(Path(cmu_path))
        symbol_data = runpy.run_path(str(symbols_path))
        self.symbol_to_id = {
            symbol: index for index, symbol in enumerate(symbol_data["symbols"])
        }
        self.tone_start = symbol_data["language_tone_start_map"]["EN"]
        self.language_id = symbol_data["language_id_map"]["EN"]
        self.encoder = self._session("text_encoder.onnx")
        self.duration = self._session("duration_predictor.onnx")
        self.flow = self._session("flow.onnx")
        self.decoder = self._session("decoder.onnx")

    @staticmethod
    def _load_cmu(path):
        result = {}
        with path.open(encoding="utf-8") as source:
            for line_number, line in enumerate(source, 1):
                if line_number < 49:
                    continue
                parts = line.strip().split("  ", 1)
                if len(parts) == 2:
                    result[parts[0]] = parts[1].replace(" - ", " ").split()
        return result

    def _session(self, name):
        options = ort.SessionOptions()
        options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        options.intra_op_num_threads = max(2, min(8, (os_cpu_count() or 4) // 2))
        return ort.InferenceSession(
            str(self.model_dir / name),
            sess_options=options,
            providers=["CPUExecutionProvider"],
        )

    def _pronunciation(self, word):
        pronunciation = self.cmu.get(word.upper())
        if pronunciation:
            return pronunciation
        # Unknown names and abbreviations remain understandable by spelling
        # them. This also keeps the backend independent of large NLP packages.
        expanded = " ".join(_LETTER_NAMES.get(letter, letter) for letter in word.lower())
        result = []
        for part in expanded.split():
            result.extend(self.cmu.get(part.upper(), []))
        return result

    def _text_to_ids(self, text):
        phones, tones = ["_"], [0]
        for token in _TOKEN_RE.findall(_expand_numbers(text)):
            if token in ".,!?;:-":
                phones.append(token if token in self.symbol_to_id else ",")
                tones.append(0)
                continue
            for item in self._pronunciation(token):
                match = _SYLLABLE_RE.fullmatch(item)
                if match:
                    phones.append(match.group(1).lower())
                    tones.append(int(match.group(2)) + 1 if match.group(2) else 0)
        phones.append("_")
        tones.append(0)
        unknown = self.symbol_to_id["UNK"]
        phone_ids = [self.symbol_to_id.get(phone, unknown) for phone in phones]
        tone_ids = [tone + self.tone_start for tone in tones]
        language_ids = [self.language_id] * len(phone_ids)
        return tuple(_insert_blanks(values) for values in (phone_ids, tone_ids, language_ids))

    @staticmethod
    def _alignment(w_ceil, mask):
        duration = w_ceil[:, 0, :]
        cumulative = np.cumsum(duration, axis=1)
        previous = np.pad(cumulative[:, :-1], ((0, 0), (1, 0)))
        frame = np.arange(mask.shape[2], dtype=np.float32)[None, :, None]
        result = (
            (frame >= previous[:, None, :]) & (frame < cumulative[:, None, :])
        ).astype(np.float32)
        return result[:, None, :, :] * mask

    def generate(self, text, volume=100, length_scale=1.0):
        phone_ids, tone_ids, language_ids = self._text_to_ids(text)
        length = len(phone_ids)
        x = np.asarray(phone_ids, dtype=np.int64)[None, :]
        x_length = np.asarray([length], dtype=np.int64)
        tones = np.asarray(tone_ids, dtype=np.int64)[None, :]
        languages = np.asarray(language_ids, dtype=np.int64)[None, :]
        bert = np.zeros((1, 1024, length), dtype=np.float32)
        ja_bert = np.zeros((1, 768, length), dtype=np.float32)
        sid = np.asarray([0], dtype=np.int64)
        x_enc, mean, logs, x_mask, speaker = self.encoder.run(
            None,
            {
                "phone_ids":x, "phone_lengths":x_length, "tone_ids":tones,
                "language_ids":languages, "bert":bert, "ja_bert":ja_bert,
                "speaker_id":sid,
            },
        )
        logw = self.duration.run(None, {"x":x_enc, "x_mask":x_mask, "g":speaker})[0]
        w_ceil = np.ceil(np.exp(logw) * x_mask * max(0.25, min(4.0, float(length_scale))))
        output_length = max(1, int(w_ceil.sum()))
        y_mask = (
            np.arange(output_length, dtype=np.float32)[None, :]
            < np.asarray([output_length], dtype=np.int64)[:, None]
        ).astype(np.float32)[:, None, :]
        attention = self._alignment(
            w_ceil, y_mask[:, :, :, None] * x_mask[:, :, None, :]
        )
        mean = np.matmul(attention[:, 0], mean.transpose(0, 2, 1)).transpose(0, 2, 1)
        logs = np.matmul(attention[:, 0], logs.transpose(0, 2, 1)).transpose(0, 2, 1)
        latent = mean + np.random.randn(*mean.shape).astype(np.float32) * np.exp(logs) * 0.667
        latent = self.flow.run(
            None, {"z_p":latent, "y_mask":y_mask.astype(np.float32), "g":speaker}
        )[0]
        audio = self.decoder.run(
            None, {"z":(latent * y_mask).astype(np.float32), "g":speaker}
        )[0][0, 0]
        gain = max(0.0, min(2.0, float(volume) / 100.0))
        return (np.clip(audio * gain, -1.0, 1.0) * 32767).astype("<i2").tobytes()


def os_cpu_count():
    import os
    return os.cpu_count()
