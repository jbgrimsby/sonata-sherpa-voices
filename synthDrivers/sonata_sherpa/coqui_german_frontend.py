"""Exact Thorsten eb1c5f19 frontend;no global Gruut/number/dictionary change.

Reference contract:CoquiTTS v0.7.0 multilingual_cleaners,Gruut wrapper and
TTSTokenizer. Algorithm independently implemented here;source bytes/ID parity
are recorded in coqui-public-reconciliation-20261222.json. Gruut2.2.3 itself
is MIT publisher code,loaded under a private package using import-only edits.
"""
import ast
import hashlib
import importlib.util
from pathlib import Path
import re
import sys
import tarfile
import tempfile
import threading

IDENTITY='phoonnx-coqui-de-thorsten'
REVISION='eb1c5f19dd15908f568b933274fb501c16b1476e'
MODEL_SHA='cb64519f21dd6bc7aa38a21b62bab863bea7b2c9bd42e3f0763994f4ed5623a9'
CONFIG_SHA='524114d42bcde24b6116c6d3c7edbdd795b8b3b2c9ac10b28b63fce8441b7c69'
NAMESPACE='_sonata_coqui_de_gruut223'
ARCHIVES={
    'code':dict(url='https://files.pythonhosted.org/packages/f8/8e/8b21ff551baf7b9c4e9c38e8d0be9c853a84bfd30881b1d3afa815379c3c/gruut-2.2.3.tar.gz',
        sha256='8d393d5e152c1aeae62798e3c8c4cbb8a528c32fd012640db5db31194cdac6f5',bytes=73533),
    'data':dict(url='https://files.pythonhosted.org/packages/32/86/28dc11eeb85aa9f27007afbdf982b6a7a6a5f5b8b371e0a01f71d4e9b4bb/gruut_lang_de-2.0.1.tar.gz',
        sha256='483ea98e094fcb5fe7191b6b8679cdf2fec85b3ec7f867a492d48fb0b7b415c0',bytes=18090711),
}
DATA_FILES={
    'VERSION':('fe840f52fb5578d3f77eb497115eb02c6036601c3a53e60df7995c7276baa77a',6),
    'g2p/model.crf':('99e4a7a955b882cc42700af54ad9577e5c0af87c78cc577b375d0a8416e46899',547164),
    'lexicon.db':('73e46ad9888e5fd9586bbf222ed5e5099d2102e627683b31099ba90513c29c39',36012032),
}
CODE_NAMES=('VERSION','__init__.py','const.py','g2p.py','lang.py','phonemize.py','pos.py','resources.py','text_processor.py','utils.py')
# Filled from deterministic import-only transformation of the pinned archive;
# required before any runtime import is allowed.
CODE_FILES={
    'VERSION':('4d66ce434c5ffb80f286227e918f77e14a9bc80e7bcc445353c02d484c33b699',6),
    '__init__.py':('f8ac713cfea47b5b8a2e17c0b4341bda1fa4f8b509af5117e84aa3c633f31ec6',2976),
    'const.py':('1031c8e4a3dfeaf149c2c1de33b38946b381b92da076b92a7eb6ebe1ea6a0497',24985),
    'g2p.py':('a6438c974d3dddd48b9b1a9596b7213f1410d9b26f98998b64784b4accd97c8c',13397),
    'lang.py':('82243d3cea892824bebca4e64a014ee5f1ccb87faba13414029577a5a979e690',30731),
    'phonemize.py':('64a975178f6d9dfc846c5045628a2c26cfc0afdda0b60892a66890b55599e502',3599),
    'pos.py':('71e2dc60056ced13e86ed444328f24837607e5b4167a2df2ca535ba22730dc2a',13148),
    'resources.py':('600ef4da2a1cca68622b0e69b709b54346dc9248865aca275ff03515fadb0550',381),
    'text_processor.py':('5cb3474d38a24649bf59d74d2885c049e1d328b2b4e0eb44622bc7ac6f2f1868',89488),
    'utils.py':('590d6ed8a4ae4c5b8bfe454ee0ed1f625ea92c629999cd1419dfb57395136808',10398),
}
_PUNCTUATION=re.compile(r'(\s*[;:,.!?¡¿—…"«»“”]+\s*)+')
# Complete observed OOV alphabet of the pinned278,480-row German lexicon
# after original stress/g handling. Original Coqui removes these AFTER blank
# insertion;no replacement ID,NFD alias or arbitrary unknown word is invented.
_ORIGINAL_OOV=frozenset(('\u032f','\u0361','\u0303','ã','õ'))


def digest(path):
    with Path(path).open('rb')as stream:return hashlib.file_digest(stream,'sha256').hexdigest()


def selected(profile):
    return profile.get('catalog_id',profile.get('id'))==IDENTITY and profile.get('model_revision')==REVISION


def import_only_source(raw,name):
    """No behavior edits:private relative imports and resource-package name."""
    text=raw.decode('utf8')
    if not name.endswith('.py'):return raw
    before=ast.parse(text)
    text=re.sub(r'(?m)^(\s*)from gruut\.',r'\1from .',text)
    if name=='resources.py':
        assert text.count('_PACKAGE = "gruut"')==1
        text=text.replace('_PACKAGE = "gruut"','_PACKAGE = __package__')
    after=ast.parse(text)
    # Restore the mechanical edits in the AST and prove all executable logic equal.
    for node in ast.walk(after):
        if isinstance(node,ast.ImportFrom)and node.level==1:
            node.module='gruut.'+node.module;node.level=0
        if (name=='resources.py'and isinstance(node,ast.Assign)
                and any(getattr(t,'id',None)=='_PACKAGE'for t in node.targets)):
            node.value=ast.Constant(value='gruut')
    assert ast.dump(before,include_attributes=False)==ast.dump(after,include_attributes=False)
    assert not any(isinstance(n,ast.ImportFrom)and n.module and n.module.startswith('gruut.')for n in ast.walk(ast.parse(text)))
    return text.encode('utf8')


def _member(archive,suffix,limit):
    matches=[m for m in archive.getmembers()if m.name.endswith('/'+suffix)]
    if len(matches)!=1 or not matches[0].isfile()or matches[0].issym()or matches[0].islnk():
        raise ValueError('German frontend archive member is not unique regular data')
    item=matches[0]
    if not 0<item.size<=limit:raise ValueError('German frontend member exceeds declared budget')
    with archive.extractfile(item)as stream:raw=stream.read(item.size+1)
    if len(raw)!=item.size:raise ValueError('German frontend archive member is truncated')
    return raw


def validate_offer(item):
    if not (selected(item)and item.get('lang')=='de'and item.get('phoneme_type')=='gruut'and item.get('alphabet')=='ipa'
            and item.get('model_sha256')==MODEL_SHA and item.get('model_config_sha256')==CONFIG_SHA):
        raise ValueError('Unqualified German catalog/frontend pair')


def install_resources(model_root,download,data_root=None):
    """Only exact publisher code/data,shared once under this acoustic model."""
    model_root=Path(model_root);target=model_root/'gruut-de-223'
    if data_root is not None:validate_data(data_root)
    if target.exists():
        validate_resources(target,data_root)
        return target
    with tempfile.TemporaryDirectory(prefix='.gruut-de-',dir=model_root)as job:
        job=Path(job);prepared=job/'prepared';prepared.mkdir()
        for kind,ref in ARCHIVES.items():
            if kind=='data'and data_root is not None:continue
            archive=job/(kind+'.tar.gz');download(ref['url'],archive,ref['sha256'])
            if archive.stat().st_size!=ref['bytes']or digest(archive)!=ref['sha256']:
                raise ValueError('German frontend archive identity mismatch')
            with tarfile.open(archive,'r:gz')as source:
                if kind=='data':
                    for name,(sha,size)in DATA_FILES.items():
                        raw=_member(source,'gruut_lang_de/'+name,size)
                        if len(raw)!=size or hashlib.sha256(raw).hexdigest()!=sha:raise ValueError('German language data identity mismatch')
                        out=prepared/'data'/name;out.parent.mkdir(parents=True,exist_ok=True);out.write_bytes(raw)
                else:
                    for name in CODE_NAMES:
                        raw=_member(source,'gruut/'+name,200000)
                        out=prepared/'code'/name;out.parent.mkdir(parents=True,exist_ok=True);out.write_bytes(import_only_source(raw,name))
                    (prepared/'GRUUT-LICENSE').write_bytes(_member(source,'LICENSE',20000))
        (prepared/'NOTICE.txt').write_text(
            'German frontend:gruut2.2.3 and gruut-lang-de2.0.1,Michael Hansen/rhasspy. Publisher declares MIT;original code license retained.\n'
            'https://pypi.org/project/gruut/2.2.3/\nhttps://pypi.org/project/gruut-lang-de/2.0.1/\n'
            'Only imports/resource namespace adapted;other bundled Gruut and user environment unchanged.\n'
            'Coqui v0.7.0 source tokenizer/cleaner contract verified separately;acoustic model Apache2notice remains with MODEL-CARD.md.\n',encoding='utf8')
        if CODE_FILES:validate_resources(prepared,data_root)
        prepared.rename(target)
    return target


def validate_data(root):
    root=Path(root)
    for name,(sha,size)in DATA_FILES.items():
        path=root/name
        if not path.is_file()or path.stat().st_size!=size or digest(path)!=sha:
            raise ValueError('German frontend installed data identity mismatch:'+name)


def validate_resources(root,data_root=None):
    root=Path(root);validate_data(data_root if data_root is not None else root/'data')
    if not CODE_FILES:raise ValueError('German frontend code identities have not been qualified')
    for name,(sha,size)in CODE_FILES.items():
        path=root/'code'/name
        if not path.is_file()or path.stat().st_size!=size or digest(path)!=sha:
            raise ValueError('German frontend installed resource identity mismatch:code/'+name)


def _processor(root,data_root=None):
    validate_resources(root,data_root)
    init=Path(root)/'code/__init__.py'
    package=sys.modules.get(NAMESPACE)
    if package is None:
        spec=importlib.util.spec_from_file_location(NAMESPACE,init,submodule_search_locations=[str(init.parent)])
        package=importlib.util.module_from_spec(spec);sys.modules[NAMESPACE]=package
        try:spec.loader.exec_module(package)
        except BaseException:
            for key in list(sys.modules):
                if key==NAMESPACE or key.startswith(NAMESPACE+'.'):sys.modules.pop(key,None)
            raise
    elif Path(package.__file__).resolve()!=init.resolve():
        raise ValueError('A different German frontend owner is already active')
    if package.__version__!='2.2.3':raise ValueError('German frontend version mismatch')
    return package.TextProcessor(default_lang='de-de',lang_dirs={'de-de':Path(data_root)if data_root is not None else Path(root)/'data'})


def clean(text):
    """Original multilingual_cleaners,no number/dictionary owner added."""
    text=text.lower().replace(';',',').replace('-',' ').replace(':',',')
    text=re.sub(r'[\<\>\(\)\[\]\"]+','',text)
    return re.sub(r'\s+',' ',text).strip()


class GermanPhonemizer:
    def __init__(self,root,data_root=None):
        from scriptconv.phonemizers.enums import Alphabet
        self.alphabet=Alphabet.IPA;self.normalizer=None
        # Package/resource verification occurs under the model-load owner.
        # Actual Gruut settings/SQLite connections belong to the calling worker,
        # as in upstream's thread-local sentences() convenience function.
        self._processor_class=type(_processor(root,data_root))
        self._data_root=Path(data_root)if data_root is not None else Path(root)/'data'
        self._local=threading.local()
    @property
    def processor(self):
        if not hasattr(self._local,'processor'):
            self._local.processor=self._processor_class(default_lang='de-de',lang_dirs={'de-de':self._data_root})
        return self._local.processor
    def _part(self,text):
        from gruut_ipa import IPA
        graph,root=self.processor(text,lang='de-de',detect_numbers=False,detect_dates=False,detect_times=False,detect_currency=False,
            verbalize_numbers=False,verbalize_dates=False,verbalize_times=False,verbalize_currency=False)
        words=[]
        for sentence in self.processor.sentences(graph,root):
            for word in sentence:
                if word.is_break:
                    if words:words[-1].append(word.text)
                    else:words.append([word.text])
                elif word.phonemes:
                    phones=''.join(IPA.without_stress(phone).replace('g','ɡ')for phone in word.phonemes)
                    if phones:words.append(list(phones))
                elif word.is_spoken and any(ch.isalpha()for ch in word.text):
                    raise ValueError('German frontend could not phonemize a spoken word')
        return ' '.join(''.join(word)for word in words)
    def phonemize_string(self,text,lang):
        if lang.replace('_','-').split('-')[0]!='de':raise ValueError('German frontend received another language')
        if any(ch.isdecimal()for ch in text):raise ValueError('German frontend requires the existing Sonata number owner before phonemization')
        text=clean(text)
        result=[];start=0
        for mark in _PUNCTUATION.finditer(text):
            if mark.start()>start:result.append(self._part(text[start:mark.start()]))
            result.append(mark[0]);start=mark.end()
        if start<len(text):result.append(self._part(text[start:]))
        return ''.join(result)
    def phonemize(self,text,lang):
        phones=self.phonemize_string(text,lang)
        return [list(phones)]if phones else[]
    def phonemize_lazy(self,text,lang):
        yield from self.phonemize(text,lang)


class GermanTokenizer:
    def __init__(self,original):self.original=original
    def __getattr__(self,name):return getattr(self.original,name)
    def tokenize(self,phones):
        if not isinstance(phones,(str,list,tuple))or any(not isinstance(c,str)or len(c)!=1 for c in phones):
            raise ValueError('German token input is not the qualified character-level phone stream')
        mapping=self.vocabulary.char2idx
        unknown=set(phones)-set(mapping)
        if not unknown<=_ORIGINAL_OOV:raise ValueError('Unqualified German frontend phone:'+repr(sorted(unknown)))
        # Original TTSTokenizer:blank insertion BEFORE original OOV handling.
        values=[self.vocabulary.blank]*(len(phones)*2+1);values[1::2]=list(phones)
        return [mapping[value]for value in values if value in mapping]


def configure(voice,profile,root):
    if not selected(profile):return None
    root=Path(root)
    if profile.get('language')!='de'or profile.get('phoneme_type')!='gruut'or profile.get('alphabet')!='ipa':
        raise ValueError('German model frontend declaration mismatch')
    for field,sha in (('model',MODEL_SHA),('model_config',CONFIG_SHA)):
        if digest(root/profile[field])!=sha:raise ValueError('German model/frontend identity mismatch')
    resources=root/profile['coqui_de_resources']
    voice.phonemizer=GermanPhonemizer(resources,root/profile['coqui_de_data'])
    voice.config.tokenizer=GermanTokenizer(voice.config.tokenizer)
    voice.config.noise_scale=0.667
    voice.config.noise_w_scale=1.0
    from functools import partial
    from coqui_work_bounds import text_chunks
    return partial(text_chunks,limit=64)
