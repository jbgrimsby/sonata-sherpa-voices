"""Model-scoped Sorani text encoding,not a cardinal/identifier grammar.

Character/variant/digit facts from the pinned Revge/Darvan Shvan reference;
full provenance/notices are in vekol_profile and the installed NOTICE.
The reference importer/downloader/audio processing is never executed.
"""
import re
import unicodedata

IDENTITY='vekol-tts-ckb-edge'
REVISION='vekol-64037ebd-front-724942e9-sonata1'
VARIANTS={"ك":"ک","ھ":"ه","ہ":"ه","ۀ":"ە","ة":"ە","ى":"ی","ﻯ":"ی","ﺉ":"ئ","ٸ":"ئ","ؤ":"و","أ":"ا","إ":"ا","آ":"ا","ٱ":"ا","ڭ":"گ","‌":"","‍":"","ـ":"","“":"\"","”":"\"","’":"'","‘":"'","—":"-","–":"-","…":"."}
IDS={"_":0,"^":1,"$":2," ":3,"\n":4,"!":5,"\"":6,"-":7,".":8,":":9,"،":10,"؛":11,"؟":12,"ء":13,"ا":14,"ب":15,"ت":16,"ج":17,"ح":18,"خ":19,"د":20,"ر":21,"ز":22,"س":23,"ش":24,"ع":25,"غ":26,"ف":27,"ق":28,"ل":29,"م":30,"ن":31,"ه":32,"و":33,"ي":34,"ٔ":35,"پ":36,"چ":37,"ڕ":38,"ژ":39,"ڤ":40,"ک":41,"گ":42,"ڵ":43,"ۆ":44,"ی":45,"ێ":46,"ە":47}
DIGITS=('سفر','یەک','دوو','سێ','چوار','پێنج','شەش','حەوت','هەشت','نۆ')
RUN=re.compile('[0-9\u0660-\u0669\u06f0-\u06f9]+')


def selected(metadata,language,declared_language=None,speaker=None):
    return (isinstance(metadata,dict) and metadata.get('catalog_id')==IDENTITY and
        metadata.get('pipeline')=='vekol_onnx' and metadata.get('model_revision')==REVISION and
        metadata.get('engine')=='phoonnx' and metadata.get('sample_rate')==22050 and
        language=='ckb' and declared_language in (None,'ckb') and speaker in (None,0,'0'))


def prepare_digits(text,*,protected=False):
    if protected or not text:return text
    if not isinstance(text,str) or len(text)>16384:raise ValueError('Vekol text budget exceeded')
    # No attested model-local sign/fraction reading:leave those raw so the
    # encoder rejects the whole request rather than silently losing meaning.
    if re.search(r'[+−-]\s*\d|\d[.,]\d|\d\s*[%‰]',text):return text
    def word_edge(ch):return bool(ch and (ch.isalnum() or ch=='_' or unicodedata.category(ch).startswith('M')))
    def render(match):
        words=' '.join(DIGITS[unicodedata.decimal(ch)] for ch in match[0])
        before=text[match.start()-1] if match.start() else ''
        after=text[match.end()] if match.end()<len(text) else ''
        return (' ' if word_edge(before) else '')+words+(' ' if word_edge(after) else '')
    out=RUN.sub(render,text)
    if len(out)>16384:raise ValueError('Vekol prepared text budget exceeded')
    return out


def normalize(text):
    # One model newline token for ordinary platform line endings;no shared
    # tokenizer or JSON map rewrite,spell-out or Braille change.
    text=text.replace('\r\n','\n').replace('\r','\n')
    return unicodedata.normalize('NFD',''.join(VARIANTS.get(ch,ch) for ch in text))


def phoneme_ids(text):
    if not isinstance(text,str) or len(text)>16384 or '\0' in text:
        raise ValueError('Invalid Vekol text/budget')
    value=normalize(text)
    if any(ch not in IDS or ch in '_^$' for ch in value):
        raise ValueError('Vekol input contains unsupported or unowned content')
    if not value.strip():return value,[]
    ids=[1,0]
    for ch in value:ids.extend((IDS[ch],0))
    return value,ids+[2]


def repair_digit(packet,text,language,metadata,declared_language=None,speaker=None):
    # Only the already-owned exact unexpanded CharacterMode singleton. No
    # original parent inference,second dictionary pass or global capability.
    if (type(text) is not str or len(text)!=1 or RUN.fullmatch(text) is None or
            not selected(metadata,language,declared_language,speaker) or
            packet!=[(text,text,'unexpanded_digit')]):return packet
    return [(text,DIGITS[unicodedata.decimal(text)],'bundled_model_explicit_digit_value')]
