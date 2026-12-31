"""Africa TTS's explicit trained-language and shared-model contracts.

Pure metadata only. No model, G2P, audio or NVDA imports on a settings path.
English and the rejected April-bank conversion are deliberately not exposed.
"""
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
DATA=json.loads((ROOT/'resources/africa_tts.json').read_text(encoding='utf8'))
LANGUAGES=DATA['languages']
PREFIX='africa-tts-'


def language(bundle):
    raw=str(bundle or '')
    if not raw.startswith(PREFIX):
        return None
    code=raw[len(PREFIX):]
    if code not in LANGUAGES:
        raise ValueError('Unsupported Africa TTS language')
    return code


def defaults(bundle):
    code=language(bundle)
    # Dec24 matched four-step short-word regressions:retain original solver
    # until qualified,not a stored override or a claim that requested4 ran.
    return {} if code is None else dict(temperature=.3,lsd_steps=1,eos_threshold=-4.,africa_language=code)


def bank_directory(root,code):
    if code not in LANGUAGES:
        raise ValueError('Unsupported Africa TTS bank language')
    return Path(root)/'languages'/code/'voices'


def targets(root,model,tokenizer):
    """Virtual per-language library roots, one real shared model directory."""
    for code,row in sorted(LANGUAGES.items(),key=lambda item:item[1]['name'].casefold()):
        yield dict(root=bank_directory(root,code).parent,models_dir=Path(model),
            tokenizer=Path(tokenizer),bundle=PREFIX+code,language=row['language'],
            language_name=row['name'],name='Africa TTS Big Fast')


def profile(config,code):
    row=LANGUAGES[code]
    return dict(config,pocket_family='africa',africa_language=code,
        pocket_bundle=PREFIX+code,language=row['language'],languages=row['aliases'],
        display_language=row['name'],voice_bank_dir=f'languages/{code}/voices',
        quality='Big Fast',speakers={'0':'Starter'},
        voice_banks={'0':f'languages/{code}/voices/Starter.npy'},default_speaker=0)
