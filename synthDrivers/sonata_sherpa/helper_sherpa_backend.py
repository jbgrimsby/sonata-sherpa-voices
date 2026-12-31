# coding: utf-8
# This module is loaded only by the external Sonata speech helper.
import asyncio, ctypes, json, os, threading, wave
from collections import OrderedDict
from concurrent.futures import Future
from types import SimpleNamespace
from pathlib import Path

SONATA_GRPC_SERVER_PORT = 0
SHERPA_API_VERSION='1.13.4'
_lock=threading.RLock(); _dll=None; _dll_dir_handle=None; _tts=None; _voice_id=None; _active_config_path=None; _voice_info=None; _active_engine='vits'; _generation_steps=0; _pocket_refs={}
_opts=SimpleNamespace(speaker=0,length_scale=1.0,noise_scale=.667,noise_w=.8)
_retention_count=0; _warm_models=OrderedDict()

def _capture_active():
 return (_tts,_voice_id,_active_config_path,_voice_info,_active_engine,_generation_steps,_pocket_refs,SimpleNamespace(**vars(_opts)))
def _restore_active(state):
 global _tts,_voice_id,_active_config_path,_voice_info,_active_engine,_generation_steps,_pocket_refs,_opts
 (_tts,_voice_id,_active_config_path,_voice_info,_active_engine,_generation_steps,_pocket_refs,_opts)=state
def set_retention(count):
 global _retention_count
 _retention_count=max(0,int(count))
 while len(_warm_models)>_retention_count:
  _key,state=_warm_models.popitem(last=False)
  if state[0] and _dll:_dll.SherpaOnnxDestroyOfflineTts(state[0])
def clear_warm_models():
 while _warm_models:
  _key,state=_warm_models.popitem(last=False)
  if state[0] and _dll:_dll.SherpaOnnxDestroyOfflineTts(state[0])
def deactivate_voice(retain):
 global _tts,_voice_id,_active_config_path,_voice_info,_active_engine,_generation_steps,_pocket_refs,_opts
 if not _tts:return
 state=_capture_active(); key=_active_config_path
 if retain and key:
  old=_warm_models.pop(key,None)
  if old and old[0] and _dll:_dll.SherpaOnnxDestroyOfflineTts(old[0])
  _warm_models[key]=state
 else:
  _dll.SherpaOnnxDestroyOfflineTts(_tts)
 _tts=None; _voice_id=None; _active_config_path=None; _voice_info=None; _active_engine='vits'; _generation_steps=0; _pocket_refs={}; _opts=SimpleNamespace(speaker=0,length_scale=1.0,noise_scale=.667,noise_w=.8)
 set_retention(_retention_count)
def drop_voice(config_path):
 global _tts
 key=os.path.normcase(os.path.abspath(os.fspath(config_path)))
 if _active_config_path==key:
  deactivate_voice(False)
 state=_warm_models.pop(key,None)
 if state and state[0] and _dll:_dll.SherpaOnnxDestroyOfflineTts(state[0])
class Vits(ctypes.Structure):
 _fields_=[('model',ctypes.c_char_p),('lexicon',ctypes.c_char_p),('tokens',ctypes.c_char_p),('data_dir',ctypes.c_char_p),('noise_scale',ctypes.c_float),('noise_scale_w',ctypes.c_float),('length_scale',ctypes.c_float),('dict_dir',ctypes.c_char_p)]
class Matcha(ctypes.Structure):
 _fields_=[('acoustic_model',ctypes.c_char_p),('vocoder',ctypes.c_char_p),('lexicon',ctypes.c_char_p),('tokens',ctypes.c_char_p),('data_dir',ctypes.c_char_p),('noise_scale',ctypes.c_float),('length_scale',ctypes.c_float),('dict_dir',ctypes.c_char_p)]
class Kokoro(ctypes.Structure):
 _fields_=[('model',ctypes.c_char_p),('voices',ctypes.c_char_p),('tokens',ctypes.c_char_p),('data_dir',ctypes.c_char_p),('length_scale',ctypes.c_float),('dict_dir',ctypes.c_char_p),('lexicon',ctypes.c_char_p),('lang',ctypes.c_char_p)]
class Kitten(ctypes.Structure):
 _fields_=[('model',ctypes.c_char_p),('voices',ctypes.c_char_p),('tokens',ctypes.c_char_p),('data_dir',ctypes.c_char_p),('length_scale',ctypes.c_float)]
class Zipvoice(ctypes.Structure):
 _fields_=[('tokens',ctypes.c_char_p),('encoder',ctypes.c_char_p),('decoder',ctypes.c_char_p),('vocoder',ctypes.c_char_p),('data_dir',ctypes.c_char_p),('lexicon',ctypes.c_char_p),('feat_scale',ctypes.c_float),('t_shift',ctypes.c_float),('target_rms',ctypes.c_float),('guidance_scale',ctypes.c_float)]
class Pocket(ctypes.Structure):
 _fields_=[('lm_flow',ctypes.c_char_p),('lm_main',ctypes.c_char_p),('encoder',ctypes.c_char_p),('decoder',ctypes.c_char_p),('text_conditioner',ctypes.c_char_p),('vocab_json',ctypes.c_char_p),('token_scores_json',ctypes.c_char_p),('voice_embedding_cache_capacity',ctypes.c_int32)]
class Supertonic(ctypes.Structure):
 _fields_=[('duration_predictor',ctypes.c_char_p),('text_encoder',ctypes.c_char_p),('vector_estimator',ctypes.c_char_p),('vocoder',ctypes.c_char_p),('tts_json',ctypes.c_char_p),('unicode_indexer',ctypes.c_char_p),('voice_style',ctypes.c_char_p)]
class Model(ctypes.Structure):
 _fields_=[('vits',Vits),('num_threads',ctypes.c_int32),('debug',ctypes.c_int32),('provider',ctypes.c_char_p),('matcha',Matcha),('kokoro',Kokoro),('kitten',Kitten),('zipvoice',Zipvoice),('pocket',Pocket),('supertonic',Supertonic)]
class Config(ctypes.Structure):
 _fields_=[('model',Model),('rule_fsts',ctypes.c_char_p),('max_num_sentences',ctypes.c_int32),('rule_fars',ctypes.c_char_p),('silence_scale',ctypes.c_float)]
class Audio(ctypes.Structure):
 _fields_=[('samples',ctypes.POINTER(ctypes.c_float)),('n',ctypes.c_int32),('sample_rate',ctypes.c_int32)]
class GenerationConfig(ctypes.Structure):
 _fields_=[('silence_scale',ctypes.c_float),('speed',ctypes.c_float),('sid',ctypes.c_int32),('reference_audio',ctypes.POINTER(ctypes.c_float)),('reference_audio_len',ctypes.c_int32),('reference_sample_rate',ctypes.c_int32),('reference_text',ctypes.c_char_p),('num_steps',ctypes.c_int32),('extra',ctypes.c_char_p)]
TtsCallback=ctypes.CFUNCTYPE(ctypes.c_int32,ctypes.POINTER(ctypes.c_float),ctypes.c_int32,ctypes.c_float,ctypes.c_void_p)
def _future(v=None,exc=None):
 f=Future(); f.set_exception(exc) if exc else f.set_result(v); return f
def _b(p): return os.fspath(p).encode('utf-8') if p else None
def initialize():
 try: _ensure_loaded(); return _future(True)
 except Exception as e: return _future(exc=e)
def check_grpc_server(timeout=15):
 try:
  _ensure_loaded()
  return _future('sherpa-onnx '+_dll.SherpaOnnxGetVersionStr().decode('ascii')+' with Inflect runtime support')
 except Exception as e:return _future(exc=e)
def terminate():
 global _tts
 if _tts and _dll: deactivate_voice(False)
 clear_warm_models()
def _ensure_loaded():
 global _dll,_dll_dir_handle
 if _dll:return
 base=Path(__file__).resolve().parent
 # Keep this handle alive for the helper's lifetime.  Closing or dropping it
 # removes the directory from Windows' dependent-DLL search path.
 _dll_dir_handle=os.add_dll_directory(os.fspath(base/'engine'))
 _dll=ctypes.CDLL(os.fspath(base/'engine'/'sherpa-onnx-c-api.dll'))
 _dll.SherpaOnnxGetVersionStr.argtypes=[]; _dll.SherpaOnnxGetVersionStr.restype=ctypes.c_char_p
 actual_version=_dll.SherpaOnnxGetVersionStr().decode('ascii')
 if actual_version!=SHERPA_API_VERSION:
  _dll=None
  raise RuntimeError('Unsupported sherpa-onnx C API version '+actual_version+'; expected '+SHERPA_API_VERSION)
 _dll.SherpaOnnxCreateOfflineTts.argtypes=[ctypes.POINTER(Config)]; _dll.SherpaOnnxCreateOfflineTts.restype=ctypes.c_void_p
 _dll.SherpaOnnxDestroyOfflineTts.argtypes=[ctypes.c_void_p]
 _dll.SherpaOnnxOfflineTtsGenerate.argtypes=[ctypes.c_void_p,ctypes.c_char_p,ctypes.c_int32,ctypes.c_float]; _dll.SherpaOnnxOfflineTtsGenerate.restype=ctypes.POINTER(Audio)
 _dll.SherpaOnnxOfflineTtsGenerateWithConfig.argtypes=[ctypes.c_void_p,ctypes.c_char_p,ctypes.POINTER(GenerationConfig),TtsCallback,ctypes.c_void_p]; _dll.SherpaOnnxOfflineTtsGenerateWithConfig.restype=ctypes.POINTER(Audio)
 _dll.SherpaOnnxDestroyOfflineTtsGeneratedAudio.argtypes=[ctypes.POINTER(Audio)]
 _dll.SherpaOnnxOfflineTtsSampleRate.argtypes=[ctypes.c_void_p]; _dll.SherpaOnnxOfflineTtsSampleRate.restype=ctypes.c_int32
def _pick(root,name,pattern=None):
 p=root/name if name else None
 if p and p.exists(): return p
 if pattern:
  found=list(root.glob(pattern)); return found[0] if found else None
 return p
def _read_reference_wav(path):
 with wave.open(os.fspath(path),'rb') as w:
  channels=w.getnchannels(); width=w.getsampwidth(); rate=w.getframerate(); frames=w.readframes(w.getnframes())
 if width not in (1,2,3,4): raise RuntimeError('Unsupported PocketTTS reference WAV sample width')
 values=[]; step=width*channels
 for pos in range(0,len(frames)-step+1,step):
  total=0.0
  for ch in range(channels):
   b=frames[pos+ch*width:pos+(ch+1)*width]
   if width==1: value=(b[0]-128)/128.0
   elif width==2: value=int.from_bytes(b,'little',signed=True)/32768.0
   elif width==3:
    raw=int.from_bytes(b+(b'\xff' if b[-1]&0x80 else b'\x00'),'little',signed=True); value=raw/8388608.0
   else: value=int.from_bytes(b,'little',signed=True)/2147483648.0
   total+=value
  values.append(total/channels)
 arr=(ctypes.c_float*len(values))(*values)
 return arr,len(values),rate

def load_voice(config_path):
 global _tts,_voice_id,_active_config_path,_voice_info,_active_engine,_generation_steps,_pocket_refs
 try:
  _ensure_loaded(); cfgdata=json.loads(Path(config_path).read_text(encoding='utf-8')); root=Path(config_path).parent
  normalized=os.path.normcase(os.path.abspath(os.fspath(config_path)))
  cached=_warm_models.pop(normalized,None)
  if cached is not None:
   if _tts and _active_config_path:
    if _retention_count:_warm_models[_active_config_path]=_capture_active()
    else:_dll.SherpaOnnxDestroyOfflineTts(_tts)
   _restore_active(cached); set_retention(_retention_count)
   return _future(_voice_info)
  if _tts:
   if _retention_count and _active_config_path:
    _warm_models[_active_config_path]=_capture_active(); _tts=None
   else:_dll.SherpaOnnxDestroyOfflineTts(_tts); _tts=None
  # Keep inference from starving NVDA and audio playback on older CPUs.  This
  # is the established screen-reader policy for every Sherpa model; model
  # families must not silently scale the native worker count with CPU cores.
  m=Model(); m.num_threads=2; m.debug=0; m.provider=b'cpu'
  engine=cfgdata.get('engine','vits')
  if engine=='kokoro':
   from sonata_kokoro11_speakers import repair_profile
   cfgdata=repair_profile(cfgdata,root)
   model=_pick(root,cfgdata.get('model'), '*.onnx'); voices=_pick(root,cfgdata.get('voices','voices.bin'))
   # Sherpa's Kokoro frontend requires its language selector independently of
   # the NVDA language metadata.  Omitting it bypasses the intended lexicon for
   # some words and can emit unsupported fallback phonemes (for example U+025A).
   kokoro_lang=str(cfgdata.get('lang') or cfgdata.get('language') or 'en').replace('_','-').split('-',1)[0].casefold()
   lex=cfgdata.get('lexicon',['lexicon-us-en.txt','lexicon-zh.txt'])
   # The Chinese lexicon contains tokens specific to that frontend.  Loading it
   # for every language produces irrelevant unknown-token warnings and can alter
   # non-Chinese pronunciation.  Chinese keeps both lexicons for code-switching.
   if kokoro_lang!='zh': lex=[x for x in lex if Path(x).name.casefold()!='lexicon-zh.txt']
   lex=','.join(str(root/x) for x in lex if (root/x).exists())
   m.kokoro=Kokoro(_b(model),_b(voices),_b(_pick(root,cfgdata.get('tokens','tokens.txt'))),_b(_pick(root,cfgdata.get('data_dir','espeak-ng-data'))),ctypes.c_float(_opts.length_scale),_b(_pick(root,cfgdata.get('dict_dir'))),_b(lex),_b(kokoro_lang))
  elif engine=='kitten':
   model=_pick(root,cfgdata.get('model'), '*.onnx'); voices=_pick(root,cfgdata.get('voices','voices.bin'))
   m.kitten=Kitten(_b(model),_b(voices),_b(_pick(root,cfgdata.get('tokens','tokens.txt'))),_b(_pick(root,cfgdata.get('data_dir','espeak-ng-data'))),ctypes.c_float(_opts.length_scale))
  elif engine=='pocket':
   required={
    'lm_flow':cfgdata.get('lm_flow','lm_flow.int8.onnx'),
    'lm_main':cfgdata.get('lm_main','lm_main.int8.onnx'),
    'encoder':cfgdata.get('encoder','encoder.onnx'),
    'decoder':cfgdata.get('decoder','decoder.int8.onnx'),
    'text_conditioner':cfgdata.get('text_conditioner','text_conditioner.onnx'),
    'vocab_json':cfgdata.get('vocab_json','vocab.json'),
    'token_scores_json':cfgdata.get('token_scores_json','token_scores.json'),
   }
   files={k:_pick(root,v) for k,v in required.items()}
   missing=[k for k,v in files.items() if not v or not v.exists()]
   if missing: raise RuntimeError('PocketTTS files are missing: '+', '.join(missing))
   m.pocket=Pocket(_b(files['lm_flow']),_b(files['lm_main']),_b(files['encoder']),_b(files['decoder']),_b(files['text_conditioner']),_b(files['vocab_json']),_b(files['token_scores_json']),int(cfgdata.get('voice_embedding_cache_capacity',50)))
   _pocket_refs={}
   for i,ref in enumerate(cfgdata.get('reference_voices',[])):
    rp=_pick(root,ref.get('file'))
    if not rp or not rp.exists(): raise RuntimeError('PocketTTS reference voice is missing: '+str(ref.get('file')))
    _pocket_refs[i]=_read_reference_wav(rp)
   if not _pocket_refs: raise RuntimeError('PocketTTS has no reference voices')
  elif engine=='supertonic':
   required={
    'duration_predictor':cfgdata.get('duration_predictor','duration_predictor.int8.onnx'),
    'text_encoder':cfgdata.get('text_encoder','text_encoder.int8.onnx'),
    'vector_estimator':cfgdata.get('vector_estimator','vector_estimator.int8.onnx'),
    'vocoder':cfgdata.get('vocoder','vocoder.int8.onnx'),
    'tts_json':cfgdata.get('tts_json','tts.json'),
    'unicode_indexer':cfgdata.get('unicode_indexer','unicode_indexer.bin'),
    'voice_style':cfgdata.get('voice_style','voice.bin'),
   }
   files={k:_pick(root,v) for k,v in required.items()}
   missing=[k for k,v in files.items() if not v or not v.exists()]
   if missing: raise RuntimeError('Supertonic files are missing: '+', '.join(missing))
   m.supertonic=Supertonic(_b(files['duration_predictor']),_b(files['text_encoder']),_b(files['vector_estimator']),_b(files['vocoder']),_b(files['tts_json']),_b(files['unicode_indexer']),_b(files['voice_style']))
  elif engine=='matcha':
   acoustic=_pick(root,cfgdata.get('acoustic_model','model-steps-3.onnx'))
   vocoder=_pick(root,cfgdata.get('vocoder','vocos-22khz-univ.onnx'))
   if not acoustic or not acoustic.exists(): raise RuntimeError('Matcha acoustic model is missing')
   if not vocoder or not vocoder.exists(): raise RuntimeError('Matcha vocoder is missing')
   m.matcha=Matcha(
    _b(acoustic),
    _b(vocoder),
    _b(_pick(root,cfgdata.get('lexicon'))),
    _b(_pick(root,cfgdata.get('tokens','tokens.txt'))),
    _b(_pick(root,cfgdata.get('data_dir'))),
    ctypes.c_float(_opts.noise_scale),
    ctypes.c_float(_opts.length_scale),
    _b(_pick(root,cfgdata.get('dict_dir'))),
   )
  else:
   rules=[]
   for x in cfgdata.get('rule_fsts',[]):
    if (root/x).exists(): rules.append(str(root/x))
   m.vits=Vits(_b(_pick(root,cfgdata.get('model'),'*.onnx')),_b(_pick(root,cfgdata.get('lexicon','lexicon.txt'))),_b(_pick(root,cfgdata.get('tokens','tokens.txt'))),_b(_pick(root,cfgdata.get('data_dir'))),ctypes.c_float(_opts.noise_scale),ctypes.c_float(_opts.noise_w),ctypes.c_float(_opts.length_scale),_b(_pick(root,cfgdata.get('dict_dir'))))
  if engine!='pocket': _pocket_refs={}
  c=Config(); c.model=m; c.max_num_sentences=1; c.silence_scale=0.0
  rules=[str(root/x) for x in cfgdata.get('rule_fsts',[]) if (root/x).exists()]; c.rule_fsts=_b(','.join(rules)) if rules else None
  fars=[str(root/x) for x in cfgdata.get('rule_fars',[]) if (root/x).exists()]; c.rule_fars=_b(','.join(fars)) if fars else None
  _tts=_dll.SherpaOnnxCreateOfflineTts(ctypes.byref(c))
  if not _tts: raise RuntimeError('sherpa-onnx could not load '+cfgdata.get('name',root.name))
  _voice_id=cfgdata.get('id',root.name); _active_config_path=normalized; _active_engine=engine; _generation_steps=5 if engine=='supertonic' else int(cfgdata.get('num_steps',0)); smap={int(k):v for k,v in cfgdata.get('speakers',{}).items()}; _opts.speaker=int(cfgdata.get('default_speaker',0)); set_retention(_retention_count)
  _voice_info=SimpleNamespace(voice_id=_voice_id,supports_streaming_output=False,synth_options=SimpleNamespace(length_scale=1.0,noise_scale=.667,noise_w=.8,speaker=_opts.speaker),audio=SimpleNamespace(sample_rate=_dll.SherpaOnnxOfflineTtsSampleRate(_tts)),speakers=smap)
  return _future(_voice_info)
 except Exception as e:return _future(exc=e)

def ensure_voice(config_path):
 """Make config_path the active sherpa model and return its metadata.

 The compatibility helper owns one native OfflineTts instance. Sonata voice
 objects therefore cannot treat a previously loaded model as permanently
 active. Reload only when the selected model differs from the native instance.
 """
 normalized=os.path.normcase(os.path.abspath(os.fspath(config_path)))
 if _tts is not None and _active_config_path==normalized and _voice_info is not None:
  return _future(_voice_info)
 return load_voice(config_path)

def is_active(config_path):
 normalized=os.path.normcase(os.path.abspath(os.fspath(config_path)))
 return _tts is not None and _active_config_path==normalized

def get_synth_options(voice_id): return _future(_opts)
def set_synth_options(voice_id,speaker=None,length_scale=None,noise_scale=None,noise_w=None):
 global _voice_info
 for k,v in [('speaker',speaker),('length_scale',length_scale),('noise_scale',noise_scale),('noise_w',noise_w)]:
  if v is not None:
   setattr(_opts,k,v)
 # Keep cached metadata synchronized with the live helper state. Otherwise a
 # later Voice.load() reuses the original default speaker and silently undoes
 # the user's selection after profile/synth reactivation.
 if _voice_info is not None:
  _voice_info.synth_options.speaker=int(_opts.speaker)
  _voice_info.synth_options.length_scale=_opts.length_scale
  _voice_info.synth_options.noise_scale=_opts.noise_scale
  _voice_info.synth_options.noise_w=_opts.noise_w
 return _future(_opts)
async def speak(voice_id,text,rate=None,volume=None,pitch=None,appended_silence_ms=None,streaming=False,cancel_event=None,parameters=None):
 if not text.strip():return
 # NVDA midpoint is neutral for both controls.
 # Rate: 0 -> 0.5x, 50 -> 1.0x, 100 -> 2.0x.
 r=max(0.0,min(100.0,float(rate if rate is not None else 50)))
 rate_factor=(0.5 + r/100.0) if r <= 50.0 else (1.0 + (r-50.0)/50.0)
 # Match Sonata's traditional pitch range: 0 -> 0.5x, 50 -> 1.0x, 100 -> 1.5x.
 p=max(0.0,min(100.0,float(pitch if pitch is not None else 50)))
 pitch_factor=0.5 + p/100.0
 # Resampling changes pitch and duration together. Ask sherpa for the inverse
 # duration change first so the requested speaking rate remains independent.
 if abs(rate_factor-1.0)<0.001 and abs(pitch_factor-1.0)<0.001:
  synth_speed=1.0
 else:
  synth_speed=max(0.25,min(4.0,rate_factor/pitch_factor))
 loop=asyncio.get_running_loop()
 audio_queue=asyncio.Queue()
 # The model host supplies its cancellation event so NVDA's cancel command
 # reaches the native sherpa callback immediately. Do not mark an externally
 # owned event cancelled merely because one text chunk completed.
 owns_cancel_event=cancel_event is None
 cancel_event=cancel_event or threading.Event()
 finished=object()
 error=[]

 def enqueue_audio(pcm):
  audio_queue.put_nowait(pcm)

 def finish_stream():
  audio_queue.put_nowait(finished)

 def run_generation():
  try:
   _synth_stream(text,synth_speed,volume,pitch_factor,cancel_event,loop,enqueue_audio,parameters)
  except Exception as e:
   error.append(e)
  finally:
   loop.call_soon_threadsafe(finish_stream)

 worker=loop.run_in_executor(None,run_generation)
 try:
  while True:
   item=await audio_queue.get()
   if item is finished:break
   if item:yield SimpleNamespace(wav_samples=item)
  await worker
  if error:raise error[0]
  silence_ms=max(0,int(appended_silence_ms or 0))
  if silence_ms and not cancel_event.is_set() and _voice_info is not None:
   sample_rate=int(_voice_info.audio.sample_rate)
   yield SimpleNamespace(wav_samples=bytes(int(sample_rate*silence_ms/1000.0)*2))
 finally:
  if owns_cancel_event:cancel_event.set()

def _resample_pitch(pcm,pitch_factor):
 if abs(pitch_factor-1.0)<0.001 or len(pcm)<4:return pcm
 import numpy as np
 src=np.frombuffer(pcm,dtype='<i2')
 if not src.size:return pcm
 out_len=max(1,int(src.size/pitch_factor))
 positions=np.arange(out_len,dtype=np.float64)*pitch_factor
 out=np.interp(positions,np.arange(src.size,dtype=np.float64),src)
 return out.astype('<i2').tobytes()

def _clean_engine_tail(pcm):
 if not pcm:return pcm
 import numpy as np
 samples=np.frombuffer(pcm,dtype='<i2')
 if not samples.size:return pcm
 if _active_engine=='supertonic':
  # Supertonic emits roughly half a second of near-silence after every
  # inference call, including mechanical chunks. Remove only the confirmed
  # sub--55 dBFS tail; the requested punctuation pause is appended separately.
  from audio_edges import trim_quiet_tail
  return trim_quiet_tail(pcm,44100)
 elif _active_engine=='kitten':
  # Kitten ends on a non-zero noisy waveform rather than settling to zero.
  # A short terminal fade removes the hiss/click without changing its timing.
  samples=samples.copy()
  sample_rate=int(_voice_info.audio.sample_rate) if _voice_info is not None else 24000
  fade=min(samples.size,max(1,int(sample_rate*0.03)))
  samples[-fade:]=(
   samples[-fade:].astype(np.float64)
   * np.linspace(1.0,0.0,fade,endpoint=True)
  ).astype('<i2')
  return samples.tobytes()
 return pcm

def _generation_config(speed,parameters=None):
 cfg=GenerationConfig()
 cfg.silence_scale=0.0
 cfg.speed=ctypes.c_float(speed)
 cfg.sid=int(_opts.speaker)
 if _active_engine=='pocket':
  ref=_pocket_refs.get(int(_opts.speaker)) or _pocket_refs.get(0)
  if not ref:raise RuntimeError('PocketTTS reference voice is unavailable')
  samples,n,sr=ref
  cfg.sid=0
  cfg.reference_audio=ctypes.cast(samples,ctypes.POINTER(ctypes.c_float))
  cfg.reference_audio_len=n
  cfg.reference_sample_rate=sr
  cfg.reference_text=None
  cfg.num_steps=1
  cfg.extra=b'{"max_reference_audio_len":10.0,"seed":42}'
 elif _active_engine=='supertonic':
  cfg.num_steps=int(_generation_steps or 8)
  language=str((parameters or {}).get('lang') or 'en').replace('_','-').split('-',1)[0].casefold()
  cfg.extra=json.dumps({'lang':language}).encode('utf-8')
 return cfg

def prepare_japanese_request(text):
 from sonata_kokoro_japanese import PROFILE, prepare_text
 if _active_engine!='kokoro' or _voice_id!=PROFILE:
  return text
 from text_boundaries import TextBoundaryError
 try:
  return prepare_text(text,Path(_active_config_path).parent)
 except (OSError,ValueError,ImportError,RuntimeError) as error:
  raise TextBoundaryError(str(error)) from error


def _synth_stream(text,speed,volume,pitch_factor,cancel_event,loop,enqueue_audio,parameters=None):
 gain=max(0.0,min(1.5,float(volume if volume is not None else 100)/100.0))
 callback_error=[]

 @TtsCallback
 def on_audio(samples,num_samples,progress,arg):
  if cancel_event.is_set():return 0
  try:
   import numpy as np
   source=np.ctypeslib.as_array(samples,shape=(num_samples,))
   raw=np.clip(source*32767.0*gain,-32768,32767).astype('<i2').tobytes()
   pcm=raw if abs(pitch_factor-1.0)<0.001 else _resample_pitch(raw,pitch_factor)
   pcm=_clean_engine_tail(pcm)
   if pcm:loop.call_soon_threadsafe(enqueue_audio,pcm)
   return 0 if cancel_event.is_set() else 1
  except Exception as e:
   callback_error.append(e)
   cancel_event.set()
   return 0

 with _lock:
  cfg=_generation_config(speed,parameters)
  a=_dll.SherpaOnnxOfflineTtsGenerateWithConfig(
   _tts,text.encode('utf-8'),ctypes.byref(cfg),on_audio,None
  )
  if callback_error:raise callback_error[0]
  if not a:
   if cancel_event.is_set():return
   raise RuntimeError('Sherpa synthesis failed')
  _dll.SherpaOnnxDestroyOfflineTtsGeneratedAudio(a)
