"""Text -> phoneme ids. Phonemes come from espeak-ng (the copy bundled by espeakng-loader) through phonemizer."""
import re

_pad = "_"
_punct = ';:,.!?¡¿—…"«»“” '
_letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
_ipa = "ɑɐɒæɓʙβɔɕçɗɖðʤəɘɚɛɜɝɞɟʄɡɠɢʛɦɧħɥʜɨɪʝɭɬɫɮʟɱɯɰŋɳɲɴøɵɸθœɶʘɹɺɾɻʀʁɽʂʃʈʧʉʊʋⱱʌɣɤʍχʎʏʑʐʒʔʡʕʢǀǁǂǃˈˌːˑʼʴʰʱʲʷˠˤ˞↓↑→↗↘'̩ᵻ"

_BASE = list(dict.fromkeys([_pad] + list(_punct) + list(_letters) + list(_ipa)))
# Non-speech sound tags (Goldfinch): one symbol each, appended after the base symbols (Junco uses only the base).
TAGS = ["laugh", "sigh", "breath", "lipsmack", "throat", "noise"]
TAG_SYM = {t: chr(0xE000 + i) for i, t in enumerate(TAGS)}
SYMBOLS = _BASE + list(TAG_SYM.values())
SYM2ID = {s: i for i, s in enumerate(SYMBOLS)}

_TAG_RE = re.compile(r"\[\s*(laugh\w*|giggle\w*|chuckle\w*|sigh\w*|breath\w*|inhale\w*|exhale\w*|lipsmack|lip smack|"
                     r"throat\w*|clears? throat|cough\w*|sniff\w*|noise)\s*\]", re.I)


def tag_name(raw):
    r = raw.lower()
    for key, t in (("laugh", "laugh"), ("giggl", "laugh"), ("chuckl", "laugh"), ("sigh", "sigh"), ("breath", "breath"),
                   ("inhal", "breath"), ("exhal", "breath"), ("lip", "lipsmack"), ("throat", "throat"),
                   ("cough", "throat")):
        if key in r:
            return t
    return "noise"


def split_tags(text):
    """'Oh [laugh] no' -> [('text', 'Oh '), ('tag', 'laugh'), ('text', ' no')]."""
    out, pos = [], 0
    for m in _TAG_RE.finditer(text):
        if m.start() > pos:
            out.append(("text", text[pos:m.start()]))
        out.append(("tag", tag_name(m.group(1))))
        pos = m.end()
    if pos < len(text):
        out.append(("text", text[pos:]))
    return out


def strip_tags(text):
    return re.sub(r"\s+", " ", _TAG_RE.sub(" ", text)).strip()


def to_ids(phonemes):
    """Phoneme string -> ids with a blank (0) between every symbol, as the model was trained."""
    ids = [SYM2ID[c] for c in phonemes if c in SYM2ID]
    out = [0] * (2 * len(ids) + 1)
    out[1::2] = ids
    return out


def split_sentences(text, max_chars=300):
    """Sentences (on . ! ? ;), and over-long ones split again at commas so no chunk runs away."""
    out = []
    for s in re.split(r"(?<=[.!?;])\s+", text.strip()):
        if not re.search(r"\w", s):
            continue
        while len(s) > max_chars:
            cut = max((s.rfind(c, 0, max_chars) for c in ",:—"), default=-1)
            if cut < max_chars // 3:
                cut = s.rfind(" ", 0, max_chars)
            if cut <= 0:
                break
            out.append(s[:cut + 1].strip())
            s = s[cut + 1:].strip()
        if s:
            out.append(s)
    return out


class Phonemizer:
    """espeak-ng en-us IPA with stress marks and punctuation kept. Created once: the backend costs ~200 ms."""

    def __init__(self):
        try:
            import espeakng_loader
            from phonemizer.backend.espeak.wrapper import EspeakWrapper
            EspeakWrapper.set_library(espeakng_loader.get_library_path())
            EspeakWrapper.set_data_path(espeakng_loader.get_data_path())
        except ImportError:  # fall back to a system espeak-ng
            pass
        from phonemizer.backend import EspeakBackend
        self.backend = EspeakBackend("en-us", preserve_punctuation=True, with_stress=True,
                                     language_switch="remove-flags")

    def __call__(self, sentences):
        return self.backend.phonemize(list(sentences), strip=True, njobs=1)

    def tagged(self, sentences):
        """Like __call__, but [laugh]-style tags become sound symbols placed between the phonemised words."""
        parts = [split_tags(s) for s in sentences]
        pieces = [p for ps in parts for k, p in ps if k == "text" and re.search(r"[A-Za-z]", p)]
        ph = iter(self(pieces) if pieces else [])
        out = []
        for ps in parts:
            seq = []
            for k, p in ps:
                if k == "tag":
                    seq.append(TAG_SYM[p])
                elif re.search(r"[A-Za-z]", p):
                    seq.append(next(ph))
                elif p.strip():
                    seq.append(p.strip())
            out.append(" ".join(x for x in seq if x))
        return out
