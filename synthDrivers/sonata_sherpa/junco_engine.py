"""Junco v0.1 ONNX CPU adapter; no Torch, wheel or network access.

Flock Speech's Apache-2.0 inference implementation is in _junco. Sonata adds
bounded allocation, cooperative cancellation and its existing shared IPA lease.
"""
import json
from pathlib import Path
import unicodedata
import numpy as np
from _junco.engine import Engine
from _junco.text import SYM2ID, TAG_SYM, to_ids
from ipa_frontend import IPAFrontend

_JUNCO_SYMBOLS=frozenset(SYM2ID).difference(TAG_SYM.values())


class _Cancelled(Exception):
    pass


def _supported_phones(phones):
    """Separate unsupported punctuation, never silently discard a speech sound.

    eSpeak/phonemizer can preserve parentheses although Junco's vocabulary
    does not contain them. Upstream to_ids simply omits unknown characters;
    use a boundary instead so `(word)word` cannot become one joined unit.
    Do not change the shared frontend or other models' symbol inventories.
    """
    result=[]
    for char in phones:
        if char in _JUNCO_SYMBOLS:
            result.append(char)
        elif (char.isspace() or unicodedata.category(char).startswith('P')
              or unicodedata.category(char) in ('Cc','Cf')):
            result.append(' ')
        else:
            raise ValueError('Junco received unsupported phonemes')
    return ' '.join(''.join(result).split())


class _BoundedEngine(Engine):
    cancel_check = None

    def _run(self, kind, *values):
        if self.cancel_check and self.cancel_check():raise _Cancelled()
        outputs=super()._run(kind,*values)
        if not all(np.isfinite(value).all() for value in outputs):
            raise ValueError('Junco returned nonfinite values')
        if kind==0:
            durations=np.ceil(np.exp(outputs[1][0,0]))
            if not np.isfinite(durations).all() or not 1<=durations.sum()<=4096:
                raise ValueError('Junco frame budget exceeded')
        if self.cancel_check and self.cancel_check():raise _Cancelled()
        return outputs


class JuncoEngine:
    sample_rate=24000

    def __init__(self,config_path,espeak_data_parent=None):
        path=Path(config_path).resolve()
        config=json.loads(path.read_text('utf8'))
        if config.get('pipeline')!='junco_onnx':raise ValueError('Invalid Junco profile')
        meta=(path.parent/config.get('model_config','junco.json')).resolve()
        if not meta.is_relative_to(path.parent):raise ValueError('Junco config escapes model folder')
        self.frontend=self.engine=None
        try:
            self.engine=_BoundedEngine(str(meta),threads=2)
            parent=Path(espeak_data_parent) if espeak_data_parent else None
            self.frontend=IPAFrontend(parent/'espeak.dll' if parent else None,parent,'en-us')
        except BaseException:
            self.close()
            raise

    def stream(self,text,cancel_check=None,speaker=None):
        if speaker not in (None,0):raise ValueError('Junco has only one speaker')
        if cancel_check and cancel_check():return
        phones=_supported_phones(self.frontend(text))
        # No spoken unit remains at this punctuation level. Complete without
        # asking the acoustic model to invent audio from blank/punctuation IDs.
        if not any(char.isalpha() for char in phones):return
        ids=to_ids(phones)
        if not 3<=len(ids)<=1200:raise ValueError('Junco token budget exceeded')
        self.engine.cancel_check=cancel_check
        try:
            mel,frames=self.engine.mel(ids)
            audio=self.engine.vocode(mel,frames)
            if cancel_check and cancel_check():return
            if not len(audio) or not np.isfinite(audio).all() or len(audio)>24000*90:
                raise ValueError('Junco returned invalid audio')
            yield (np.clip(audio,-1.,1.)*32767).astype('<i2').tobytes()
        except _Cancelled:
            return
        finally:
            self.engine.cancel_check=None

    def close(self):
        if self.frontend is not None:self.frontend.close()
        self.frontend=self.engine=None
