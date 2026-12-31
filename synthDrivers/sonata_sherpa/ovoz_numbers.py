"""Ovoz-only finite decimal/percent preparation at Sonata's owned boundary.

Reuses Sonata's composite tokenizer, exact positive Uzbek cardinals/digits and
unary-sign context. The pinned Ovoz frontend supplies butun/oʻndan/yuzdan/
mingdan/foiz; minus is already sourced in tt-uz-ordinary-negative-facts.json.
No resource/date/time/phone grammar, raw dictionary recovery or second pass.
"""
import re
import unicodedata
from . import _spokenWords as words
from ._spokenWords.ordinary_signs import unary_context

REVISION='ovoz-6db443b3-sonata1'


def selected(metadata, language):
    return (metadata.get('pipeline')=='ovoz_onnx' and
            metadata.get('catalog_id')=='ovoz-tts-v1-uz' and
            metadata.get('model_revision')==REVISION and
            words.locale_code(language)=='uz')


def render(raw, language):
    match=re.fullmatch(r'(?P<sign>[-−]?)(?P<whole>0|[1-9][0-9]{0,11})(?:[.,](?P<fraction>[0-9]{1,3}))?',raw)
    if not match:
        return None
    sign,whole,fraction=match['sign'],match['whole'],match['fraction']
    # Never lose a written negative zero or reinterpret padded identifiers.
    if sign and not any(c in '123456789' for c in whole+(fraction or '')):
        return None
    out=words.cardinal(int(whole),language)
    if fraction is not None:
        denominator={1:'oʻn',2:'yuz',3:'ming'}[len(fraction)]
        out+=' butun '+denominator+'dan '+words.cardinal(int(fraction),language)
    return ('minus ' if sign else '')+out


def prepare(text, language, *, protected=False):
    if protected or words.locale_code(language)!='uz' or not words.capability(language)['numbers']:
        return text
    if not isinstance(text,str) or len(text)>words.MAX_TEXT:
        return text
    # Length-preserving digit/sign view: original offsets and protected groups
    # remain authoritative. This never rewrites the user's input or Braille.
    view=words.english.decimal_projection(text).replace('−','-')
    edits=[]
    for count,match in enumerate(words.english.TOKEN.finditer(view)):
        if count>=words.MAX_MATCHES:
            break
        kind=match.lastgroup
        if kind not in ('number','percent'):
            continue
        start,end=match.span();raw=match[0]
        if kind=='number' and not any(c in raw for c in '.,'):
            continue  # Existing scalar/digit owner remains unchanged.
        before=text[start-1] if start else ''
        after=text[end] if end<len(text) else ''
        edge=lambda c:bool(c and (c.isalnum() or c=='_' or unicodedata.category(c).startswith('M')))
        if (edge(before) or before in ('/','\\','.') or edge(after) or after in ('/','\\')):
            continue
        if after=='.' and end+1<len(text) and not text[end+1].isspace():
            continue
        # A labelled identifier is not an ordinary quantity,even if it happens
        # to be followed by a percent glyph. Leave it to the existing fallback.
        if re.search(r'(?i)(?:^|\s)ID\s*[:#=]\s*$',text[:start]):
            continue
        value=raw[:-1].rstrip() if kind=='percent' else raw
        if value.startswith('-') and not unary_context(text,start,end):
            continue
        spoken=render(value,language)
        if spoken is None:
            continue
        if kind=='percent':
            spoken+=' foiz'
        edits.append((start,end,spoken))
    for start,end,spoken in reversed(edits):
        text=text[:start]+spoken+text[end:]
    return text
