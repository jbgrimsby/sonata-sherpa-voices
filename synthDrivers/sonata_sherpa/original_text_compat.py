"""Active-driver original-text preparation;First remains the policy owner.

Capture real caller arguments before native spelling/symbol processing. Never
recover an original from a later scalar,index,frame,caret or string equality.
The issued string is a single-use capability,not trusted arbitrary attributes.
"""
from contextvars import ContextVar
from inspect import signature
import re
import sys
from threading import current_thread,main_thread
from types import FunctionType
import weakref
from speech.commands import SynthParamCommand

_NAMES={'၊':'ပုဒ်ကလေး','။':'ပုဒ်မ'}
_IDENTIFIER=re.compile(r'ID: *1000\Z',re.ASCII)


def first_controls():
    first=sys.modules.get('globalPlugins.speechEssentialsOrder')
    if first is None:return False
    check=getattr(first,'isEnabled',None)
    if not callable(check):return True # Unknown installed owner is not absence.
    try:return bool(check())
    except Exception:return True


def _clone(function,**changes):
    env=dict(function.__globals__);env.update(changes)
    result=FunctionType(function.__code__,env,function.__name__,function.__defaults__,function.__closure__)
    result.__kwdefaults__=function.__kwdefaults__
    return result


def _stock(function,name):
    return (isinstance(function,FunctionType)and function.__module__=='speech.speech'
        and function.__name__==name and not hasattr(function,'__wrapped__'))


class _Original(str):
    def __setattr__(self,name,value):
        if getattr(self,'_sealed',False):raise AttributeError('Original source witness is immutable')
        super().__setattr__(name,value)


class OriginalSourceCommand(SynthParamCommand):
    def __init__(self,unit=None):self.unit=unit;self.isDefault=unit is None


_instances=weakref.WeakSet()
_actions=weakref.WeakSet()


def _scrub_stale(speechSequence,**kwargs):
    # No driver/controller reference survives teardown. A metadata scrubber
    # remains for already-created native generators,as with the shared API.
    if type(speechSequence)is list and not any(p.enabled()for p in _instances):
        speechSequence[:]=[s for s in speechSequence if type(s)is not OriginalSourceCommand]


class Preparation:
    def __init__(self,bridge,speech,hook):
        self.bridge=weakref.ref(bridge);self.speech=speech;self.hooks=[];self.closed=False
        self.units=weakref.WeakValueDictionary();self.scope=ContextVar('sonataOriginalTextScope',default=None)
        self.action=getattr(speech,'pre_speech',None)
        if callable(getattr(self.action,'register',None)):
            if self.action not in _actions:self.action.register(_scrub_stale);_actions.add(self.action)
            self.action.register(self._before_speech)
        else:self.action=None
        _instances.add(self)
        try:
            owners=[speech];package=sys.modules.get('speech')
            if package is not None and package is not speech:owners.append(package)
            for owner in owners:
                for name,factory in (('getTextInfoSpeech',self._text_info),('spellTextInfo',self._spell_info),('getSpellingSpeech',self._spelling)):
                    if callable(getattr(owner,name,None)):self.hooks.append(hook(owner,name,factory))
            # SayAll holds an earlier function reference;scope it without changing
            # callbacks,cursors,lookahead or any system/device setting.
            allModule=sys.modules.get('speech.sayAll');handler=getattr(allModule,'SayAllHandler',None)
            if handler is not None and callable(getattr(handler,'_getTextInfoSpeech',None)):
                self.hooks.append(hook(handler,'_getTextInfoSpeech',self._text_info))
        except Exception:
            self.close()
            raise

    def enabled(self):
        bridge=self.bridge()
        return not self.closed and bridge is not None and bridge.enabled()and current_thread()is main_thread()

    def allowed(self,kind):
        if not self.enabled():return False
        if not first_controls():return True
        policy=sys.modules.get('globalPlugins.speechEssentialsOrder.numberProcessing')
        read=getattr(policy,'read_options',None);bridge=self.bridge()
        if not callable(read):return False
        try:
            options=read(bridge.driver().name)
            return (options.get('letterNames')is True if kind=='punctuation'else
                options.get('numbers')is True and options.get('digits')is False)
        except Exception:return False

    def _issue(self,text,kind,source):
        item=_Original(text);item.kind=kind;item.source=source
        item._sealed=True
        self.units[id(item)]=item
        return item

    def take(self,text):
        if type(text)is not _Original:return None
        owned=self.units.pop(id(text),None)is text
        return text if owned and self.allowed(text.kind)else None

    @staticmethod
    def plain(text):
        # A queued witness whose option/owner changed is ordinary text,not an
        # unknown dictionary owner and never a reason to skip native lookup.
        return str.__str__(text)if type(text)is _Original else text

    def _marked(self,text,kind,source):
        if self.action is None:return [self._issue(text,kind,source)]if not first_controls()else[text]
        unit=self._issue(text,kind,source)
        return [OriginalSourceCommand(unit),text,OriginalSourceCommand()]

    def _before_speech(self,speechSequence,**kwargs):
        if type(speechSequence)is not list:return
        result=[];unit=None
        for item in speechSequence:
            if type(item)is OriginalSourceCommand:
                candidate=item.unit
                unit=(candidate if type(candidate)is _Original and self.units.pop(id(candidate),None)is candidate else None)
                continue
            if type(item)is str and unit is not None:
                if self.allowed(unit.kind)and item==str.__str__(unit):
                    item=self._issue(item,unit.kind,unit.source)
                unit=None
            result.append(item)
        if len(result)!=len(speechSequence):speechSequence[:]=result

    def _source(self,info,unit):
        try:
            text=info.text
            if type(text)is str and 0<len(text)<=16384:return (text,unit)
        except Exception:pass
        return None

    def _text_info(self,native):
        try:sig=signature(native)
        except (TypeError,ValueError):return native
        def generate(*args,**kwargs):
            if not self.enabled()or 'info'not in sig.parameters:return (yield from native(*args,**kwargs))
            bound=sig.bind(*args,**kwargs);bound.apply_defaults()
            source=self._source(bound.arguments['info'],bound.arguments.get('unit'))
            iterator=iter(native(*args,**kwargs))
            try:
                while True:
                    token=self.scope.set(source)
                    try:sequence=next(iterator)
                    except StopIteration as end:return end.value
                    finally:self.scope.reset(token)
                    # Only a complete caller-owned field can acquire ID intent.
                    # Existing Hausa ID-label grammar is not applied to a later
                    # numeric child or reconstructed from separate strings.
                    if source and source[1]in ('line','word','readingChunk')and self.allowed('identifier'):
                        content=source[0].rstrip('\r\n')
                        complete=(content,source[0])
                        if _IDENTIFIER.fullmatch(content)and type(sequence)is list and sum(type(s)is str and s in complete for s in sequence)==1:
                            sequence=[piece for s in sequence for piece in(self._marked(s,'identifier',source[0])if type(s)is str and s in complete else[s])]
                    yield sequence
            finally:
                close=getattr(iterator,'close',None)
                if close is not None:close()
        return generate

    def _spell_info(self,native):
        try:sig=signature(native)
        except (TypeError,ValueError):return native
        def spell(*args,**kwargs):
            if not self.enabled()or 'info'not in sig.parameters:return native(*args,**kwargs)
            bound=sig.bind(*args,**kwargs);bound.apply_defaults()
            token=self.scope.set(self._source(bound.arguments['info'],'spelling'))
            try:return native(*args,**kwargs)
            finally:self.scope.reset(token)
        return spell

    def _spelling(self,native):
        try:sig=signature(native)
        except (TypeError,ValueError):return native
        def generate(*args,**kwargs):
            if 'text'not in sig.parameters or not self.allowed('punctuation'):
                return (yield from native(*args,**kwargs))
            bound=sig.bind(*args,**kwargs);bound.apply_defaults();text=bound.arguments['text']
            source=self.scope.get()
            if type(text)is not str or text not in _NAMES or(source is not None and source[0]!=text):
                return (yield from native(*args,**kwargs))
            observations=[]
            if first_controls():
                review=sys.modules.get('globalPlugins.speechEssentialsOrder.reviewSpelling')
                active=getattr(review,'_native',None);factory=getattr(review,'_Native',None)
                if active is None or not callable(factory)or active.get()is not None:
                    return (yield from native(*args,**kwargs))
                class Witness:
                    def observe_symbol(self,source,result,*,locale,native_override):
                        observations.append((locale,source,result,native_override))
                state=factory(Witness());token=active.set(state)
                try:sequence=list(native(*args,**kwargs))
                finally:active.reset(token)
                if state.invalid:return (yield from sequence)
            else:
                if not _stock(native,'getSpellingSpeech'):return (yield from native(*args,**kwargs))
                inside=native.__globals__.get('_getSpellingSpeechWithoutCharMode')
                if not _stock(inside,'_getSpellingSpeechWithoutCharMode'):return (yield from native(*args,**kwargs))
                cp=inside.__globals__['characterProcessing']
                class Symbols:
                    def __getattr__(self,name):return getattr(cp,name)
                    def processSpeechSymbol(self,locale,raw):
                        value=cp.processSpeechSymbol(locale,raw)
                        try:
                            processor=cp._localeSpeechSymbolProcessors.fetchLocaleData(locale)
                            entry=processor.userSymbols.symbols.get(raw)
                            override=entry is not None and entry.replacement is not None
                        except (AttributeError,KeyError,LookupError):override=True
                        observations.append((locale,raw,value,override));return value
                local=_clone(native,_getSpellingSpeechWithoutCharMode=_clone(inside,characterProcessing=Symbols()))
                sequence=list(local(*args,**kwargs))
            if (len(observations)==1 and isinstance(observations[0][0],str)and observations[0][0].replace('_','-').lower()in ('my','my-mm')
                    and observations[0][1:]==(text,text,False)
                    and [s for s in sequence if type(s)is str]==[text]):
                sequence=[piece for s in sequence for piece in(self._marked(s,'punctuation',text)if type(s)is str else[s])]
            yield from sequence
        return generate

    def supports(self,unit,locale):
        if not isinstance(locale,str):return False
        tag=locale.replace('_','-').lower()
        return ((unit.kind=='punctuation'and tag in ('my','my-mm'))or
            (unit.kind=='identifier'and tag in ('ha','ha-latn','ha-ng','ha-latn-ng','ha-ne','ha-latn-ne')))

    def prepare_dictionary(self,unit,locale,resolved,decision):
        """Actual same-pass result;no output-equality match inference."""
        if decision!='no-match':return resolved,False
        tag=locale.replace('_','-').lower()
        if unit.kind=='punctuation'and tag in ('my','my-mm')and resolved==str.__str__(unit):
            return _NAMES[unit.source],True
        if unit.kind=='identifier'and tag in ('ha','ha-latn','ha-ng','ha-latn-ng','ha-ne','ha-latn-ne'):
            from ._spokenWords import digit_words
            value=str.__str__(unit)
            body=value.rstrip('\r\n')
            if resolved==value and _IDENTIFIER.fullmatch(body):
                return body[:-4]+digit_words('1000','ha')+value[len(body):],True
        return resolved,False

    def close(self):
        if self.closed:return
        self.closed=True
        _instances.discard(self)
        if self.action is not None:self.action.unregister(self._before_speech)
        self.units.clear()
        for hook in reversed(self.hooks):hook.close()
        self.hooks.clear()
