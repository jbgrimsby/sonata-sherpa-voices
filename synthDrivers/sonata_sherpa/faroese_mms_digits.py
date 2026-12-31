"""Finite standalone digit delivery for one verified MMS character model.

Snar Rokning1c teacher guide HTML13(print10–11) identifies0/null;
HTML14(print12–13) attests neutral1..9,eitt/tvey/trý/fýra/fimm/seks/sjey/átta/níggju.
https://snar.fo/fileadmin/05_bokavising/Rokning/Rokning_1/1c/laerarabok/files/assets/basic-html/page13.html
https://snar.fo/fileadmin/05_bokavising/Rokning/Rokning_1/1c/laerarabok/files/assets/basic-html/page14.html
Lexical facts only,no book content/audio bundled. No cardinal grammar or alias.
"""
IDENTITY='vits-mms-fao-willwade'
REVISION='e0f0e278ec7270b7c9b7f621cdde82d6b46528ce'
DIGITS=('null','eitt','tvey','trý','fýra','fimm','seks','sjey','átta','níggju')

def language_ok(language):
    return isinstance(language,str) and language.replace('-','_').casefold() in ('fo','fo_latn')

def selected(metadata,language,declared_language=None):
    return (isinstance(metadata,dict) and metadata.get('catalog_id')==IDENTITY
        and metadata.get('engine')=='vits' and metadata.get('model_revision')==REVISION
        and metadata.get('model')=='model.onnx' and metadata.get('tokens')=='tokens.txt'
        and metadata.get('sample_rate')==16000 and language_ok(language)
        and (declared_language is None or language_ok(declared_language)))

def prepare(text,language,metadata,*,numbers=True,digits=True,declared_language=None,protected=False):
    """One whole received ASCII digit,not prose,IDs,series,signs or punctuation.

    Ordinary Numbers and explicit Digits choose the same neutral singleton
    name;neither option licenses a quantity grammar. Explicit veto stays raw.
    Surrounding native space padding is preserved,not manufactured semantics.
    """
    if (protected or not (numbers or digits) or type(text) is not str
        or not selected(metadata,language,declared_language)):
        return None
    raw=text.strip(' ')
    if len(raw)!=1 or raw not in '0123456789':return None
    start=len(text)-len(text.lstrip(' '))
    return text[:start]+DIGITS[ord(raw)-48]+text[start+1:]

def native_veto(prepared,metadata,language):
    """Only an already-owned,bound native review decision,never text equality.

    Caller passes entries returned by existing consume_dispatch after ownership
    and exact list-shape validation. No new hook,dictionary pass or protocol.
    Unobservable same-text stock rules cannot be distinguished from raw input.
    """
    if not selected(metadata,language):return False
    original=prepared.equivalent.original
    return any(unit.policy in ('native_label','native_silence') for unit in original.native_units)
