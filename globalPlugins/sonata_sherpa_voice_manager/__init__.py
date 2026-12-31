# coding: utf-8
import os, json, shutil, tarfile, tempfile, threading, urllib.parse, urllib.request, sys, hashlib, subprocess
from pathlib import Path
import wx, gui, globalPluginHandler, addonHandler, core, globalVars, config, ui
from nvwave import WavePlayer
from logHandler import log
from .catalog import (
 load_catalog, downloadable_offers, WITHHELD_DOWNLOAD_IDS, SHERPA_ESPEAK_DATA_URL,
 NATIVE_MODELS, piper_preview_url, network, voice_display_name, voice_display_language,
 speaker_display_name, SERBSKI_ID, SERBSKI_DETAILS,
)
from .language_catalog import families_for_language, language_groups
from . import shared_espeak
from .model_updates import catalog_update_available, preserve_pocket_user_files, pending_model_updates, promote_model_staging, remove_model_tree, finish_model_update, remove_model_backups
from . import pocket_sizes
from . import pocket_starters
from . import pocket_routes
from . import africa_tts
from . import piper_assets
from . import model_information
addonHandler.initTranslation()
ADDON=Path(__file__).resolve().parents[2]
DATA=Path(globalVars.appArgs.configPath)/'sonataSherpaVoices'
VOICES=DATA/'voices'
MODELS=VOICES/'_models'
SHARED=DATA/'shared'
CACHE=DATA/'catalog'/'sherpa-piper-voices.json'
PROMPT_MARKER=DATA/'voice-manager-offered'
MODEL_UPGRADE_MARKER=DATA/'pending-model-updates.json'
LONG_PATH_FIX=ADDON/'resources'/'tools'/'SonataLongPathFix.exe'

ENGINE_LABELS={'kokoro':'Kokoro','kitten':'Kitten','matcha':'Matcha','matcha_fused':'Matcha','mixer_tts':'Mixer-TTS','nabra':'Nabra','supertonic':'Supertonic','pocket':'PocketTTS','pocket_native':'PocketTTS','tinytts':'TinyTTS','optispeech':'OptiSpeech','glowtts':'GlowTTS','fastpitch':'FastPitch','vits':'Piper'}
# Display aliases only. Never rewrite the catalog/config engine dispatch key.
POCKET_FAMILY_LABELS=frozenset(('pocket','pocket_native','Pocket Native','PocketTTS Native','Pocket TTS','PocketTTS','Pocket Persian v2'))
ENGINE_LABELS['silero']='Silero'
LARYNX_VOCODERS=(
 {'id':'small','name':'Small','folder':'main-larynx-hifigan-vctk-small','model_url':'https://huggingface.co/OpenVoiceOS-Model-Exports/hifigan-multi-vctk-small/resolve/9a6d7f629de3b2dda542bd36882eaf504eae9eee/model.onnx','config_url':'https://huggingface.co/OpenVoiceOS-Model-Exports/hifigan-multi-vctk-small/resolve/9a6d7f629de3b2dda542bd36882eaf504eae9eee/vocoder.json'},
 {'id':'medium','name':'Medium','folder':'main-larynx-hifigan-vctk-medium','archive_url':'https://github.com/rhasspy/larynx/releases/download/v1.0/hifi_gan_vctk_medium.tar.gz'},
 {'id':'large','name':'Large','folder':'main-larynx-hifigan-universal-large','archive_url':'https://github.com/rhasspy/larynx/releases/download/v1.0/hifi_gan_universal_large.tar.gz'},
)
GRUUT_LANGUAGE_PACKS={
 'de':('https://files.pythonhosted.org/packages/32/86/28dc11eeb85aa9f27007afbdf982b6a7a6a5f5b8b371e0a01f71d4e9b4bb/gruut_lang_de-2.0.1.tar.gz','483ea98e094fcb5fe7191b6b8679cdf2fec85b3ec7f867a492d48fb0b7b415c0'),
 'es':('https://files.pythonhosted.org/packages/44/ff/c45aa055988d327c3e1240451c0c35bfefe8f0ea6f92e4fd6192785f246d/gruut_lang_es-2.0.1.tar.gz','f872b373c512865097a89a8308c4ef99b958ae5bb9b006471bf00342f94182f3'),
 'fr':('https://files.pythonhosted.org/packages/79/c0/57aaaff7db6db61d1fac5d2fc0955ba03bea812c8de002233a2a8752d64f/gruut_lang_fr-2.0.2.tar.gz','d2de9fc2f92ede277cb6dfe72afdba1b902d329b3cc1f1c706e66b31f0d436bd'),
 'it':('https://files.pythonhosted.org/packages/30/f7/5a13979fc5d2d560023808c948f67bead69b42f5e49f91f7e6a8f71a6b69/gruut_lang_it-2.0.1.tar.gz','1ffdbc0d4daf6957aa9ea67184f77212f3b486e867d8c03c054256eed0519f4b'),
 'nl':('https://files.pythonhosted.org/packages/9b/b6/5016cdcf3ee459edd9b89624de8c197083aec5b8438c7b36ee2faa3427a1/gruut_lang_nl-2.0.2.tar.gz','e39a9880c98dc9dfbaa554e9c116e0eb71bfe3b281d32e6123526d3bbb3b7d65'),
 'ru':('https://files.pythonhosted.org/packages/01/fe/146d5f234a892e358484644d1fac30949a20f9f81a7df4d70c827f1f199c/gruut_lang_ru-2.0.1.tar.gz','9f025500cde3aa6f5925339a9a4001b4ce505c0ae3c1c1fc2f6e3549d1ab236c'),
 'sv':('https://files.pythonhosted.org/packages/df/ba/f352d903ddf330fd42a01fdb646477c9e71818260059e89c4ec84481ccf1/gruut_lang_sv-2.0.1.tar.gz','736263daedd607271d96e5a69a7bdc20bda6201189d48dca03d7ad3c1991dd40'),
 'sw':('https://files.pythonhosted.org/packages/d8/37/037270dfaafee0f53e355fe897fe7aa2bf2021b018637094bccae0afa8d2/gruut_lang_sw-2.0.1.tar.gz','d0bc079b8f9b3ed63c535c51b33ab9272535c26134a841c7c4f600a4845183d2'),
}

def _protobufVarint(value):
 value=int(value)
 if value < 0: raise ValueError('A protobuf varint cannot be negative')
 result=bytearray()
 while value > 0x7f:
  result.append((value & 0x7f) | 0x80); value >>= 7
 result.append(value)
 return bytes(result)

def _protobufTextField(number,value):
 encoded=str(value).encode('utf-8')
 return _protobufVarint((int(number)<<3)|2)+_protobufVarint(len(encoded))+encoded

def _appendOnnxMetadata(modelPath,values):
 """Append ONNX ModelProto metadata without adding the large onnx package."""
 modelPath=Path(modelPath)
 with modelPath.open('ab') as model:
  for key,value in values.items():
   entry=_protobufTextField(1,key)+_protobufTextField(2,value)
   # ModelProto.metadata_props is repeated field 14.
   model.write(_protobufVarint((14<<3)|2))
   model.write(_protobufVarint(len(entry)))
   model.write(entry)

def _downloadPiperFile(url,target,expected=None):
 """Download to private installation staging; verify pinned assets before use."""
 req=urllib.request.Request(url,headers={'User-Agent':'NVDA Sonata Sherpa Voices'})
 with network.urlopen(req,timeout=120) as src, open(target,'wb') as out:
  shutil.copyfileobj(src,out,1024*1024)
 if expected:
  with Path(target).open('rb') as stream:
   actual=hashlib.file_digest(stream,'sha256').hexdigest()
  if actual != expected:
   raise RuntimeError('The downloaded Piper asset checksum does not match')

def _coquiGermanFrontend():
 """Owned installer utility without importing/activating the synthesizer."""
 import importlib.util
 name='_sonata_coqui_german_resources'
 if name not in sys.modules:
  path=ADDON/'synthDrivers'/'sonata_sherpa'/'coqui_german_frontend.py'
  spec=importlib.util.spec_from_file_location(name,path)
  module=importlib.util.module_from_spec(spec);sys.modules[name]=module
  try: spec.loader.exec_module(module)
  except BaseException:
   sys.modules.pop(name,None);raise
 return sys.modules[name]

def _coquiVctkFrontend():
 """Exact VCTK installer metadata without activating the synthesizer."""
 import importlib.util
 name='_sonata_coqui_vctk_resources'
 if name not in sys.modules:
  path=ADDON/'synthDrivers'/'sonata_sherpa'/'coqui_vctk_frontend.py'
  spec=importlib.util.spec_from_file_location(name,path)
  module=importlib.util.module_from_spec(spec);sys.modules[name]=module
  try: spec.loader.exec_module(module)
  except BaseException:
   sys.modules.pop(name,None);raise
 return sys.modules[name]

def _coquiCatalanFrontend():
 """Exact Catalan installer metadata without activating the synthesizer."""
 import importlib.util
 name='_sonata_coqui_catalan_resources'
 if name not in sys.modules:
  path=ADDON/'synthDrivers'/'sonata_sherpa'/'coqui_catalan_frontend.py'
  spec=importlib.util.spec_from_file_location(name,path)
  module=importlib.util.module_from_spec(spec);sys.modules[name]=module
  try: spec.loader.exec_module(module)
  except BaseException:
   sys.modules.pop(name,None);raise
 return sys.modules[name]

def _rawPiperFrontend(v,modelConfig):
 """Never silently feed a non-eSpeak model to the eSpeak frontend."""
 frontend=str(modelConfig.get('phoneme_type') or 'espeak').casefold()
 if frontend not in ('espeak','hebrew','japanese','thai','lithuanian','text','pinyin'):
  raise RuntimeError('Unsupported Piper phoneme frontend: '+frontend)
 if frontend in ('japanese','thai','lithuanian','text','pinyin') and v.get('phoneme_frontend') != frontend:
  raise RuntimeError('This Piper model requires an explicit matching frontend installation')
 if frontend == 'hebrew' and not v.get('hebrew_frontend'):
  raise RuntimeError('This Piper model requires an explicit Hebrew frontend installation')
 if v.get('hebrew_frontend') and frontend != 'hebrew':
  raise RuntimeError('The downloaded model does not use the selected Hebrew frontend')
 return frontend

def _rawPiperAliasPairs(v,modelConfig,frontend,modelPath,configPath):
 """Only the reviewed, byte-pinned Sinhala pair permits its three aliases.

 Keep normal duplicate-ID checks fail-closed. Do not extend this to a language,
 a frontend, a merely declared hash, or another revision of the same voice.
 """
 modelHash='dc957b3851683c0f036490bf4cd5e951faa7bc6cf207a539dd9f54427abdd530'
 configHash='6f058dca09261ad6619b2724c322c5a5f3aa8f9182e8f7ce0e436baabbfdc33c'
 if (v.get('id')!='vits-piper-si_LK-google-medium' or frontend!='espeak'
     or v.get('model_revision')!='piper-7d1912925c997866f80a3948d2122926c87a6058-native-v1'
     or v.get('model_sha256')!=modelHash or v.get('model_config_sha256')!=configHash):
  return {}
 for path,expected in ((modelPath,modelHash),(configPath,configHash)):
  with Path(path).open('rb') as stream:
   if hashlib.file_digest(stream,'sha256').hexdigest()!=expected:
    return {}
 if (modelConfig.get('espeak')!={'voice':'si'} or modelConfig.get('num_speakers')!=11
     or modelConfig.get('audio',{}).get('sample_rate')!=22050):
  return {}
 aliases={'ᵐ':('m',25),'ⁿ':('n',26),'ᵑ':('ŋ',44)}
 mapping=modelConfig.get('phoneme_id_map',{})
 if any(mapping.get(alias)!=[number] or mapping.get(base)!=[number]
        for alias,(base,number) in aliases.items()):
  return {}
 return aliases

def _safeExtractTar(archive,destination):
 """Extract a downloaded archive without traversal paths or unsafe links."""
 # Python's data filter rejects absolute paths, parent traversal, devices,
 # and links that escape the destination. Keep every model installer on this
 # one path so a newly added family cannot accidentally omit those checks.
 archive.extractall(destination,filter='data')

def _voiceRoots():
 roots=[VOICES, DATA/'synthDrivers'/'sonata_sherpa'/'voices', Path(globalVars.appArgs.configPath)/'addons'/'sonataSherpaVoices'/'synthDrivers'/'sonata_sherpa'/'voices']
 seen=set()
 for root in roots:
  key=os.path.normcase(os.path.abspath(os.fspath(root)))
  if key not in seen:
   seen.add(key); yield root

def readInstalledVoices():
 result=[]; seenFolders=set()
 for root in _voiceRoots():
  if not root.exists(): continue
  for configPath in sorted(root.rglob('voice.json'),key=lambda p:str(p).lower()):
   if '.sonata-model-update-backups' in configPath.parts or any(part.endswith(('-installing','.staging')) for part in configPath.parts):continue
   folder=configPath.parent; folderKey=os.path.normcase(os.path.abspath(os.fspath(folder)))
   if folderKey in seenFolders: continue
   seenFolders.add(folderKey)
   try:
    config=json.loads(configPath.read_text(encoding='utf-8'))
   except Exception:
    log.exception('Could not read installed Sonata Sherpa voice configuration: %s',configPath)
    continue
   engine=config.get('engine','vits'); speakers=config.get('speakers') or {}
   engineLabel=config.get('catalog_engine') or ('STEER' if config.get('pipeline')=='steer_native' else ENGINE_LABELS.get(engine,engine.title()))
   if engine in ('pocket','pocket_native') or engineLabel in POCKET_FAMILY_LABELS:engineLabel='PocketTTS'
   language=config.get('display_language') or config.get('language') or config.get('lang') or 'Unknown'
   quality=config.get('quality','standard')
   catalogId=str(config.get('catalog_id') or '')
   if engine=='glowtts' and catalogId.casefold().startswith('glowtts-coqui-'):
    quality='Coqui FP32'
   result.append({
    'folder':folder,'config':config,'id':config.get('catalog_id') or config.get('id') or folder.name,
    'name':voice_display_name(catalogId,config.get('name') or folder.name),'engine':engineLabel,
    'language':voice_display_language(catalogId,language),'quality':quality,'speakers':max(1,len(speakers)),
   })
 return sorted(result,key=lambda v:(str(v['name']).lower(),str(v['engine']).lower()))

def _familyLabel(value):
 value=str(value or 'Unknown')
 # Family is a browsing category,not an installer/runtime identity or a
 # reason to merge the separately trained Voice entries and their banks.
 if value in POCKET_FAMILY_LABELS:return 'PocketTTS'
 return {'VITS / Piper':'Piper','VITS':'Piper','vits':'Piper','Piper':'Piper',
         'Nabra':'Kokoro','Kokoro_Misaki':'Kokoro'}.get(value,value)

def _isVoiceCloningModel(item):
 # An explicit capability takes precedence over a broad display family.
 if item.get('voice_cloning') is not None:return bool(item['voice_cloning'])
 return _familyLabel(item.get('engine')).startswith('PocketTTS')

def _speakerDisplay(item):
 return _('Voice cloning') if _isVoiceCloningModel(item) else str(item.get('speakers',1))

def _voiceIdentity(value):
 return str(value or '').strip().casefold()

def showDetails(item,title=None):
 if title is None: title=_('Model details')
 item=dict(item)
 if item.get('id')==SERBSKI_ID:
  item['limitations']=SERBSKI_DETAILS
 lines=[]
 # Details is a user description,not a dump of the installer/runtime contract.
 for key,value in model_information.information(item,NATIVE_MODELS).items():
  if key in ('speakers','voice_cloning') and _isVoiceCloningModel(item): continue
  if key=='engine':value=_familyLabel(value)
  if key=='speakers' and isinstance(value,dict):value=len(value)
  label=_('Model family') if key=='engine' else _(key.replace("_"," ").title())
  lines.append(f'{label}: {value}')
 if _isVoiceCloningModel(item): lines.append(_('Voice cloning: Supported'))
 gui.messageBox('\n'.join(lines),title,wx.OK|wx.ICON_INFORMATION)

class InstalledVoicesPanel(wx.Panel):
 def __init__(self,parent,manager):
  super().__init__(parent); self.manager=manager; self.visible=[]
  s=wx.BoxSizer(wx.VERTICAL)
  s.Add(wx.StaticText(self,label=_('Installed &voices:')),0,wx.ALL,8)
  self.list=wx.ListCtrl(self,style=wx.LC_REPORT|wx.LC_SINGLE_SEL)
  for i,(name,width) in enumerate([(_('Name'),250),(_('Language'),170),(_('Model family'),130),(_('Quality'),100),(_('Speakers'),80)]): self.list.InsertColumn(i,name,width=width)
  s.Add(self.list,1,wx.EXPAND|wx.LEFT|wx.RIGHT|wx.BOTTOM,8)
  buttons=wx.BoxSizer(wx.HORIZONTAL)
  self.details=wx.Button(self,label=_('&Details')); self.remove=wx.Button(self,label=_('&Uninstall'))
  buttons.Add(self.details,0,wx.ALL,4); buttons.Add(self.remove,0,wx.ALL,4)
  s.Add(buttons,0,wx.ALIGN_RIGHT|wx.LEFT|wx.RIGHT|wx.BOTTOM,4); self.SetSizer(s)
  self.Bind(wx.EVT_BUTTON,self.onDetails,self.details); self.Bind(wx.EVT_BUTTON,self.onRemove,self.remove)
  self.Bind(wx.EVT_LIST_ITEM_SELECTED,lambda e:self.updateButtons(),self.list)
  self.Bind(wx.EVT_LIST_ITEM_ACTIVATED,self.onRemove,self.list)
  self.populate()
 def populate(self):
  self.visible=readInstalledVoices(); self.list.DeleteAllItems()
  for i,v in enumerate(self.visible):
   row=self.list.InsertItem(i,v['name']); self.list.SetItem(row,1,str(v['language'])); self.list.SetItem(row,2,_familyLabel(v['engine'])); self.list.SetItem(row,3,str(v['quality']).title()); self.list.SetItem(row,4,_speakerDisplay(v))
  if self.visible:self.list.Select(0)
  self.updateButtons()
 def selected(self):
  i=self.list.GetFirstSelected(); return self.visible[i] if 0<=i<len(self.visible) else None
 def updateButtons(self):
  enabled=self.selected() is not None; self.details.Enable(enabled); self.remove.Enable(enabled)
  if enabled:self.remove.SetDefault()
 def onDetails(self,e):
  v=self.selected()
  if v: showDetails(v)
 def onRemove(self,e):
  v=self.selected()
  if v:self.manager.uninstallVoice(v)

class WarmModelRetentionDialog(wx.Dialog):
 def __init__(self,parent):
  super().__init__(parent,title=_('Warm Model Retention'))
  path=DATA/'model-retention.json'
  try: values=json.loads(path.read_text(encoding='utf-8'))
  except Exception: values={}
  s=wx.BoxSizer(wx.VERTICAL)
  self.enabled=wx.CheckBox(self,label=_('&Keep unused models in memory for faster switching'))
  self.enabled.SetValue(bool(values.get('enabled',False))); s.Add(self.enabled,0,wx.ALL,10)
  row=wx.BoxSizer(wx.HORIZONTAL); row.Add(wx.StaticText(self,label=_('&Inactive models to keep:')),0,wx.ALIGN_CENTER_VERTICAL|wx.RIGHT,8)
  self.count=wx.SpinCtrl(self,min=1,max=16,initial=max(1,min(16,int(values.get('count',1)))))
  row.Add(self.count,0); s.Add(row,0,wx.LEFT|wx.RIGHT|wx.BOTTOM,10)
  note=wx.StaticText(self,label=_('The active model is not included in this number. Older inactive models are unloaded first.'))
  s.Add(note,0,wx.LEFT|wx.RIGHT|wx.BOTTOM,10)
  buttons=self.CreateButtonSizer(wx.OK|wx.CANCEL); s.Add(buttons,0,wx.EXPAND|wx.ALL,10)
  self.SetSizerAndFit(s)
  self.enabled.Bind(wx.EVT_CHECKBOX,self.onToggle)
  self.Bind(wx.EVT_BUTTON,self.onOk,id=wx.ID_OK)
  self.Bind(wx.EVT_BUTTON,self.onCancel,id=wx.ID_CANCEL)
  self.Bind(wx.EVT_CLOSE,self.onClose)
  self.onToggle(None); self.CentreOnParent()
  self.enabled.SetFocus()
 def onToggle(self,event):
  self.count.Enable(self.enabled.IsChecked())
 def onOk(self,event):
  DATA.mkdir(parents=True,exist_ok=True)
  (DATA/'model-retention.json').write_text(json.dumps({'enabled':self.enabled.IsChecked(),'count':self.count.GetValue()},indent=2),encoding='utf-8')
  self.EndModal(wx.ID_OK)
 def onCancel(self,event):
  self.EndModal(wx.ID_CANCEL)
 def onClose(self,event):
  event.Skip()

class DownloadableVoicesPanel(wx.Panel):
 def __init__(self,parent,manager):
  super().__init__(parent); self.manager=manager; self.visible=[]; self._previewActive=False; self._previewToken=0; self._previewCancel=None; self._previewPlayer=None
  s=wx.BoxSizer(wx.VERTICAL); filters=wx.BoxSizer(wx.HORIZONTAL)
  filters.Add(wx.StaticText(self,label=_('&Language:')),0,wx.ALIGN_CENTER_VERTICAL|wx.RIGHT,6); self.language=wx.Choice(self); filters.Add(self.language,0,wx.RIGHT,12)
  filters.Add(wx.StaticText(self,label=_('&Model family:')),0,wx.ALIGN_CENTER_VERTICAL|wx.RIGHT,6); self.family=wx.Choice(self); filters.Add(self.family,0,wx.RIGHT,12)
  filters.Add(wx.StaticText(self,label=_('&Search:')),0,wx.ALIGN_CENTER_VERTICAL|wx.RIGHT,6); self.search=wx.TextCtrl(self); filters.Add(self.search,1,wx.RIGHT,8)
  self.refresh=wx.Button(self,label=_('&Refresh catalog')); filters.Add(self.refresh,0)
  s.Add(filters,0,wx.EXPAND|wx.ALL,8)
  self.status=wx.StaticText(self,label=_('Loading voice catalog...')); s.Add(self.status,0,wx.LEFT|wx.RIGHT|wx.BOTTOM,8)
  self.listLabel=wx.StaticText(self,label=_('&Available models')); s.Add(self.listLabel,0,wx.LEFT|wx.RIGHT|wx.BOTTOM,8)
  self.list=wx.ListCtrl(self,style=wx.LC_REPORT|wx.LC_SINGLE_SEL)
  for i,(name,width) in enumerate([(_('Name'),235),(_('Language'),180),(_('Model family'),120),(_('Quality'),90),(_('Speakers'),80),(_('Status'),90)]): self.list.InsertColumn(i,name,width=width)
  s.Add(self.list,1,wx.EXPAND|wx.LEFT|wx.RIGHT|wx.BOTTOM,8)
  previewBox=wx.StaticBoxSizer(wx.HORIZONTAL,self,label=_('Preview'))
  previewBox.Add(wx.StaticText(self,label=_('Spea&ker:')),0,wx.ALIGN_CENTER_VERTICAL|wx.ALL,6)
  self.speaker=wx.Choice(self); previewBox.Add(self.speaker,1,wx.ALIGN_CENTER_VERTICAL|wx.ALL,6)
  self.preview=wx.Button(self,label=_('&Preview')); previewBox.Add(self.preview,0,wx.ALIGN_CENTER_VERTICAL|wx.ALL,6)
  s.Add(previewBox,0,wx.EXPAND|wx.LEFT|wx.RIGHT|wx.BOTTOM,8)
  buttons=wx.BoxSizer(wx.HORIZONTAL); self.install=wx.Button(self,label=_('&Install')); self.uninstall=wx.Button(self,label=_('&Uninstall')); self.details=wx.Button(self,label=_('&Details'))
  buttons.Add(self.install,0,wx.ALL,4); buttons.Add(self.uninstall,0,wx.ALL,4); buttons.Add(self.details,0,wx.ALL,4); s.Add(buttons,0,wx.ALIGN_RIGHT|wx.LEFT|wx.RIGHT|wx.BOTTOM,4); self.SetSizer(s)
  self.Bind(wx.EVT_CHOICE,self.onLanguageFilter,self.language)
  self.Bind(wx.EVT_CHOICE,self.onFamilyFilter,self.family)
  self.Bind(wx.EVT_CHOICE,self.onPreviewSpeaker,self.speaker)
  self.Bind(wx.EVT_TEXT,lambda e:self.populate(),self.search); self.Bind(wx.EVT_BUTTON,lambda e:self.manager.loadCatalog(True),self.refresh)
  self.Bind(wx.EVT_BUTTON,self.onInstall,self.install); self.Bind(wx.EVT_BUTTON,self.onUninstall,self.uninstall); self.Bind(wx.EVT_BUTTON,self.onDetails,self.details); self.Bind(wx.EVT_BUTTON,self.onPreview,self.preview); self.Bind(wx.EVT_LIST_ITEM_SELECTED,lambda e:self.updateButtons(),self.list)
  self.Bind(wx.EVT_LIST_ITEM_ACTIVATED,self.onActivate,self.list)
 def setCatalog(self,catalog):
  self.catalog=catalog
  languageSet=set()
  for item in catalog: languageSet.update(language_groups(item))
  languages=[_('All languages')]+sorted(languageSet,key=str.lower)
  oldLang=self.language.GetStringSelection() or _('All languages'); oldFamily=self.family.GetStringSelection() or _('All families')
  self.language.Set(languages)
  self.language.SetStringSelection(oldLang if oldLang in languages else _('All languages'))
  self._updateFamilyChoices(oldFamily)
  self.populate()
 def _updateFamilyChoices(self,preferredFamily=None):
  language=self.language.GetStringSelection() or _('All languages')
  allFamilies=_('All families')
  families=[allFamilies]+families_for_language(
   getattr(self,'catalog',[]),language,_('All languages'),_familyLabel
  )
  current=preferredFamily or self.family.GetStringSelection() or allFamilies
  current=_familyLabel(current)
  self.family.Set(families)
  self.family.SetStringSelection(current if current in families else allFamilies)
 def _matchesFilters(self,item,language,family):
  if language and language!=_('All languages') and language not in language_groups(item): return False
  if family and family!=_('All families') and _familyLabel(item.get('engine'))!=_familyLabel(family): return False
  return True
 def onLanguageFilter(self,event):
  self._updateFamilyChoices()
  self.populate()
 def onFamilyFilter(self,event):
  self.populate()
 def populate(self,selectId=None,installedId=None):
  catalog=getattr(self,'catalog',[]); lang=self.language.GetStringSelection(); family=self.family.GetStringSelection(); q=self.search.GetValue().strip().lower()
  installedVoices={_voiceIdentity(item.get('id')):item for item in readInstalledVoices()}
  installedIds=set(installedVoices)
  if installedId is not None:
   installedIds.add(_voiceIdentity(installedId))
  self.visible=[]
  for v in catalog:
   if not self._matchesFilters(v,lang,family): continue
   if q and q not in ' '.join(str(v.get(k,'')) for k in ('name','id','engine','language','quality')).lower(): continue
   self.visible.append(v)
  self.visible.sort(key=lambda v:(str(v.get('name','')).lower(),str(v.get('quality','')).lower()))
  self.list.Freeze()
  try:
   self.list.DeleteAllItems()
   for i,v in enumerate(self.visible):
    identity=_voiceIdentity(v.get('id'))
    installed=installedVoices.get(identity)
    installedFlag=bool(installed or identity in installedIds)
    updateAvailable=bool(installed and catalog_update_available(v,installed['config'],installed['folder']))
    row=self.list.InsertItem(self.list.GetItemCount(),str(v.get('name','Unnamed model')))
    self.list.SetItem(row,1,str(v.get('language',_('Unknown')))); self.list.SetItem(row,2,_familyLabel(v.get('engine'))); self.list.SetItem(row,3,str(v.get('quality','')).title()); self.list.SetItem(row,4,_speakerDisplay(v)); self.list.SetItem(row,5,_('Update available') if updateAvailable else (_('Installed') if installedFlag else _('Available'))); self.list.SetItemData(row,i)
  finally:
   self.list.Thaw(); self.list.Refresh()
   listName=_('Available models; {shown} models shown; {total} total.').format(shown=len(self.visible),total=len(catalog))
  self.listLabel.SetLabel('&'+listName)
  self.list.SetName(listName)
  self.status.SetLabel('')
  if self.visible:
   selectedIndex=next(
    (i for i,item in enumerate(self.visible) if item.get('id')==selectId),
    0,
   )
   self.list.Select(selectedIndex)
   self.list.Focus(selectedIndex)
   self.list.EnsureVisible(selectedIndex)
  self.updateButtons()
 def selected(self):
  i=self.list.GetFirstSelected(); return self.visible[i] if 0<=i<len(self.visible) else None
 def updateButtons(self):
  v=self.selected(); installedVoice=self.manager.installedVoice(v) if v else None; installed=bool(installedVoice); updateAvailable=bool(v and installedVoice and catalog_update_available(v,installedVoice['config'],installedVoice['folder'])); canInstall=bool(v and (v.get('url') or v.get('raw_piper')) and (not installed or updateAvailable)); self.install.Enable(canInstall); self.install.SetLabel(_('&Update') if updateAvailable else _('&Install')); self.uninstall.Enable(installed); self.details.Enable(bool(v))
  if updateAvailable or (canInstall and not installed):self.install.SetDefault()
  elif installed:self.uninstall.SetDefault()
  names=list(v.get('speaker_names') or []) if v else []
  ids=list(v.get('speaker_ids') or range(len(names))) if v else []
  if not names and v:
    names=[_('Default speaker')]; ids=[0]
  self._previewSpeakerIds=ids
  self.speaker.Set([speaker_display_name(v.get('id'),name) for name in names] if v else names)
  if names:self.speaker.SetSelection(0)
  canPreview=bool(v and _familyLabel(v.get('engine'))=='Piper' and v.get('preview_base') and names)
  self.speaker.Enable(bool(canPreview and len(names)>1 and not self._previewActive)); self.preview.Enable(bool((canPreview and piper_preview_url(v,ids[0])) or self._previewActive))
  self.preview.SetLabel(_('&Preview stop') if self._previewActive else _('&Preview'))
 def onPreviewSpeaker(self,e):
  ids=getattr(self,'_previewSpeakerIds',[0]); selection=self.speaker.GetSelection()
  speakerId=ids[selection] if 0<=selection<len(ids) else 0
  self.preview.Enable(bool(self._previewActive or piper_preview_url(self.selected(),speakerId)))
 def onDetails(self,e):
  v=self.selected()
  if v: showDetails(v)
 def onPreview(self,e):
  if self._previewActive:
   self.stopPreview()
   return
  v=self.selected()
  if not v or _familyLabel(v.get('engine'))!='Piper' or not v.get('preview_base'):
   return
  selection=self.speaker.GetSelection()
  if selection<0: selection=0
  ids=getattr(self,'_previewSpeakerIds',[0])
  speakerId=ids[selection] if selection<len(ids) else selection
  url=piper_preview_url(v,speakerId)
  if not url:return
  self._previewToken+=1; token=self._previewToken; cancel=threading.Event(); self._previewCancel=cancel; self._previewActive=True
  self.updateButtons(); self.status.SetLabel(_('Playing preview for {name}...').format(name=v.get('name',_('voice'))))
  def work():
   try:
    with network.urlopen(url,timeout=30) as response: mp3=response.read()
    if cancel.is_set():return wx.CallAfter(self._previewFinished,token,None,True)
    libPath=ADDON/'synthDrivers'/'sonata_sherpa'/'lib'
    sys.path.insert(0,str(libPath))
    try:
     import miniaudio
     decoded=miniaudio.decode(mp3,nchannels=1,sample_rate=22050)
     if cancel.is_set():return wx.CallAfter(self._previewFinished,token,None,True)
     player=WavePlayer(channels=1,samplesPerSec=22050,bitsPerSample=16,outputDevice=config.conf['audio']['outputDevice'])
     self._previewPlayer=player
     player.feed(decoded.samples.tobytes())
     if not cancel.is_set():player.sync()
    finally:
     try:sys.path.remove(str(libPath))
     except ValueError:pass
    self._previewPlayer=None
    wx.CallAfter(self._previewFinished,token,None,cancel.is_set())
   except Exception as ex:
    self._previewPlayer=None
    log.exception('Could not play Piper preview: %s',url)
    wx.CallAfter(self._previewFinished,token,ex,cancel.is_set())
  threading.Thread(target=work,daemon=True).start()
 def stopPreview(self):
  if not self._previewActive and not self._previewCancel:return
  self._previewToken+=1
  if self._previewCancel:self._previewCancel.set()
  player=self._previewPlayer
  if player:
   try:player.stop()
   except Exception:log.debugWarning('Could not stop Piper preview player',exc_info=True)
  self._previewPlayer=None
  self._previewCancel=None; self._previewActive=False; self.status.SetLabel(''); self.updateButtons()
 def _previewFinished(self,token,error,cancelled=False):
  if token!=self._previewToken:return
  self._previewCancel=None; self._previewActive=False
  self.updateButtons()
  if error and not cancelled:
   self.status.SetLabel(_('Preview failed.'))
   gui.messageBox(_('Could not play this voice preview.\n\n{error}').format(error=error),_('Preview failed'),wx.OK|wx.ICON_ERROR)
  else:
   self.status.SetLabel('')
 def onInstall(self,e):
  v=self.selected()
  if v:self.manager.installVoice(v)
 def onUninstall(self,e):
  v=self.selected()
  if not v:return
  installed=self.manager.installedVoice(v)
  if installed:self.manager.uninstallVoice(installed)
 def onActivate(self,e):
  v=self.selected()
  if not v:return
  installed=self.manager.installedVoice(v)
  if installed and catalog_update_available(v,installed['config'],installed['folder']):self.onInstall(e)
  elif installed:self.onUninstall(e)
  else:self.onInstall(e)

class VoiceManager(wx.Dialog):
 def __init__(self,parent):
  super().__init__(parent,title=_('Sonata Sherpa Voice Manager'),size=(900,560)); self.catalog=[]; self.restartRequired=False
  p=wx.Panel(self); s=wx.BoxSizer(wx.VERTICAL); content=wx.BoxSizer(wx.HORIZONTAL)
  categories=wx.BoxSizer(wx.VERTICAL); categories.Add(wx.StaticText(p,label=_('&Categories:')),0,wx.BOTTOM,6)
  self.categoryList=wx.ListCtrl(p,size=(175,-1),style=wx.LC_REPORT|wx.LC_SINGLE_SEL|wx.LC_NO_HEADER)
  self.categoryList.InsertColumn(0,_('Categories'),width=170)
  self.categoryList.InsertItem(0,_('Installed voices')); self.categoryList.InsertItem(1,_('Downloadable voices'))
  categories.Add(self.categoryList,1,wx.EXPAND); content.Add(categories,0,wx.EXPAND|wx.ALL,8)
  self.panelHost=wx.Panel(p); self.panelSizer=wx.BoxSizer(wx.VERTICAL); self.panelHost.SetSizer(self.panelSizer)
  self.installedPanel=InstalledVoicesPanel(self.panelHost,self); self.downloadPanel=DownloadableVoicesPanel(self.panelHost,self)
  self.installedPanel.SetName(_('Installed voices')); self.downloadPanel.SetName(_('Downloadable voices'))
  self.panelSizer.Add(self.installedPanel,1,wx.EXPAND); self.panelSizer.Add(self.downloadPanel,1,wx.EXPAND); self.downloadPanel.Hide()
  content.Add(self.panelHost,1,wx.EXPAND|wx.TOP|wx.RIGHT|wx.BOTTOM,8); s.Add(content,1,wx.EXPAND)
  closeLabel=_('&Close')
  # English already reserves Alt+C for Categories. Localized labels retain
  # their translator-selected accelerator.
  if closeLabel=='&Close': closeLabel='Cl&ose'
  bottom=wx.BoxSizer(wx.HORIZONTAL); bottom.AddStretchSpacer()
  self.retention=wx.Button(p,label=_('&Warm model retention...')); close=wx.Button(p,wx.ID_CANCEL,closeLabel)
  bottom.Add(self.retention,0,wx.RIGHT,8); bottom.Add(close,0)
  s.Add(bottom,0,wx.EXPAND|wx.LEFT|wx.RIGHT|wx.BOTTOM,8); p.SetSizer(s)
  self.categoryList.Bind(wx.EVT_LIST_ITEM_FOCUSED,self.onCategoryChange); self.categoryList.Bind(wx.EVT_LIST_ITEM_SELECTED,self.onCategoryChange)
  self.Bind(wx.EVT_CHAR_HOOK,self.onCharHook); self.Bind(wx.EVT_BUTTON,self.onRetention,self.retention); self.Bind(wx.EVT_BUTTON,self.onClose,close); self.Bind(wx.EVT_CLOSE,self.onClose)
  self.categoryList.Select(0); self.categoryList.Focus(0); self.SetEscapeId(wx.ID_CANCEL); self.loadCatalog(False); self.CentreOnParent()
 def onCategoryChange(self,e):
  index=self.categoryList.GetFirstSelected()
  if index<0:index=0
  if index==0:self.downloadPanel.stopPreview()
  self.installedPanel.Show(index==0); self.downloadPanel.Show(index==1); self.panelHost.Layout()
  (self.installedPanel if index==0 else self.downloadPanel).updateButtons()
  e.Skip()
 def onCharHook(self,e):
  if e.ControlDown() and e.GetKeyCode()==wx.WXK_TAB:
   listHadFocus=self.categoryList.HasFocus(); index=self.categoryList.GetFirstSelected(); index=0 if index<0 else index
   newIndex=(index-1 if e.ShiftDown() else index+1)%2
   if not listHadFocus:self.categoryList.SetFocus()
   self.categoryList.Select(index,False); self.categoryList.Select(newIndex); self.categoryList.Focus(newIndex); self.categoryList.EnsureVisible(newIndex)
   if not listHadFocus:(self.installedPanel if newIndex==0 else self.downloadPanel).list.SetFocus()
   ui.message(_('Installed voices') if newIndex==0 else _('Downloadable voices'))
   return
  e.Skip()
 def onClose(self,e):
  if getattr(self,'_modelUpdateHandoff',None) is not None:
   ui.message(_('A model update is still in progress. Please wait.'))
   return
  self.downloadPanel.stopPreview()
  if self.IsModal():self.EndModal(wx.ID_CANCEL)
  else:self.Destroy()
 def onRetention(self,e):
  dialog=WarmModelRetentionDialog(self)
  try:
   result=dialog.ShowModal()
   if result==wx.ID_OK:
    enabled=dialog.enabled.IsChecked(); count=dialog.count.GetValue()
    def applyRetention():
     try:
      from synthDrivers.sonata_sherpa import grpc_client
      grpc_client.configure_model_retention(enabled,count)
     except Exception:
      log.debugWarning('Warm-model retention will apply on the next model load',exc_info=True)
    threading.Thread(target=applyRetention,name='SonataModelRetention',daemon=True).start()
  finally:
   dialog.Destroy()
 def installedFolder(self,item):
  installed=self.installedVoice(item)
  return installed['folder'] if installed else None
 def installedVoice(self,item):
  itemId=_voiceIdentity(item.get('id'))
  for installed in readInstalledVoices():
   if _voiceIdentity(installed['id'])==itemId: return installed
  if item.get('upgrade_source_id'):
   for installed in readInstalledVoices():
    if _voiceIdentity(installed['id'])==_voiceIdentity(item['upgrade_source_id']):return installed
  return None
 def uninstallVoice(self,voice):
  if getattr(self,'_modelUpdateHandoff',None) is not None:
   ui.message(_('A model update is still in progress. Please wait.'))
   return
  if gui.messageBox(_('Uninstall {name}?').format(name=voice['name']),_('Uninstall model'),wx.YES_NO|wx.ICON_WARNING)!=wx.YES:return
  sharedModelId=voice['config'].get('shared_model_id')
  gruutLanguage=voice['config'].get('gruut_language')
  handoff=None
  try:
   from . import model_removal
   handoff=model_removal.begin_removal(voice['folder'],readInstalledVoices())
   remove_model_tree(voice['folder'])
  except Exception as ex:
   if handoff is not None:
    try:handoff.restore()
    except Exception:log.exception('Model removal failed; the speaking fallback remains active')
   log.exception('Failed to uninstall sherpa voice'); gui.messageBox(_('Could not uninstall {name}.\n\n{error}').format(name=voice['name'],error=ex),_('Uninstall failed'),wx.OK|wx.ICON_ERROR); return
  if handoff is not None:
   try:handoff.complete()
   except Exception as error:
    log.exception('Voice was removed, but speech restoration did not complete')
    gui.messageBox(str(error),_('Speech restoration'),wx.OK|wx.ICON_ERROR)
  # The voice is now removed. Optional shared-data cleanup must not turn that
  # completed operation into a false failure or leave the manager stale.
  try:
   identities={voice['id']}
   for item in NATIVE_MODELS:
    if item['id']==voice['id']:identities.update(item.get('replaces_catalog_ids',()))
   remove_model_backups(voice['folder'],identities)
  except Exception:
   log.exception('Voice was removed, but its identified update backups could not be cleaned up')
  # A Kokoro language profile is tiny. Remove the shared model only after the
  # last profile that references it has gone away.
  try:
   if sharedModelId:
    sharedModelPath=voice['config'].get('shared_model_path')
    stillUsed=any(
     x['config'].get('shared_model_path')==sharedModelPath
     if sharedModelPath else x['config'].get('shared_model_id')==sharedModelId
     for x in readInstalledVoices()
    )
    modelFolder=(voice['folder']/sharedModelPath).resolve() if sharedModelPath else MODELS/sharedModelId.replace('/','_')
    if not stillUsed and modelFolder.exists():
     remove_model_tree(modelFolder)
  except Exception:
   log.exception('Voice was removed, but its unused shared model could not be cleaned up')
  try:
   stressModel=voice['config'].get('stress_model')
   if stressModel:
    stillUsed=any(x['config'].get('stress_model')==stressModel for x in readInstalledVoices())
    stressFolder=(voice['folder']/stressModel).resolve()
    if not stillUsed and stressFolder.exists():
     remove_model_tree(stressFolder)
  except Exception:
   log.exception('Voice was removed, but its unused shared stress model could not be cleaned up')
  try:
   if gruutLanguage:
    stillUsed=any(
     x['config'].get('gruut_language')==gruutLanguage
     for x in readInstalledVoices()
    )
    languageFolder=SHARED/'gruut-languages'/f'gruut_lang_{gruutLanguage}'
    if not stillUsed and languageFolder.exists():
     remove_model_tree(languageFolder)
  except Exception:
   log.exception('Voice was removed, but its unused pronunciation data could not be cleaned up')
  self._refreshModels(None,retired=True)
  self.refreshAll()
  gui.messageBox(_('Voice model uninstalled.'),_('Uninstalled'),wx.OK|wx.ICON_INFORMATION)
 def refreshAll(self):
  self.installedPanel.populate(); self.downloadPanel.populate()
 def loadCatalog(self,refresh):
  self.downloadPanel.refresh.Enable(False); self.downloadPanel.status.SetLabel(_('Downloading Hugging Face catalog...') if refresh else _('Loading voice catalog...'))
  def work():
   try: data=load_catalog(CACHE,refresh=refresh); wx.CallAfter(self._catalogLoaded,data,None)
   except Exception as ex: wx.CallAfter(self._catalogLoaded,None,ex)
  threading.Thread(target=work,daemon=True).start()
 def _catalogLoaded(self,data,error):
  self.downloadPanel.refresh.Enable(True)
  if error:
   gui.messageBox(_('Could not refresh the Hugging Face catalog.\n\n{error}').format(error=error),_('Catalog error'),wx.OK|wx.ICON_ERROR)
   if not self.catalog:
    try:self.catalog=load_catalog(CACHE,False)
    except:self.catalog=[]
  else:self.catalog=data
  self.downloadPanel.setCatalog(self.catalog); self.installedPanel.populate()
 def installVoice(self,v):
  if not v or v.get('id') in WITHHELD_DOWNLOAD_IDS or not (v.get('url') or v.get('raw_piper')):return
  if getattr(self,'_modelUpdateHandoff',None) is not None:
   ui.message(_('A model update is still in progress. Please wait.'))
   return
  installed=self.installedVoice(v)
  if installed and catalog_update_available(v,installed['config'],installed['folder']):
   message=_('Update {name}? Your Pocket voice banks and source recordings will be preserved.').format(name=v['name'])
   if gui.messageBox(message,_('Update model'),wx.YES_NO|wx.ICON_INFORMATION)!=wx.YES:return
  self._rememberFirstInstall(v,installed)
  if v.get('steer_manual') and not v.get('model_archive'):
   self._installSteer(v)
   return
  if v.get('ito_native') and not v.get('model_archive'):
   self._installIto(v)
   return
  dlg=None
  try:
   if v.get('pocket_english_upgrade'):
    from . import update_speech
    previous=Path(v.get('upgrade_source_folder')or VOICES/('catalog-'+v['id'].replace('/','_')))
    self._modelUpdateRestartBefore=self.restartRequired
    self._modelUpdateHandoff=update_speech.begin(previous)
    ui.message(_('Updating Pocket English. Your speech selection will be restored when the update finishes.'))
   dlg=wx.ProgressDialog(_('Downloading {name}').format(name=v['name']),_('Starting download...'),100,parent=self,style=wx.PD_APP_MODAL|wx.PD_AUTO_HIDE)
   threading.Thread(target=self._install,args=(v,dlg),daemon=True).start()
  except Exception as error:
   if dlg is None:self._completeInstall(self._installFailed,v,error)
   else:self._finishInstallDialog(dlg,self._installFailed,v,error)
 def _installSteer(self,v):
  warning=_('STEER model weights are a gated, noncommercial download under CC BY-NC 4.0. Sonata does not download or redistribute them. Open the official page, accept the terms yourself, and download this revision with its folder structure intact. Then select the folder containing acoustic.safetensors, vocoder.safetensors, voices.safetensors, config.json, voices.json, LICENSE.md, NOTICE and native/front. Sonata checks all 13 required files before installing. Cancelling leaves your installed models unchanged.')
  if gui.messageBox(warning,_('STEER model terms and download'),wx.OK|wx.CANCEL|wx.ICON_INFORMATION)!=wx.OK:return
  wx.LaunchDefaultBrowser(v['manual_download_url'])
  with wx.DirDialog(self,_('Select the downloaded STEER model folder'),style=wx.DD_DEFAULT_STYLE|wx.DD_DIR_MUST_EXIST) as picker:
   if picker.ShowModal()!=wx.ID_OK:return
   source=Path(picker.GetPath())
  dlg=wx.ProgressDialog(_('Installing {name}').format(name=v['name']),_('Verifying downloaded STEER files...'),100,parent=self,style=wx.PD_APP_MODAL|wx.PD_AUTO_HIDE)
  threading.Thread(target=self._importSteer,args=(v,source,dlg),daemon=True).start()
 def _importSteer(self,v,source,dlg):
  try:
   from .steer_install import install
   install(v,source,VOICES,lambda percent:wx.CallAfter(dlg.Update,percent,_('Verifying and installing STEER files...')))
  except Exception as error:
   wx.CallAfter(self._finishInstallDialog,dlg,self._installFailed,v,error)
   return
  wx.CallAfter(self._finishInstallDialog,dlg,self._success,v)
 def _installIto(self,v):
  warning=_('Ito model weights are a gated, noncommercial download licensed under CC BY-NC-SA 4.0 plus additional upstream terms. Sonata does not redistribute them. Open the official page, accept and download the model, then select {filename}.').format(filename=v['ito_filename'])
  if gui.messageBox(warning,_('Ito model terms'),wx.OK|wx.CANCEL|wx.ICON_INFORMATION)!=wx.OK:return
  wx.LaunchDefaultBrowser(v['url'])
  with wx.FileDialog(self,_('Select the downloaded Ito model'),wildcard=_('Ito model (*.bin)|*.bin|All files (*.*)|*.*'),style=wx.FD_OPEN|wx.FD_FILE_MUST_EXIST) as picker:
   if picker.ShowModal()!=wx.ID_OK:return
   source=Path(picker.GetPath())
  import hashlib
  digest=hashlib.sha256(source.read_bytes()).hexdigest().upper()
  if digest!=v['sha256']:
   gui.messageBox(_('The selected file is not the expected {filename}.').format(filename=v['ito_filename']),_('Wrong model file'),wx.OK|wx.ICON_ERROR)
   return
  dest=VOICES/('catalog-'+v['id'])
  staging=dest.with_name(dest.name+'.staging')
  try:
   if staging.exists():shutil.rmtree(staging)
   staging.mkdir(parents=True)
   shutil.copy2(source,staging/'model.bin')
   modelConfig={'catalog_id':v['id'],'catalog_engine':'Ito','engine':'ito','id':v['id'],'name':v['name'],'display_language':'English','language':'en_US','quality':v['quality'],'model':'model.bin','sample_rate':24000,'chunk_frames':4,'activation_bits':8,'speakers':{'0':v['name']},'default_speaker':0,'license':v['license'],'source':v['source']}
   (staging/'voice.json').write_text(json.dumps(modelConfig,indent=2),encoding='utf-8')
   promote_model_staging(staging,dest)
  except Exception as error:
   if staging.exists():shutil.rmtree(staging)
   self._installFailed(v,error); return
  self._success(v)
 def _install(self,v,dlg):
  try:
   if v.get('tiny_swara_native'):
    from .tiny_swara_install import install
    install(v,VOICES,_downloadPiperFile,lambda percent:wx.CallAfter(dlg.Update,percent,_('Downloading model files...')))
    wx.CallAfter(self._finishInstallDialog,dlg,self._success,v)
    return
   if v.get('vekol_native'):
    from .vekol_install import install
    install(v,VOICES,_downloadPiperFile,lambda percent:wx.CallAfter(dlg.Update,percent,_('Downloading model files...')))
    wx.CallAfter(self._finishInstallDialog,dlg,self._success,v)
    return
   if v.get('ovoz_native'):
    from .ovoz_install import install
    install(v,VOICES,_downloadPiperFile,lambda percent:wx.CallAfter(dlg.Update,percent,_('Downloading model files...')))
    wx.CallAfter(self._finishInstallDialog,dlg,self._success,v)
    return
   if v.get('kale_tiny_native'):
    from .kale_tiny_install import install
    install(v,VOICES,_downloadPiperFile,lambda percent:wx.CallAfter(dlg.Update,percent,_('Downloading model files...')))
    wx.CallAfter(self._finishInstallDialog,dlg,self._success,v)
    return
   if v.get('pawp_native'):
    from .pawp_install import install
    install(v,VOICES,_downloadPiperFile,lambda percent:wx.CallAfter(dlg.Update,percent,_('Downloading model files...')))
    wx.CallAfter(self._finishInstallDialog,dlg,self._success,v)
    return
   if v.get('kale_native'):
    from .kale_install import install
    install(v,VOICES,_downloadPiperFile,lambda percent:wx.CallAfter(dlg.Update,percent,_('Downloading model files...')))
    wx.CallAfter(self._finishInstallDialog,dlg,self._success,v)
    return
   if v.get('qualified_language_backend'):
    from .language_backend_install import install
    install(v,VOICES,_downloadPiperFile,lambda percent:wx.CallAfter(dlg.Update,percent,_('Downloading model files...')))
    wx.CallAfter(self._finishInstallDialog,dlg,self._success,v)
    return
   if v.get('kokoro_streaming_native'):
    from .kokoro_streaming_install import install
    install(v,VOICES,_downloadPiperFile,lambda percent:wx.CallAfter(dlg.Update,percent,_('Downloading model files...')))
    wx.CallAfter(self._finishInstallDialog,dlg,self._success,v)
    return
   if v.get('leokani_native'):
    from .leokani_install import install
    install(v,VOICES,_downloadPiperFile,lambda percent:wx.CallAfter(dlg.Update,percent,_('Downloading model files...')))
    wx.CallAfter(self._finishInstallDialog,dlg,self._success,v)
    return
   if v.get('ghana_twi_native'):
    from .ghana_twi_install import install
    install(v,VOICES,SHARED,_downloadPiperFile,_safeExtractTar,lambda percent:wx.CallAfter(dlg.Update,percent,_('Downloading model files...')))
    wx.CallAfter(self._finishInstallDialog,dlg,self._success,v)
    return
   if v.get('arbo_mcu_native'):
    from .arbo_mcu_install import install
    install(v,VOICES,_downloadPiperFile,lambda percent:wx.CallAfter(dlg.Update,percent,_('Installing model...')))
    wx.CallAfter(self._finishInstallDialog,dlg,self._success,v)
    return
   if v.get('ema_lightning_native'):
    from .ema_lightning_install import install
    install(v,VOICES,_downloadPiperFile,lambda percent:wx.CallAfter(dlg.Update,percent,_('Downloading model files...')))
    wx.CallAfter(self._finishInstallDialog,dlg,self._success,v)
    return
   if v.get('vifasttts_native'):
    from .vifasttts_install import install
    install(v,VOICES,_downloadPiperFile,lambda percent:wx.CallAfter(dlg.Update,percent,_('Downloading model files...')))
    wx.CallAfter(self._finishInstallDialog,dlg,self._success,v)
    return
   if v.get('noa_native'):
    from .noa_install import install
    install(v,VOICES,_downloadPiperFile,lambda percent:wx.CallAfter(dlg.Update,percent,_('Downloading model files...')))
    wx.CallAfter(self._finishInstallDialog,dlg,self._success,v)
    return
   if v.get('model_archive'):
    self._installHosted(v,dlg)
    return
   if v.get('paradis_native'):
    from .paradis_install import install
    install(v,VOICES,lambda percent:wx.CallAfter(dlg.Update,percent,_('Downloading Kokoro files...')))
    wx.CallAfter(self._finishInstallDialog,dlg,self._success,v)
    return
   if v.get('phonon_native'):
    from .phonon_install import install
    install(v,VOICES,_downloadPiperFile,lambda percent:wx.CallAfter(dlg.Update,percent,_('Downloading model files...')))
    wx.CallAfter(self._finishInstallDialog,dlg,self._success,v)
    return
   if v.get('silero_native'):
    self._installSilero(v,dlg)
    return
   if v.get('native_pocket'):
    if v.get('africa_tts'):
     self._installAfricaTTS(v,dlg)
     return
    self._installNativePocket(v,dlg)
    return
   if v.get('lightweight_native'):
    from .lightweight_install import install
    install(v,VOICES,_downloadPiperFile,lambda percent:wx.CallAfter(dlg.Update,percent,_('Downloading model files...')))
    wx.CallAfter(self._finishInstallDialog,dlg,self._success,v)
    return
   if v.get('kitsune_native'):
    from .kitsune_install import install
    install(v,VOICES,_downloadPiperFile,lambda percent:wx.CallAfter(dlg.Update,percent,_('Downloading model files...')))
    wx.CallAfter(self._finishInstallDialog,dlg,self._success,v)
    return
   if v.get('tiny_voca_native'):
    from .tiny_voca_install import install
    install(v,VOICES,_downloadPiperFile,lambda percent:wx.CallAfter(dlg.Update,percent,_('Downloading model files...')))
    wx.CallAfter(self._finishInstallDialog,dlg,self._success,v)
    return
   if v.get('mesm_native'):
    from .mesm_install import install
    install(v,VOICES,_downloadPiperFile,lambda percent:wx.CallAfter(dlg.Update,percent,_('Downloading model files...')))
    wx.CallAfter(self._finishInstallDialog,dlg,self._success,v)
    return
   if v.get('linnet_native'):
    from .linnet_install import install
    install(v,VOICES,_downloadPiperFile,lambda percent:wx.CallAfter(dlg.Update,percent,_('Downloading model files...')))
    wx.CallAfter(self._finishInstallDialog,dlg,self._success,v)
    return
   if v.get('compact_tts_native'):
    from .compact_tts_install import install
    install(v,VOICES,_downloadPiperFile,lambda percent:wx.CallAfter(dlg.Update,percent,_('Downloading model files...')))
    wx.CallAfter(self._finishInstallDialog,dlg,self._success,v)
    return
   if v.get('kokoro_misaki_native'):
    self._installKokoroMisaki(v,dlg)
    return
   if v.get('tinytts_native'):
    self._installTinyTTS(v,dlg)
    return
   if v.get('kitten2_native'):
    from .kitten2_install import install
    install(v,VOICES,MODELS,SHARED,_downloadPiperFile,
      lambda percent:wx.CallAfter(dlg.Update,percent,_('Downloading model files...')))
    wx.CallAfter(self._finishInstallDialog,dlg,self._success,v)
    return
   if v.get('sanotts_native'):
    self._installSanoTTS(v,dlg)
    return
   if v.get('optispeech_native'):
    self._installOptiSpeech(v,dlg)
    return
   if v.get('glowtts_native'):
    self._installGlowTTS(v,dlg)
    return
   if v.get('fastpitch_native'):
    self._installFastPitch(v,dlg)
    return
   if v.get('matcha_fused_native'):
    self._installMatchaFused(v,dlg)
    return
   if v.get('mixer_tts_native'):
    self._installMixerTTS(v,dlg)
    return
   if v.get('nabra_sherpa'):
    self._installNabraSherpa(v,dlg)
    return
   if v.get('nabra_native'):
    self._installNabra(v,dlg)
    return
   if v.get('supra_native'):
    self._installSupra(v,dlg)
    return
   if v.get('vaniq_native'):
    self._installVaniq(v,dlg)
    return
   if v.get('phoonnx_native'):
    self._installPhoonnx(v,dlg)
    return
   if v.get('raw_piper'):
    self._installRawPiper(v,dlg)
    return
   japanese_readings = v['id'] == 'kokoro-multi-lang-v1_0-ja' and v['engine'] == 'Kokoro'
   if japanese_readings:
    from .provider_contracts import load
    japanese_contract = load('sonata_kokoro_japanese')
    wx.CallAfter(dlg.Update,0,_('Installing Japanese reading data...'))
    piper_assets.install_frontend(ADDON,SHARED,'japanese',_downloadPiperFile)
   VOICES.mkdir(parents=True,exist_ok=True)
   sharedModelId=v.get('shared_model_id')
   isProfile=bool(v.get('profile_only') and sharedModelId)
   modelDest=MODELS/sharedModelId.replace('/','_') if isProfile else VOICES/('catalog-'+v['id'].replace('/','_'))
   profileDest=VOICES/('catalog-'+v['id'].replace('/','_'))
   finalDest=profileDest
   # Build an ordinary archive replacement away from the working installation.
   # Existing profiles may continue sharing their immutable model store.
   if not isProfile:
    modelDest=finalDest.with_name(finalDest.name+'-installing')
    if modelDest.exists():shutil.rmtree(modelDest)
    if finalDest.exists():
     oldConfig=finalDest/'voice.json'
     oldMetadata=json.loads(oldConfig.read_text(encoding='utf-8')) if oldConfig.is_file() else {}
     if not catalog_update_available(v,oldMetadata,finalDest):shutil.copytree(finalDest,modelDest)

   # Migrate an old all-speakers Kokoro installation into the shared model
   # store. This avoids downloading the same large archive merely to add the
   # first language profile.
   if isProfile and not modelDest.exists():
    legacy=None
    for installed in readInstalledVoices():
     cfg=installed['config']
     if cfg.get('catalog_id')==sharedModelId and cfg.get('engine')=='kokoro':
      legacy=installed['folder']; break
    if legacy:
     MODELS.mkdir(parents=True,exist_ok=True)
     if modelDest.exists(): shutil.rmtree(modelDest)
     shutil.move(os.fspath(legacy),os.fspath(modelDest))
     oldConfig=modelDest/'voice.json'
     if oldConfig.exists(): oldConfig.unlink()

   if not modelDest.exists():
    with tempfile.TemporaryDirectory() as td:
     archive=Path(td)/'model.tar.bz2'
     req=urllib.request.Request(v['url'],headers={'User-Agent':'NVDA Sonata Sherpa Voices'})
     with network.urlopen(req,timeout=60) as src, open(archive,'wb') as out:
      total=int(src.headers.get('Content-Length') or 0); got=0
      while True:
       block=src.read(1024*256)
       if not block:break
       out.write(block); got+=len(block); pct=min(99,int(got*100/total)) if total else 0; wx.CallAfter(dlg.Update,pct,_('Downloaded {percent}%').format(percent=pct))
     wx.CallAfter(dlg.Update,99,_('Installing model...'))
     extract=Path(td)/'extract'; extract.mkdir()
     with tarfile.open(archive,'r:bz2') as tf:
      _safeExtractTar(tf,extract)
     dirs=[d for d in extract.iterdir() if d.is_dir()]; source=dirs[0] if len(dirs)==1 else extract
     modelDest.parent.mkdir(parents=True,exist_ok=True)
     if modelDest.exists():shutil.rmtree(modelDest)
     shutil.copytree(source,modelDest)

   dest=profileDest if isProfile else modelDest
   if isProfile:
    dest=profileDest.with_name(profileDest.name+'-installing')
    if dest.exists():shutil.rmtree(dest)
    dest.mkdir(parents=True)
   onnx=list(modelDest.rglob('*.onnx'))
   if not onnx:raise RuntimeError('Downloaded archive contains no ONNX model')
   model=next((x for x in onnx if x.name==v.get('model')),onnx[0])
   rel=lambda p: os.path.relpath(os.fspath(p),os.fspath(dest)).replace('\\','/') if p else None
   engine={'Kokoro':'kokoro','Kitten':'kitten','Matcha':'matcha','Supertonic':'supertonic','PocketTTS':'pocket','Melo':'vits','Inflect':'vits'}.get(v['engine'],'vits')
   languageCode=v.get('lang') or ('en_US' if 'English' in v['language'] else 'und')
   config={'catalog_id':v['id'],'catalog_engine':v['engine'],'engine':engine,'id':v['id'],'name':v['name'],'display_language':v.get('language','Unknown'),'language':languageCode.replace('-','_'),'quality':v.get('quality','standard'),'model':rel(model)}
   if v.get('languages'):
    config['languages']=[str(lang).replace('-','_') for lang in v['languages']]
   if sharedModelId: config['shared_model_id']=sharedModelId

   for extra in v.get('extra_files', []):
    extra_name=extra['name']; extra_dest=modelDest/extra_name
    if not extra_dest.exists():
     req=urllib.request.Request(extra['url'],headers={'User-Agent':'NVDA Sonata Sherpa Voices'})
     with network.urlopen(req,timeout=60) as src, open(extra_dest,'wb') as out:
      shutil.copyfileobj(src,out,1024*256)

   def find(name):
    xs=list(modelDest.rglob(name)); return rel(xs[0]) if xs else name

   sharedData=shared_espeak.share_extracted_data(modelDest,dest,SHARED)
   if sharedData is None:
    sharedData=shared_espeak.configured_relative_path(modelDest,dest)
   if sharedData is None and (v.get('data_dir')=='espeak-ng-data' or (isProfile and engine=='kokoro')):
    sharedData=shared_espeak.shared_relative_path(dest,SHARED)

   if engine=='kokoro':
    if japanese_readings:config['components']={japanese_contract.COMPONENT:japanese_contract.VERSION}
    speakerNames=v.get('speaker_names',[])
    speakerIds=v.get('speaker_ids') or list(range(len(speakerNames)))
    speakers={str(speakerId):name for speakerId,name in zip(speakerIds,speakerNames)}
    defaultSpeaker=speakerIds[0] if speakerIds else 0
    config.update({'voices':find('voices.bin'),'tokens':find('tokens.txt'),'data_dir':sharedData or find('espeak-ng-data'),'lexicon':[x for x in [find('lexicon-us-en.txt'),find('lexicon-zh.txt')] if (dest/x).exists() or (modelDest/x).exists()],'lang':v.get('lang','en-us'),'speakers':speakers,'default_speaker':defaultSpeaker})
    # Sherpa's multilingual Kokoro packages include Chinese normalization
    # rules separately from the acoustic model.  They are required for dates,
    # numbers, and telephone strings, but should not run for other profiles.
    if str(v.get('lang','')).replace('_','-').split('-',1)[0].casefold()=='zh':
     config['rule_fsts']=[find(x) for x in ('phone-zh.fst','date-zh.fst','number-zh.fst') if list(modelDest.rglob(x))]
   elif engine=='kitten':
    config.update({'voices':find('voices.bin'),'tokens':find('tokens.txt'),'data_dir':sharedData or find('espeak-ng-data'),'speakers':{str(i):n for i,n in enumerate(v.get('speaker_names',[]))},'default_speaker':0})
   elif engine=='pocket':
    refs=[]
    for ref in v.get('reference_voices',[]):
     path=find(ref['file'])
     if not (dest/path).exists() and not (modelDest/ref['file']).exists(): raise RuntimeError('PocketTTS reference voice is missing: '+ref['file'])
     refs.append({'name':ref['name'],'file':path})
    config.update({'lm_flow':find(v.get('lm_flow','lm_flow.int8.onnx')),'lm_main':find(v.get('lm_main','lm_main.int8.onnx')),'encoder':find(v.get('encoder','encoder.onnx')),'decoder':find(v.get('decoder','decoder.int8.onnx')),'text_conditioner':find(v.get('text_conditioner','text_conditioner.onnx')),'vocab_json':find(v.get('vocab_json','vocab.json')),'token_scores_json':find(v.get('token_scores_json','token_scores.json')),'voice_embedding_cache_capacity':50,'reference_voices':refs,'speakers':{str(i):x['name'] for i,x in enumerate(refs)},'default_speaker':0})
   elif engine=='supertonic':
    speakerNames=v.get('speaker_names') or ['Speaker 1']
    config.update({'duration_predictor':find(v.get('duration_predictor','duration_predictor.int8.onnx')),'text_encoder':find(v.get('text_encoder','text_encoder.int8.onnx')),'vector_estimator':find(v.get('vector_estimator','vector_estimator.int8.onnx')),'vocoder':find(v.get('vocoder','vocoder.int8.onnx')),'tts_json':find(v.get('tts_json','tts.json')),'unicode_indexer':find(v.get('unicode_indexer','unicode_indexer.bin')),'voice_style':find(v.get('voice_style','voice.bin')),'num_steps':int(v.get('num_steps',5)),'lang':v.get('lang','en'),'languages':[str(lang).replace('-','_') for lang in v.get('languages',[])],'language_variants':v.get('language_variants',{}),'speakers':{str(i):name for i,name in enumerate(speakerNames)},'default_speaker':0})
   elif engine=='matcha':
    config.update({'acoustic_model':find(v.get('acoustic_model','model-steps-3.onnx')),'vocoder':find(v.get('vocoder','vocos-22khz-univ.onnx')),'tokens':find(v.get('tokens','tokens.txt')),'language':v.get('lang','und'),'display_language':v.get('language','Unknown'),'speakers':{'0':'default'},'default_speaker':0})
    if v.get('lexicon'): config['lexicon']=find(v['lexicon'])
    if v.get('data_dir'): config['data_dir']=sharedData or find(v['data_dir'])
    config['rule_fsts']=[find(x) for x in v.get('rule_fsts',[]) if list(modelDest.rglob(x))]
    config['rule_fars']=[find(x) for x in v.get('rule_fars',[]) if list(modelDest.rglob(x))]
   else:
    for key,name in [('tokens','tokens.txt'),('lexicon','lexicon.txt')]:
     xs=list(modelDest.rglob(name))
     if xs:config[key]=rel(xs[0])
    if sharedData:
     config['data_dir']=sharedData
    else:
     xs=list(modelDest.rglob('espeak-ng-data'))
     if xs:config['data_dir']=rel(xs[0])
    ruleNames=v.get('rule_fsts') or [x for x in ('phone.fst','date.fst','number.fst') if list(modelDest.rglob(x))]
    farNames=v.get('rule_fars') or [x.name for x in modelDest.rglob('*.far')]
    config['rule_fsts']=[find(x) for x in ruleNames if list(modelDest.rglob(x))]
    config['rule_fars']=[find(x) for x in farNames if list(modelDest.rglob(x))]
    speakerNames=v.get('speaker_names') or []
    if speakerNames:
     speakerIds=v.get('speaker_ids') or list(range(len(speakerNames)))
     speakers={str(speakerId):name for speakerId,name in zip(speakerIds,speakerNames)}
     config.update({'speakers':speakers,'default_speaker':speakerIds[0]})
   (dest/'voice.json').write_text(json.dumps(config,indent=2),encoding='utf-8')
   promote_model_staging(dest,finalDest)
   wx.CallAfter(self._finishInstallDialog,dlg,self._success,v)
  except Exception as ex:
   log.exception('Failed to install sherpa voice')
   wx.CallAfter(self._finishInstallDialog,dlg,self._installFailed,v,ex)

 def _installHosted(self,v,dlg):
  """Normal catalog download; exact archive/member hashes and retained licences."""
  from .hosted_archive import prepared,local_item
  shared=MODELS/('silero-'+v['shared_model_id']) if v.get('silero_native') else None
  with prepared(v,_downloadPiperFile,shared_root=shared) as source:
   if v.get('silero_native'):
    item=local_item(v,source)
    self._installSilero(item,dlg)
    return
   if v.get('steer_hosted'):
    from .steer_install import install
    install(v,source,VOICES,lambda percent:wx.CallAfter(dlg.Update,percent,_('Installing verified model files...')))
   else:
    dest=VOICES/('catalog-'+v['id'])
    VOICES.mkdir(parents=True,exist_ok=True)
    staging=Path(tempfile.mkdtemp(prefix=dest.name+'-',suffix='-installing',dir=VOICES))
    try:
     for asset in v['files']:
      target=staging/asset['path']
      target.parent.mkdir(parents=True,exist_ok=True)
      shutil.copy2(source/asset['path'],target)
     data={'catalog_id':v['id'],'catalog_engine':v['engine'],'id':v['id'],
       'name':v['name'],'display_language':v['language'],'language':v['lang'].replace('-','_'),
       'quality':v['quality'],'speakers':{'0':'Default voice'},'default_speaker':0,
       'model_revision':v['model_revision'],'license':v['license'],'source':v['source'],
       'model_archive':v['model_archive']}
     if v.get('phonon_public_hosted'):
      from .phonon_public_install import configure
      data.update(configure(staging,v))
     elif v.get('phonon_compact_hosted'):
      from .phonon_compact_install import configure
      data.update(configure(staging,v))
     elif v.get('ito_hosted'):
      data.update(engine='ito',model='model.bin',sample_rate=24000,chunk_frames=4,activation_bits=8)
      data['speakers']={'0':v['name']}
     elif v.get('supra_native'):
      from .supra_catalog import SUPRA_PENDING
      metadata=json.loads((staging/'config.json').read_text('utf-8'))
      if metadata.get('sample_rate')!=24000 or metadata.get('model_type')!='supratts' or metadata.get('params')!=1031754:
       raise ValueError('Unsupported Supra model configuration')
      data.update(engine='phoonnx',pipeline='supra_onnx',sample_rate=24000,model='duration.onnx',
        supra_files={a['path']:a['sha256'] for a in v['files'] if a['path'] in SUPRA_PENDING['required_files']},components={'supra_onnx':1})
     elif v.get('ninada_hosted'):
      data.update(engine='phoonnx',pipeline='ninada_onnx',sample_rate=24000,
        model='encoder.onnx',ninada_files=v['files'])
      data['speakers']={'0':v['name']}
     elif v.get('inflect_v3_hosted'):
      from .inflect_install import configure as configure_inflect
      data.update(configure_inflect(v,staging))
     elif v.get('aurora_hosted'):
      metadata=json.loads((staging/'bundle.json').read_text('utf-8'))
      if metadata['config']['sr']!=22050 or len(metadata['symbols'])!=79:
       raise ValueError('Unsupported Aurora model configuration')
      data.update(engine='phoonnx',pipeline='aurora_onnx',sample_rate=22050,model='encoder.onnx',
        aurora_files=v['files'],components={'aurora_onnx':1})
     else:
      raise ValueError('Unknown hosted model backend')
     (staging/'voice.json').write_text(json.dumps(data,indent=2),encoding='utf-8')
     promote_model_staging(staging,dest)
    finally:
     if staging.exists():shutil.rmtree(staging)
  wx.CallAfter(dlg.Update,100,_('Voice installed'))
  wx.CallAfter(self._finishInstallDialog,dlg,self._success,v)

 def _installSilero(self,v,dlg):
  from .silero_catalog import validate_item
  validate_item(v)
  VOICES.mkdir(parents=True,exist_ok=True); MODELS.mkdir(parents=True,exist_ok=True)
  modelRoot=MODELS/('silero-'+v['shared_model_id'])
  dest=VOICES/('catalog-'+v['id'])
  # Shared assets are content-verified and installed individually with atomic
  # replacement. Never remove another language profile's complete model.
  for index,asset in enumerate(v['files']):
   target=modelRoot/asset['path']
   target.parent.mkdir(parents=True,exist_ok=True)
   if not target.resolve().is_relative_to(modelRoot.resolve()):raise ValueError('Silero asset escapes model storage')
   if target.is_file():
    with target.open('rb') as stream:existingHash=hashlib.file_digest(stream,'sha256').hexdigest()
    if existingHash==asset['sha256']:continue
   wx.CallAfter(dlg.Update,min(90,int(90*index/max(1,len(v['files'])))),_('Downloading model files...'))
   descriptor,tempName=tempfile.mkstemp(prefix='silero-',suffix='.part',dir=target.parent)
   try:
    request=urllib.request.Request(asset['url'],headers={'User-Agent':'NVDA Sonata Sherpa Voices'})
    with os.fdopen(descriptor,'wb') as out,network.urlopen(request,timeout=180) as src:
     shutil.copyfileobj(src,out,1024*1024)
    with open(tempName,'rb') as stream:digest=hashlib.file_digest(stream,'sha256').hexdigest()
    if digest!=asset['sha256']:raise ValueError('Silero asset checksum mismatch: '+asset['path'])
    os.replace(tempName,target)
   finally:
    if os.path.exists(tempName):os.unlink(tempName)
  dest.mkdir(parents=True,exist_ok=True)
  runtimeHash=next(x['sha256'] for x in v['files'] if x['path']=='runtime.py')
  rel=os.path.relpath(modelRoot,dest).replace('\\','/')
  voice={'id':v['id'],'catalog_id':v['id'],'engine':'silero','catalog_engine':'Silero',
   'name':v['name'],'language':v['lang'],'display_language':v['language'],'quality':'ONNX FP32',
   'model_dir':rel,'shared_model_id':'silero-'+v['shared_model_id'],'shared_model_path':rel,
   'runtime_sha256':runtimeHash,'lower_memory':True,'speakers':v['voice_ids'],
   'default_speaker':min(map(int,v['voice_ids'])),'indic_romanization':bool(v.get('indic_romanization')),
   'license':v['license'],'source':v['source'],'model_revision':v.get('model_revision','')}
  descriptor,tempName=tempfile.mkstemp(prefix='voice-',suffix='.part',dir=dest)
  try:
   with os.fdopen(descriptor,'w',encoding='utf-8') as stream:json.dump(voice,stream,indent=2,ensure_ascii=False)
   os.replace(tempName,dest/'voice.json')
  finally:
   if os.path.exists(tempName):os.unlink(tempName)
  wx.CallAfter(self._finishInstallDialog,dlg,self._success,v)

 def _installSupra(self,v,dlg):
  """Model-only downloads; bundled frontend and verified shared pronunciation data."""
  from .supra_catalog import SUPRA_PENDING
  import re
  assets=v.get('files',[])
  required=set(SUPRA_PENDING['required_files'])
  if (not v.get('model_revision') or len(assets)!=len(required)
      or {a.get('path') for a in assets}!=required):
   raise ValueError('Incomplete Supra installation contract')
  for asset in assets:
   if (not re.fullmatch('[0-9a-f]{64}',str(asset.get('sha256','')))
       or not asset.get('url') or not str(asset['url']).startswith(('https://','file:///'))):
    raise ValueError('Supra needs pinned model assets and verified download URLs')
  VOICES.mkdir(parents=True,exist_ok=True)
  dest=VOICES/('catalog-'+v['id'])
  staging=dest.with_name(dest.name+'-installing')
  if staging.exists():shutil.rmtree(staging)
  staging.mkdir(parents=True)
  try:
   for index,asset in enumerate(assets):
    wx.CallAfter(dlg.Update,index*100//len(assets),_('Downloading model files...'))
    _downloadPiperFile(asset['url'],staging/asset['path'],asset['sha256'])
   config={'catalog_id':v['id'],'catalog_engine':v['engine'],'engine':'phoonnx',
     'pipeline':'supra_onnx','id':v['id'],'name':v['name'],'display_language':v['language'],
     'language':v['lang'].replace('-','_'),'quality':v['quality'],'sample_rate':24000,
     'model':'duration.onnx','supra_files':{a['path']:a['sha256'] for a in assets},
     'speakers':{'0':'Default voice'},'default_speaker':0,
     'model_revision':v['model_revision'],'components':{'supra_onnx':1},
     'license':v['license'],'source':v['source']}
   (staging/'voice.json').write_text(json.dumps(config,indent=2),encoding='utf-8')
   # Validate metadata before replacing a working model. Graph input checks and
   # actual inference are helper-only; never import NumPy/ORT into NVDA here.
   metadata=json.loads((staging/'config.json').read_text(encoding='utf-8'))
   if metadata.get('sample_rate')!=24000 or metadata.get('model_type')!='supratts' or metadata.get('params')!=1031754:
    raise ValueError('Unsupported Supra model configuration')
   promote_model_staging(staging,dest)
  except Exception:
   if staging.exists():shutil.rmtree(staging)
   raise
  wx.CallAfter(dlg.Update,100,_('Voice installed'))
  wx.CallAfter(self._finishInstallDialog,dlg,self._success,v)

 def _installVaniq(self,v,dlg):
  """Install the pinned official Vaniq graph with its exact frontend contract."""
  VOICES.mkdir(parents=True,exist_ok=True)
  dest=VOICES/('catalog-'+v['id'])
  staging=dest.with_name(dest.name+'-installing')
  if staging.exists():shutil.rmtree(staging)
  staging.mkdir(parents=True)
  try:
   for index,asset in enumerate(v['files']):
    name=asset['path']
    if Path(name).name!=name or not asset.get('sha256'):
     raise ValueError('Invalid Vaniq asset contract')
    wx.CallAfter(dlg.Update,index*20,_('Downloading model files...'))
    _downloadPiperFile(asset['url'],staging/name,asset['sha256'])
   config={'catalog_id':v['id'],'catalog_engine':v['engine'],'engine':'phoonnx',
     'pipeline':'vaniq_vits','id':v['id'],'name':v['name'],'display_language':v['language'],
     'language':v['lang'].replace('-','_'),'quality':v['quality'],'sample_rate':24000,
     'model':'model.onnx','model_sha256':v['files'][0]['sha256'],
     'model_config':'config.json','model_config_sha256':v['files'][1]['sha256'],
     'speakers':{'0':'Default voice'},'default_speaker':0,
     'model_revision':v['model_revision'],'components':{'vaniq_vits':1},
     'license':v['license'],'source':v['source']}
   (staging/'voice.json').write_text(json.dumps(config,indent=2),encoding='utf-8')
   promote_model_staging(staging,dest)
  except Exception:
   if staging.exists():shutil.rmtree(staging)
   raise
  wx.CallAfter(dlg.Update,100,_('Voice installed'))
  wx.CallAfter(self._finishInstallDialog,dlg,self._success,v)

 def _installPhoonnx(self,v,dlg):
  """Install a Phoonnx voice and share identical acoustic-model files."""
  VOICES.mkdir(parents=True,exist_ok=True); MODELS.mkdir(parents=True,exist_ok=True)
  sharedId=v.get('shared_model_id') or v['id']
  modelRoot=MODELS/('phoonnx-'+sharedId.replace('/','_'))
  dest=VOICES/('catalog-'+v['id'].replace('/','_'))
  staging=dest.with_name(dest.name+'-installing')
  if staging.exists(): shutil.rmtree(staging)
  staging.mkdir(parents=True)
  try:
   german=_coquiGermanFrontend() if v.get('coqui_de_frontend') else None
   if german: german.validate_offer(v)
   vctk=_coquiVctkFrontend() if v.get('coqui_vctk_frontend') else None
   if vctk:vctk.validate_offer(v)
   catalan=_coquiCatalanFrontend() if v.get('coqui_ca_frontend') else None
   if catalan:catalan.validate_offer(v)
   downloads=[('model.onnx',v['model_url']),('config.json',v['config_url'])]
   if v.get('model_card_url'):downloads.append(('MODEL-CARD.md',v['model_card_url']))
   expectedHashes={'model.onnx':v.get('model_sha256'),'config.json':v.get('model_config_sha256'),'MODEL-CARD.md':v.get('model_card_sha256')}
   if v.get('dictionary_url'): downloads.append(('dictionary',v['dictionary_url']))
   stressRoot=MODELS/'phoonnx-russian-stress'
   if v.get('stress_urls'):
    stressRoot.mkdir(parents=True,exist_ok=True)
    downloads.extend((os.fspath(Path('..')/'phoonnx-russian-stress'/name),url) for name,url in v['stress_urls'].items())
   modelRoot.mkdir(parents=True,exist_ok=True)
   for index,(name,url) in enumerate(downloads):
    target=(modelRoot/name).resolve()
    if not target.exists() or target.stat().st_size==0:
     wx.CallAfter(dlg.Update,min(85,10+index*25),_('Downloading model files...'))
     partial=target.with_suffix(target.suffix+'.part')
     req=urllib.request.Request(url,headers={'User-Agent':'NVDA Sonata Sherpa Voices'})
     with network.urlopen(req,timeout=180) as src, open(partial,'wb') as out: shutil.copyfileobj(src,out,1024*1024)
     if expectedHashes.get(name):
      with partial.open('rb') as stream:
       if hashlib.file_digest(stream,'sha256').hexdigest()!=expectedHashes[name]:raise RuntimeError('Phoonnx asset checksum mismatch: '+name)
     os.replace(partial,target)
    if expectedHashes.get(name):
     with target.open('rb') as stream:
      if hashlib.file_digest(stream,'sha256').hexdigest()!=expectedHashes[name]:raise RuntimeError('Cached Phoonnx asset checksum mismatch: '+name)
   if v.get('style_url'):
    styleName=v.get('style_name') or 'style.bin'; styleTarget=staging/styleName
    req=urllib.request.Request(v['style_url'],headers={'User-Agent':'NVDA Sonata Sherpa Voices'})
    with network.urlopen(req,timeout=120) as src, open(styleTarget,'wb') as out: shutil.copyfileobj(src,out,1024*1024)
    if v.get('style_sha256'):
     with styleTarget.open('rb') as stream:
      if hashlib.file_digest(stream,'sha256').hexdigest()!=v['style_sha256']:raise RuntimeError('Phoonnx speaker bank checksum mismatch')
   rel=lambda p:os.path.relpath(os.fspath(p),os.fspath(staging)).replace('\\','/')
   config={'catalog_id':v['id'],'catalog_engine':v['engine'],'engine':'phoonnx','id':v['id'],'name':v['name'],'display_language':v['language'],'language':v['lang'].replace('-','_'),'quality':v['quality'],'model':rel(modelRoot/'model.onnx'),'model_config':rel(modelRoot/'config.json'),'phoneme_type':v['phoneme_type'],'alphabet':v['alphabet'],'speakers':{'0':'Default speaker'},'default_speaker':0,'shared_model_id':sharedId,'shared_model_path':rel(modelRoot)}
   if v.get('speaker_name'):config['speakers']={'0':v['speaker_name']}
   if v.get('model_revision'):config['model_revision']=v['model_revision']
   if vctk:
    config['speakers']=vctk.speakers()
    config['speaker_map_source_sha256']=vctk.SOURCE_MAP_SHA
   if catalan:
    config['speakers']=catalan.speakers()
    config['speaker_map_source_sha256']=catalan.SOURCE_MAP_SHA
   if v.get('dictionary_url'): config['dictionary']=rel(modelRoot/'dictionary')
   if v.get('stress_urls'): config['stress_model']=rel(stressRoot)
   if v.get('style_url'): config['style']=v.get('style_name') or 'style.bin'
   if v.get('lowercase_text'): config['lowercase_text']=True
   if german:
    dataRoot=self._ensureGruutLanguage('de',dlg)/'gruut_lang_de'
    frontendRoot=german.install_resources(modelRoot,_downloadPiperFile,dataRoot)
    config['coqui_de_resources']=rel(frontendRoot)
    config['coqui_de_data']=rel(dataRoot)
   (staging/'voice.json').write_text(json.dumps(config,indent=2),encoding='utf-8')
   promote_model_staging(staging,dest)
  except Exception:
   if staging.exists(): shutil.rmtree(staging)
   raise
  wx.CallAfter(dlg.Update,100,_('Voice installed'))
  wx.CallAfter(self._finishInstallDialog,dlg,self._success,v)

 def _installRawPiper(self,v,dlg):
  """Install a verified upstream Piper ONNX/config pair for Sherpa."""
  VOICES.mkdir(parents=True,exist_ok=True)
  dest=VOICES/('catalog-'+v['id'].replace('/','_'))
  staging=dest.with_name(dest.name+'-installing')
  if staging.exists(): shutil.rmtree(staging)
  staging.mkdir(parents=True)
  try:
   downloads=(
     ('model.onnx',v['model_url'],_('Downloading Piper model...')),
     ('model.onnx.json',v['config_url'],_('Downloading Piper configuration...')),
   )
   for i,(name,url,status) in enumerate(downloads):
    wx.CallAfter(dlg.Update,i*40,status)
    target=staging/name
    expected=v.get('model_sha256' if name == 'model.onnx' else 'model_config_sha256')
    if v.get('hebrew_frontend') and not expected:
     raise RuntimeError('The Hebrew Piper asset must have a pinned checksum')
    _downloadPiperFile(url,target,expected)
   model=staging/'model.onnx'
   if model.stat().st_size < 1024*1024:
    raise RuntimeError('The downloaded Piper model is unexpectedly small')
   piperConfig=json.loads((staging/'model.onnx.json').read_text(encoding='utf-8'))
   frontend=_rawPiperFrontend(v,piperConfig)
   speakerCount=int(piperConfig.get('num_speakers') or 1)
   if speakerCount<1: raise RuntimeError('The Piper speaker count is invalid')
   speakerNames={str(int(value)):str(name) for name,value in (piperConfig.get('speaker_id_map') or {}).items()}
   speakers={str(i):speakerNames.get(str(i),f'Speaker {i+1}' if speakerCount>1 else 'Default speaker') for i in range(speakerCount)}
   phonemes=piperConfig.get('phoneme_id_map')
   if not isinstance(phonemes,dict) or not phonemes:
    raise RuntimeError('The Piper configuration has no phoneme ID map')
   aliases=_rawPiperAliasPairs(v,piperConfig,frontend,model,staging/'model.onnx.json')
   tokenRows=[]
   usedIds={}
   for token,ids in phonemes.items():
    if not isinstance(token,str) or '\r' in token or '\n' in token:
     raise RuntimeError('The Piper configuration contains an invalid phoneme token')
    if not isinstance(ids,list) or len(ids)!=1:
     raise RuntimeError('The Piper configuration contains an unsupported phoneme mapping')
    tokenId=int(ids[0])
    if tokenId < 0 or (tokenId in usedIds and frontend != 'pinyin'
                      and aliases.get(token)!=(usedIds[tokenId],tokenId)):
     raise RuntimeError('The Piper configuration contains duplicate phoneme IDs')
    usedIds.setdefault(tokenId,token); tokenRows.append((tokenId,token))
   tokenRows.sort()
   if sorted(usedIds) != list(range(len(usedIds))):
    raise RuntimeError('The Piper phoneme IDs are not contiguous')
   (staging/'tokens.txt').write_text(
    ''.join(f'{token} {tokenId}\n' for tokenId,token in tokenRows),
    encoding='utf-8',
   )
   if v.get('model_card_url'):
    _downloadPiperFile(v['model_card_url'],staging/'MODEL_CARD',v.get('model_card_sha256'))
   if frontend in ('japanese','thai','lithuanian','text','pinyin') or (frontend=='espeak' and any(len(token)>1 for token in phonemes)):
    frontendPath,frontendHash=(piper_assets.install_frontend(ADDON,SHARED,frontend,_downloadPiperFile)
                               if frontend not in ('espeak','text') else (None,None))
    sampleRate=int((piperConfig.get('audio') or {}).get('sample_rate') or 0)
    if sampleRate<=0: raise RuntimeError('The Piper model has no valid sample rate')
    installedHashes={}
    for name in ('model.onnx','model.onnx.json'):
     with (staging/name).open('rb') as stream:
      installedHashes[name]=hashlib.file_digest(stream,'sha256').hexdigest()
    voiceConfig={
     'catalog_id':v['id'],'catalog_engine':'VITS / Piper','engine':'phoonnx',
     'pipeline':'piper_native','phoneme_type':frontend,
     'id':v['id'],'name':v['name'],'display_language':v.get('language','Unknown'),
     'language':str(v.get('lang') or 'und').replace('-','_'),'quality':v.get('quality','medium'),
     'model':'model.onnx','model_sha256':installedHashes['model.onnx'],
     'model_config':'model.onnx.json','model_config_sha256':installedHashes['model.onnx.json'],
     'piper_frontend_path':os.path.relpath(frontendPath,staging).replace('\\','/') if frontendPath else None,
     'piper_frontend_sha256':frontendHash,
     'sample_rate':sampleRate,'speakers':speakers,'default_speaker':0,
     'model_revision':v.get('model_revision'),'components':{'piper_raw':1},
     'license':v.get('license',''),'source':v.get('source',''),
    }
    (staging/'voice.json').write_text(json.dumps(voiceConfig,indent=2),encoding='utf-8')
    promote_model_staging(staging,dest)
    wx.CallAfter(dlg.Update,100,_('Piper voice installed'))
    wx.CallAfter(self._finishInstallDialog,dlg,self._success,v)
    return
   if frontend == 'hebrew':
    if len(tokenRows) != 166 or piperConfig.get('num_speakers') != 1:
     raise RuntimeError('The Hebrew model requires the single-speaker 166-token contract')
    sampleRate=int((piperConfig.get('audio') or {}).get('sample_rate') or 0)
    if sampleRate <= 0:
     raise RuntimeError('The Piper configuration has no valid sample rate')
    files=v.get('frontend_files') or []
    if {item.get('name') for item in files} != {'nakdimon.onnx','MODEL_CARD'} or len(files) != 2:
     raise RuntimeError('The Hebrew frontend file inventory is incomplete')
    for item in files:
     if not item.get('sha256'):
      raise RuntimeError('The Hebrew frontend asset must have a pinned checksum')
     _downloadPiperFile(item['url'],staging/item['name'],item['sha256'])
    nakdimon=next(item for item in files if item['name']=='nakdimon.onnx')
    voiceConfig={
     'catalog_id':v['id'],'catalog_engine':'VITS / Piper','engine':'phoonnx',
     'pipeline':'piper_hebrew','phoneme_type':'hebrew',
     'id':v['id'],'name':v['name'],'display_language':v.get('language','Hebrew'),
     'language':'he_IL','quality':v.get('quality','medium'),
     'model':'model.onnx','model_sha256':v['model_sha256'],
     'model_config':'model.onnx.json','model_config_sha256':v['model_config_sha256'],
     'nakdimon':'nakdimon.onnx','nakdimon_sha256':nakdimon['sha256'],
     'sample_rate':sampleRate,'speakers':{'0':'Default speaker'},'default_speaker':0,
     'license':v.get('license',''),'source':v.get('source',''),
    }
    (staging/'voice.json').write_text(json.dumps(voiceConfig,indent=2),encoding='utf-8')
    promote_model_staging(staging,dest)
    wx.CallAfter(dlg.Update,100,_('Piper voice installed'))
    wx.CallAfter(self._finishInstallDialog,dlg,self._success,v)
    return
   wx.CallAfter(dlg.Update,85,_('Preparing shared eSpeak data...'))
   try:
    sharedData=shared_espeak.shared_relative_path(staging,SHARED)
   except Exception:
    with tempfile.TemporaryDirectory() as td:
     archive=Path(td)/'espeak-ng-data.tar.bz2'
     req=urllib.request.Request(SHERPA_ESPEAK_DATA_URL,headers={'User-Agent':'NVDA Sonata Sherpa Voices'})
     with network.urlopen(req,timeout=120) as src, open(archive,'wb') as out:
      shutil.copyfileobj(src,out,1024*1024)
     extracted=Path(td)/'extract'; extracted.mkdir()
     with tarfile.open(archive,'r:bz2') as tf:
      _safeExtractTar(tf,extracted)
     sharedData=shared_espeak.share_extracted_data(extracted,staging,SHARED)
     if not sharedData:
      raise RuntimeError('The shared eSpeak archive contains no usable data')
   sampleRate=int((piperConfig.get('audio') or {}).get('sample_rate') or 0)
   if sampleRate <= 0:
    raise RuntimeError('The Piper configuration has no valid sample rate')
   languageCode=str(v.get('lang') or (piperConfig.get('language') or {}).get('code') or 'und')
   espeakVoice=str((piperConfig.get('espeak') or {}).get('voice') or languageCode)
   _appendOnnxMetadata(model,{
    'sample_rate':sampleRate,
    'n_speakers':int(piperConfig.get('num_speakers') or 1),
    'model_type':'vits',
    'comment':'piper',
    'language':languageCode,
    'voice':espeakVoice,
    'has_espeak':1,
   })
   config={
    'catalog_id':v['id'],'catalog_engine':'VITS / Piper','engine':'vits',
    'id':v['id'],'name':v['name'],'display_language':v.get('language','Unknown'),
    'language':languageCode.replace('-','_'),'quality':v.get('quality','Community'),
    'model':'model.onnx','tokens':'tokens.txt','data_dir':sharedData,
    'sample_rate':sampleRate,'speakers':speakers,'default_speaker':0,
    'model_revision':v.get('model_revision'),'components':{'piper_raw':1},
    'license':v.get('license',''),'source':v.get('source',''),
   }
   (staging/'voice.json').write_text(json.dumps(config,indent=2),encoding='utf-8')
   promote_model_staging(staging,dest)
  except Exception:
   if staging.exists(): shutil.rmtree(staging)
   raise
  wx.CallAfter(dlg.Update,100,_('Piper voice installed'))
  wx.CallAfter(self._finishInstallDialog,dlg,self._success,v)
 def _installNativePocket(self,v,dlg):
  VOICES.mkdir(parents=True,exist_ok=True)
  dest=VOICES/('catalog-'+v['id'].replace('/','_'))
  previous=[dest]
  if v.get('upgrade_source_folder'):previous.append(Path(v['upgrade_source_folder']))
  upgrading=any((folder/'voice.json').is_file() for folder in previous)
  staging=dest.with_name(dest.name+'-installing')
  if staging.exists(): shutil.rmtree(staging)
  modelDir=staging/'onnx'; voicesDir=staging/'voices'
  modelDir.mkdir(parents=True); voicesDir.mkdir(parents=True)
  try:
   if v.get('pocket_english_upgrade'):
    from . import pocket_english_upgrade
    import synthDriverHandler
    previousRoot=Path(v.get('upgrade_source_folder')or dest)
    pocket_english_upgrade.require_inactive(previousRoot,synthDriverHandler.getSynth)
    legacy=Path(globalVars.appArgs.configPath)/'pocket_tts'/'voices'
    pocket_english_upgrade.install(ADDON,staging,previousRoot,v,_downloadPiperFile,legacy_library=legacy)
    promote_model_staging(staging,dest,v.get('upgrade_source_folder'))
    wx.CallAfter(dlg.Update,100,_('PocketTTS voice installed'))
    wx.CallAfter(self._finishInstallDialog,dlg,self._success,v)
    return
   folders={}
   localDecoder=pocket_sizes.fastdec(ADDON) if v.get('english_sizes') else None
   if v.get('mandarin_4l'):
    for asset in v['mandarin_4l']['files']:
     _downloadPiperFile(asset['url'],modelDir/asset['name'],asset['sha256'])
     if (modelDir/asset['name']).stat().st_size!=asset['bytes']:
      raise ValueError('Mandarin model asset size mismatch')
    (modelDir/'bundle.json').write_text(json.dumps(v['mandarin_4l']['bundle'],ensure_ascii=False,indent=2),encoding='utf-8')
   elif v.get('pocket_routes'):
    folders=pocket_routes.install(staging,v['pocket_routes'],_downloadPiperFile)
    primary='fast' if 'fast' in folders else 'standard'
    modelDir=staging/folders[primary]
   else:
    repo=v['repo_url'].rstrip('/')
    files=list(v.get('model_files') or [])
    total=max(1,len(files))
    for i,remote in enumerate(files):
     wx.CallAfter(dlg.Update,int(i*80/total),_('Downloading {name}...').format(name=Path(remote).name))
     target=modelDir/Path(remote).name
     if localDecoder and localDecoder.reuse_file(previous,'onnx/'+Path(remote).name,target,
       v.get('model_files_sha256',{}).get(Path(remote).name)):
      continue
     req=urllib.request.Request(f'{repo}/{remote}',headers={'User-Agent':'NVDA Sonata Sherpa Voices'})
     with network.urlopen(req,timeout=180) as src, open(target,'wb') as out:
      shutil.copyfileobj(src,out,1024*1024)
   if localDecoder:
    localDecoder.copy_decoder(ADDON,modelDir,'cpp_original')
   preserve_pocket_user_files(dest/'voices',voicesDir)
   if v.get('upgrade_source_folder'):
    preserve_pocket_user_files(Path(v['upgrade_source_folder'])/'voices',voicesDir)
   def createEncoder():
    # Only raw reference starters need inference. Keep ordinary manager import
    # and saved-state installation free of NumPy/ONNX initialization.
    synthPath=str(ADDON/'synthDrivers'); libsPath=str(ADDON/'libs')
    for path in (synthPath,libsPath):
     if path not in sys.path:sys.path.insert(0,path)
    from sonata_sherpa.pocket_cpp_engine import create_pocket_engine
    return create_pocket_engine(models_dir=modelDir,tokenizer_path=modelDir/'tokenizer.model',language=v['pocket_bundle'])
   banks=pocket_starters.install(ADDON,staging,bool(v.get('english_sizes')),fresh=not upgrading,
    bundle=v.get('pocket_bundle'),opener=network.urlopen,encoder_factory=createEncoder)
   if not banks:raise RuntimeError('The existing Pocket installation has no usable voice banks; no deleted starter voices were restored')
   if upgrading:
    for previousRoot in previous:
     for noticeName in ('starter-bank-manifest.json','POCKET-STARTER-NOTICES.txt'):
      if (previousRoot/noticeName).is_file():shutil.copy2(previousRoot/noticeName,staging/noticeName)
   speakers={str(i):bank.stem.replace('_',' ').title() for i,bank in enumerate(banks)}
   voiceBanks={str(i):f'voices/{bank.name}' for i,bank in enumerate(banks)}
   config={
    'catalog_id':v['id'],'engine':'pocket_native','id':v['id'],'name':v['name'],
    'display_language':v.get('language','English'),'language':v.get('lang','en-us').replace('-','_'),'quality':v.get('quality','INT8'),
    'model_dir':'onnx','tokenizer':'onnx/tokenizer.model','pocket_bundle':v.get('pocket_bundle'),'model_revision':v.get('model_revision'),
    'speakers':speakers,'voice_banks':voiceBanks,'default_speaker':0,'sample_rate':24000,
    'components':{} if upgrading else {'pocket_starters':pocket_starters.REVISION},
    'license':v.get('license',''),'source':v.get('source',''),
   }
   if v.get('mandarin_4l'):
    config['latin_input_supported']=False
   if v.get('english_sizes'):
    wx.CallAfter(dlg.Update,90,_('Downloading Small and Very small Pocket models...'))
    config=pocket_sizes.install_sizes(ADDON,staging,config,_downloadPiperFile,standard=v.get('big_standard'),reuse_roots=previous)
   elif folders:
    config=pocket_routes.profiles(staging,config,folders,v['pocket_routes'])
    if isinstance(v.get('latin_input_supported'),bool):
     config['latin_input_supported']=v['latin_input_supported']
     # Sibling profiles carry the same model-specific input declaration.
     for entry in config['variants'].values():
      sibling=staging/entry['config']
      if sibling.is_file():
       metadata=json.loads(sibling.read_text(encoding='utf-8'))
       metadata['latin_input_supported']=v['latin_input_supported']
       sibling.write_text(json.dumps(metadata,ensure_ascii=False,indent=2),encoding='utf-8')
   (staging/'voice.json').write_text(json.dumps(config,indent=2),encoding='utf-8')
   promote_model_staging(staging,dest,v.get('upgrade_source_folder'))
  except Exception:
   if staging.exists(): shutil.rmtree(staging)
   raise
  wx.CallAfter(dlg.Update,100,_('PocketTTS installed'))
  wx.CallAfter(self._finishInstallDialog,dlg,self._success,v)

 def _installAfricaTTS(self,v,dlg):
  VOICES.mkdir(parents=True,exist_ok=True)
  dest=VOICES/('catalog-'+v['id'].replace('/','_'))
  staging=dest.with_name(dest.name+'-installing')
  if staging.exists():
   raise RuntimeError('An Africa model installation is already pending')
  try:
   africa_tts.install(staging,dest,v,_downloadPiperFile)
   promote_model_staging(staging,dest)
  except Exception:
   if staging.exists():shutil.rmtree(staging)
   raise
  wx.CallAfter(dlg.Update,100,_('PocketTTS installed'))
  wx.CallAfter(self._finishInstallDialog,dlg,self._success,v)

 def _installTinyTTS(self,v,dlg):
  VOICES.mkdir(parents=True,exist_ok=True)
  dest=VOICES/('catalog-'+v['id'].replace('/','_'))
  staging=dest.with_name(dest.name+'-installing')
  if staging.exists(): shutil.rmtree(staging)
  staging.mkdir(parents=True)
  files=list(v.get('model_files') or [])
  try:
   for i,item in enumerate(files):
    local=staging/item['local']; local.parent.mkdir(parents=True,exist_ok=True)
    wx.CallAfter(dlg.Update,int(i*95/max(1,len(files))),_('Downloading {name}...').format(name=local.name))
    req=urllib.request.Request(v['repo_url'].rstrip('/')+'/'+item['remote'],headers={'User-Agent':'NVDA Sonata Sherpa Voices'})
    with network.urlopen(req,timeout=120) as src, open(local,'wb') as out:
     shutil.copyfileobj(src,out,1024*1024)
   required=['text_encoder.onnx','duration_predictor.onnx','flow.onnx','decoder.onnx']
   missing=[name for name in required if not (staging/'onnx'/name).is_file()]
   if missing: raise RuntimeError('TinyTTS model files are missing: '+', '.join(missing))
   config={'catalog_id':v['id'],'engine':'tinytts','id':v['id'],'name':v['name'],'display_language':v.get('language','English'),'language':v.get('lang','en-us').replace('-','_'),'quality':v.get('quality','ONNX FP32'),'model_dir':'onnx','cmudict':'cmudict.rep','symbols':'symbols.py','speakers':{}}
   (staging/'voice.json').write_text(json.dumps(config,indent=2),encoding='utf-8')
   promote_model_staging(staging,dest)
  except Exception:
   if staging.exists(): shutil.rmtree(staging)
   raise
  wx.CallAfter(dlg.Update,100,_('TinyTTS installed'))
  wx.CallAfter(self._finishInstallDialog,dlg,self._success,v)

 def _installOptiSpeech(self,v,dlg):
  VOICES.mkdir(parents=True,exist_ok=True)
  dest=VOICES/('catalog-'+v['id'].replace('/','_'))
  staging=dest.with_name(dest.name+'-installing')
  if staging.exists(): shutil.rmtree(staging)
  staging.mkdir(parents=True)
  try:
   for i,(name,url) in enumerate((
    ('model.onnx',v['model_url']),
    ('config.json',v['config_url']),
   )):
    wx.CallAfter(dlg.Update,i*45,_('Downloading {name}...').format(name=name))
    req=urllib.request.Request(url,headers={'User-Agent':'NVDA Sonata Sherpa Voices'})
    with network.urlopen(req,timeout=120) as src, open(staging/name,'wb') as out:
     shutil.copyfileobj(src,out,1024*1024)
   if (staging/'model.onnx').stat().st_size < 1024*1024:
    raise RuntimeError('The downloaded OptiSpeech model is unexpectedly small')
   modelConfig=json.loads((staging/'config.json').read_text(encoding='utf-8'))
   if not isinstance(modelConfig.get('phoneme_id_map'),dict):
    raise RuntimeError('The OptiSpeech model has no phoneme map')
   sampleRate=int((modelConfig.get('audio') or {}).get('sample_rate') or 0)
   if sampleRate <= 0:
    raise RuntimeError('The OptiSpeech model has no valid sample rate')
   wx.CallAfter(dlg.Update,92,_('Preparing shared eSpeak data...'))
   try:
    sharedData=shared_espeak.shared_relative_path(staging,SHARED)
   except Exception:
    with tempfile.TemporaryDirectory() as td:
     archive=Path(td)/'espeak-ng-data.tar.bz2'
     req=urllib.request.Request(SHERPA_ESPEAK_DATA_URL,headers={'User-Agent':'NVDA Sonata Sherpa Voices'})
     with network.urlopen(req,timeout=120) as src, open(archive,'wb') as out:
      shutil.copyfileobj(src,out,1024*1024)
     extracted=Path(td)/'extract'; extracted.mkdir()
     with tarfile.open(archive,'r:bz2') as tf:
      _safeExtractTar(tf,extracted)
     sharedData=shared_espeak.share_extracted_data(extracted,staging,SHARED)
     if not sharedData:
      raise RuntimeError('The shared eSpeak archive contains no usable data')
   config={
    'catalog_id':v['id'],'catalog_engine':'OptiSpeech','engine':'optispeech',
    'id':v['id'],'name':v['name'],'display_language':v.get('language','English'),
    'language':v.get('lang','en-us').replace('-','_'),'lang':v.get('lang','en-us'),
    'quality':v.get('quality','LightSpeech FP32'),'model':'model.onnx',
    'model_config':'config.json','data_dir':sharedData,'sample_rate':sampleRate,
    'speakers':{},'license':v.get('license',''),'source':v.get('source',''),
   }
   (staging/'voice.json').write_text(json.dumps(config,indent=2),encoding='utf-8')
   promote_model_staging(staging,dest)
  except Exception:
   if staging.exists(): shutil.rmtree(staging)
   raise
  wx.CallAfter(dlg.Update,100,_('OptiSpeech voice installed'))
  wx.CallAfter(self._finishInstallDialog,dlg,self._success,v)

 def _ensureGruutLanguage(self,language,dlg):
  base=str(language or '').replace('_','-').split('-',1)[0].casefold()
  if base in ('','en'):
   return None
  spec=GRUUT_LANGUAGE_PACKS.get(base)
  if spec is None:
   raise RuntimeError(f'No pinned Gruut language data is available for {language}')
  sharedRoot=SHARED/'gruut-languages'
  destination=sharedRoot/f'gruut_lang_{base}'
  if (destination/'lexicon.db').is_file():
   return sharedRoot
  url,expectedHash=spec
  sharedRoot.mkdir(parents=True,exist_ok=True)
  with tempfile.TemporaryDirectory() as td:
   archive=Path(td)/f'gruut-lang-{base}.tar.gz'
   wx.CallAfter(dlg.Update,82,_('Downloading {name} pronunciation data...').format(name=base))
   digest=hashlib.sha256()
   req=urllib.request.Request(url,headers={'User-Agent':'NVDA Sonata Sherpa Voices'})
   with network.urlopen(req,timeout=180) as src, open(archive,'wb') as out:
    while True:
     block=src.read(1024*1024)
     if not block: break
     digest.update(block); out.write(block)
   if digest.hexdigest().casefold()!=expectedHash.casefold():
    raise RuntimeError(f'The downloaded {base} pronunciation data failed verification')
   extracted=Path(td)/'extract'; extracted.mkdir()
   with tarfile.open(archive,'r:gz') as tf:
    _safeExtractTar(tf,extracted)
   packages=list(extracted.rglob(f'gruut_lang_{base}'))
   source=next((path for path in packages if (path/'lexicon.db').is_file()),None)
   if source is None:
    raise RuntimeError(f'The {base} pronunciation archive is incomplete')
   staging=destination.with_name(destination.name+'-installing')
   if staging.exists(): shutil.rmtree(staging)
   shutil.copytree(source,staging)
   if destination.exists(): shutil.rmtree(destination)
   staging.rename(destination)
  return sharedRoot

 def _installFastPitch(self,v,dlg):
  VOICES.mkdir(parents=True,exist_ok=True)
  dest=VOICES/('catalog-'+v['id'].replace('/','_'))
  staging=dest.with_name(dest.name+'-installing')
  if staging.exists(): shutil.rmtree(staging)
  staging.mkdir(parents=True)
  try:
   variants={}
   variantSpecs=list(v.get('variants') or ())
   if not variantSpecs: raise RuntimeError('FastPitch has no installable variants')
   for index,spec in enumerate(variantSpecs):
    variantId=str(spec['id'])
    modelName=f'model-{variantId}.onnx'
    modelConfigName=f'model-{variantId}.json'
    wx.CallAfter(dlg.Update,int(index*55/max(1,len(variantSpecs))),_('Downloading {name} FastPitch model...').format(name=spec['name']))
    for name,url in ((modelName,spec['model_url']),(modelConfigName,spec['config_url'])):
     req=urllib.request.Request(url,headers={'User-Agent':'NVDA Sonata Sherpa Voices'})
     with network.urlopen(req,timeout=300) as src, open(staging/name,'wb') as out:
      shutil.copyfileobj(src,out,1024*1024)
    if (staging/modelName).stat().st_size < 1024*1024:
     raise RuntimeError(f"The downloaded {spec['name']} FastPitch model is unexpectedly small")
    modelConfig=json.loads((staging/modelConfigName).read_text(encoding='utf-8'))
    if not isinstance(modelConfig.get('phoneme_id_map'),dict):
     raise RuntimeError(f"The {spec['name']} FastPitch model has no phoneme map")
    sampleRate=int((modelConfig.get('audio') or {}).get('sample_rate') or 0)
    if sampleRate <= 0:
     raise RuntimeError(f"The {spec['name']} FastPitch model has no valid sample rate")
    vocoderFolder=str(spec.get('vocoder_folder') or variantId)
    vocoderDir=SHARED/'vocoders'/vocoderFolder
    vocoder=vocoderDir/'model.onnx'
    vocoderConfig=vocoderDir/'vocoder.json'
    if not vocoder.is_file() or vocoder.stat().st_size < 1024*1024 or not vocoderConfig.is_file():
     temp=vocoderDir.with_name(vocoderDir.name+'-installing')
     if temp.exists(): shutil.rmtree(temp)
     temp.mkdir(parents=True)
     try:
      wx.CallAfter(dlg.Update,55+int(index*30/max(1,len(variantSpecs))),_('Downloading {name} FastPitch vocoder...').format(name=spec['name']))
      for name,url in (('model.onnx',spec['vocoder_url']),('vocoder.json',spec['vocoder_config_url'])):
       req=urllib.request.Request(url,headers={'User-Agent':'NVDA Sonata Sherpa Voices'})
       with network.urlopen(req,timeout=300) as src, open(temp/name,'wb') as out:
        shutil.copyfileobj(src,out,1024*1024)
      if (temp/'model.onnx').stat().st_size < 1024*1024:
       raise RuntimeError(f"The downloaded {spec['name']} FastPitch vocoder is unexpectedly small")
      json.loads((temp/'vocoder.json').read_text(encoding='utf-8'))
      if vocoderDir.exists(): shutil.rmtree(vocoderDir)
      temp.rename(vocoderDir)
     except Exception:
      if temp.exists(): shutil.rmtree(temp)
      raise
    speakers={
     str(speakerId):speakerName
     for speakerId,speakerName in enumerate(v.get('speaker_names') or ())
    }
    variantConfig={
     'catalog_id':v['id'],'catalog_engine':'FastPitch','engine':'fastpitch',
     'id':v['id'],'name':v['name'],'display_language':v.get('language','English'),
     'language':v.get('lang','en-us').replace('-','_'),'lang':v.get('lang','en-us'),
     'quality':spec['name'],'model':modelName,'model_config':modelConfigName,
     'sample_rate':sampleRate,'speakers':speakers,'default_speaker':0,
     'license':v.get('license',''),'source':v.get('source',''),
     'model_variant_id':variantId,'model_variant_name':spec['name'],
     'phoneme_type':str(spec.get('phoneme_type') or modelConfig.get('phoneme_type') or 'gruut'),
     'minimum_tokens':int(spec.get('minimum_tokens') or 0),
     'vocoder':os.path.relpath(os.fspath(vocoder),os.fspath(staging)).replace('\\','/'),
     'vocoder_config':os.path.relpath(os.fspath(vocoderConfig),os.fspath(staging)).replace('\\','/'),
    }
    configName=f'voice-{variantId}.json'
    (staging/configName).write_text(json.dumps(variantConfig,indent=2),encoding='utf-8')
    variants[variantId]={'name':spec['name'],'config':configName}
   defaultId='standard' if 'standard' in variants else next(iter(variants))
   baseConfig=json.loads((staging/variants[defaultId]['config']).read_text(encoding='utf-8'))
   baseConfig['variants']=variants
   (staging/'voice.json').write_text(json.dumps(baseConfig,indent=2),encoding='utf-8')
   promote_model_staging(staging,dest)
  except Exception:
   if staging.exists(): shutil.rmtree(staging)
   raise
  wx.CallAfter(dlg.Update,100,_('FastPitch voice installed'))
  wx.CallAfter(self._finishInstallDialog,dlg,self._success,v)

 def _installMatchaFused(self,v,dlg):
  VOICES.mkdir(parents=True,exist_ok=True)
  dest=VOICES/('catalog-'+v['id'].replace('/','_'))
  staging=dest.with_name(dest.name+'-installing')
  if staging.exists(): shutil.rmtree(staging)
  staging.mkdir(parents=True)
  try:
   for index,(name,url) in enumerate((('model.onnx',v['model_url']),('config.json',v['config_url']))):
    wx.CallAfter(dlg.Update,index*40,_('Downloading {name}...').format(name=name))
    req=urllib.request.Request(url,headers={'User-Agent':'NVDA Sonata Sherpa Voices'})
    with network.urlopen(req,timeout=300) as src, open(staging/name,'wb') as out:
     shutil.copyfileobj(src,out,1024*1024)
   if (staging/'model.onnx').stat().st_size < 1024*1024:
    raise RuntimeError('The downloaded Matcha model is unexpectedly small')
   modelConfig=json.loads((staging/'config.json').read_text(encoding='utf-8'))
   if not isinstance(modelConfig.get('phoneme_id_map'),dict):
    raise RuntimeError('The Matcha model has no phoneme map')
   sampleRate=int((modelConfig.get('audio') or {}).get('sample_rate') or 0)
   if sampleRate <= 0: raise RuntimeError('The Matcha model has no valid sample rate')
   phonemeType=str(v.get('phoneme_type') or modelConfig.get('phoneme_type') or 'espeak').casefold()
   sharedData=None
   if phonemeType=='espeak':
    wx.CallAfter(dlg.Update,88,_('Preparing shared eSpeak data...'))
    try: sharedData=shared_espeak.shared_relative_path(staging,SHARED)
    except Exception:
     with tempfile.TemporaryDirectory() as td:
      archive=Path(td)/'espeak-ng-data.tar.bz2'
      req=urllib.request.Request(SHERPA_ESPEAK_DATA_URL,headers={'User-Agent':'NVDA Sonata Sherpa Voices'})
      with network.urlopen(req,timeout=120) as src, open(archive,'wb') as out:
       shutil.copyfileobj(src,out,1024*1024)
      extracted=Path(td)/'extract'; extracted.mkdir()
      with tarfile.open(archive,'r:bz2') as tf: _safeExtractTar(tf,extracted)
      sharedData=shared_espeak.share_extracted_data(extracted,staging,SHARED)
   speakers={str(index):name for index,name in enumerate(v.get('speaker_names') or ())}
   config={
    'catalog_id':v['id'],'catalog_engine':'Matcha','engine':'matcha_fused',
    'id':v['id'],'name':v['name'],'display_language':v.get('language','Unknown'),
    'language':v.get('lang','ca').replace('-','_'),'lang':v.get('lang','ca'),
    'quality':v.get('quality','Fused FP32'),'phoneme_type':phonemeType,
    'model':'model.onnx','model_config':'config.json','sample_rate':sampleRate,
    'speakers':speakers,'default_speaker':0,
    'license':v.get('license',''),'source':v.get('source',''),
   }
   if sharedData: config['data_dir']=sharedData
   (staging/'voice.json').write_text(json.dumps(config,indent=2),encoding='utf-8')
   promote_model_staging(staging,dest)
  except Exception:
   if staging.exists(): shutil.rmtree(staging)
   raise
  wx.CallAfter(dlg.Update,100,_('Matcha voice installed'))
  wx.CallAfter(self._finishInstallDialog,dlg,self._success,v)

 def _installMixerTTS(self,v,dlg):
  if v.get('variants'):
   return self._installArabicMixerTTS(v,dlg)
  VOICES.mkdir(parents=True,exist_ok=True)
  dest=VOICES/('catalog-'+v['id'].replace('/','_'))
  staging=dest.with_name(dest.name+'-installing')
  if staging.exists(): shutil.rmtree(staging)
  staging.mkdir(parents=True)
  try:
   wx.CallAfter(dlg.Update,10,_('Downloading Mixer-TTS model...'))
   req=urllib.request.Request(v['model_url'],headers={'User-Agent':'NVDA Sonata Sherpa Voices'})
   with network.urlopen(req,timeout=300) as src, open(staging/'model.onnx','wb') as out:
    shutil.copyfileobj(src,out,1024*1024)
   if (staging/'model.onnx').stat().st_size < 10*1024*1024:
    raise RuntimeError('The downloaded Mixer-TTS model is unexpectedly small')
   wx.CallAfter(dlg.Update,88,_('Preparing shared eSpeak data...'))
   try: sharedData=shared_espeak.shared_relative_path(staging,SHARED)
   except Exception:
    with tempfile.TemporaryDirectory() as td:
     archive=Path(td)/'espeak-ng-data.tar.bz2'
     req=urllib.request.Request(SHERPA_ESPEAK_DATA_URL,headers={'User-Agent':'NVDA Sonata Sherpa Voices'})
     with network.urlopen(req,timeout=120) as src, open(archive,'wb') as out:
      shutil.copyfileobj(src,out,1024*1024)
     extracted=Path(td)/'extract'; extracted.mkdir()
     with tarfile.open(archive,'r:bz2') as tf: _safeExtractTar(tf,extracted)
     sharedData=shared_espeak.share_extracted_data(extracted,staging,SHARED)
   config={
    'catalog_id':v['id'],'catalog_engine':'Mixer-TTS','engine':'mixer_tts',
    'id':v['id'],'name':v['name'],'display_language':v.get('language','English (United States)'),
    'language':'en_US','lang':'en-us','quality':v.get('quality','Vocos INT8'),
    'model':'model.onnx','sample_rate':22050,'speakers':{},'default_speaker':0,
    'data_dir':sharedData,'license':v.get('license',''),'source':v.get('source',''),
   }
   (staging/'voice.json').write_text(json.dumps(config,indent=2),encoding='utf-8')
   promote_model_staging(staging,dest)
  except Exception:
   if staging.exists(): shutil.rmtree(staging)
   raise
  wx.CallAfter(dlg.Update,100,_('Mixer-TTS voice installed'))
  wx.CallAfter(self._finishInstallDialog,dlg,self._success,v)

 def _installNabra(self,v,dlg):
  VOICES.mkdir(parents=True,exist_ok=True)
  dest=VOICES/('catalog-'+v['id'].replace('/','_'))
  staging=dest.with_name(dest.name+'-installing')
  if staging.exists(): shutil.rmtree(staging)
  staging.mkdir(parents=True)
  try:
   modelFilename=v.get('model_filename','model.onnx')
   vocabFilename=v.get('vocab_filename','vocab.json')
   voiceFilename=v.get('voice_filename','voices_af_msa.pt')
   files=(
    (modelFilename,v['model_url'],v.get('model_sha256'),10),
    (vocabFilename,v['vocab_url'],v.get('vocab_sha256'),82),
    (voiceFilename,v['voice_url'],v.get('voice_sha256'),86),
   )
   for filename,url,expectedHash,percent in files:
    wx.CallAfter(dlg.Update,percent,_('Downloading Nabra files...'))
    digest=hashlib.sha256()
    req=urllib.request.Request(url,headers={'User-Agent':'NVDA Sonata Sherpa Voices'})
    with network.urlopen(req,timeout=300) as src, open(staging/filename,'wb') as out:
     while True:
      block=src.read(1024*1024)
      if not block: break
      digest.update(block); out.write(block)
    if expectedHash and digest.hexdigest().casefold()!=expectedHash.casefold():
     raise RuntimeError(f'The downloaded {filename} failed verification')
   if (staging/modelFilename).stat().st_size < int(v.get('model_min_bytes',300*1024*1024)):
    raise RuntimeError('The downloaded Nabra model is unexpectedly small')
   if (staging/voiceFilename).stat().st_size < 500*1024:
    raise RuntimeError('The downloaded Nabra speaker pack is unexpectedly small')
   try: sharedData=shared_espeak.shared_relative_path(staging,SHARED)
   except Exception:
    with tempfile.TemporaryDirectory() as td:
     archive=Path(td)/'espeak-ng-data.tar.bz2'
     req=urllib.request.Request(SHERPA_ESPEAK_DATA_URL,headers={'User-Agent':'NVDA Sonata Sherpa Voices'})
     with network.urlopen(req,timeout=120) as src, open(archive,'wb') as out:
      shutil.copyfileobj(src,out,1024*1024)
     extracted=Path(td)/'extract'; extracted.mkdir()
     with tarfile.open(archive,'r:bz2') as tf: _safeExtractTar(tf,extracted)
     sharedData=shared_espeak.share_extracted_data(extracted,staging,SHARED)
   config={
    'catalog_id':v['id'],'catalog_engine':'Kokoro','engine':'nabra',
    'id':v['id'],'name':v['name'],'display_language':'Arabic',
    'language':'ar','lang':'ar','quality':v.get('quality','FP32'),'model':modelFilename,
    'vocab':vocabFilename,'voice':voiceFilename,'sample_rate':24000,
    'speakers':{'0':'Arabic female'},'default_speaker':0,
    'model_revision':v.get('model_revision'),
    'data_dir':sharedData,
    'license':v.get('license',''),'source':v.get('source',''),
   }
   (staging/'voice.json').write_text(json.dumps(config,indent=2),encoding='utf-8')
   promote_model_staging(staging,dest)
  except Exception:
   if staging.exists(): shutil.rmtree(staging)
   raise
  wx.CallAfter(dlg.Update,100,_('Nabra voice installed'))
  wx.CallAfter(self._finishInstallDialog,dlg,self._success,v)

 def _installKokoroMisaki(self,v,dlg):
  VOICES.mkdir(parents=True,exist_ok=True)
  dest=VOICES/('catalog-'+v['id'].replace('/','_'))
  staging=dest.with_name(dest.name+'-installing')
  if staging.exists(): shutil.rmtree(staging)
  staging.mkdir(parents=True)
  try:
   files=[('model.onnx',v['model_url'],v['model_sha256'],10)]
   if not v.get('fixed_voice'):
    files.append(('voices.bin',v['voice_url'],v['voice_sha256'],82))
   files.append(('config.json',v['config_url'],v['config_sha256'],88))
   for filename,url,expectedHash,percent in files:
    wx.CallAfter(dlg.Update,percent,_('Downloading Kokoro files...'))
    digest=hashlib.sha256()
    req=urllib.request.Request(url,headers={'User-Agent':'NVDA Sonata Sherpa Voices'})
    with network.urlopen(req,timeout=300) as src, open(staging/filename,'wb') as out:
     while True:
      block=src.read(1024*1024)
      if not block: break
      digest.update(block); out.write(block)
    if digest.hexdigest().casefold()!=expectedHash.casefold():
     raise RuntimeError(f'The downloaded {filename} failed verification')
   if (staging/'model.onnx').stat().st_size < int(v.get('model_min_bytes',20*1024*1024)):
    raise RuntimeError('The downloaded Kokoro model is unexpectedly small')
   sourceConfig=json.loads((staging/'config.json').read_text(encoding='utf-8'))
   vocab=sourceConfig.get('vocab') or {}
   if not isinstance(vocab,dict) or not vocab:
    raise RuntimeError('The downloaded Kokoro configuration has no vocabulary')
   names=v.get('speaker_names') or ['af_msa']
   accents=v.get('speaker_accents') or ['us']*len(names)
   if (len(accents)!=len(names) or any(accent not in {'us','gb'} for accent in accents)
       or (v.get('voice_input') and sourceConfig.get('voices')!=names)):
    raise RuntimeError('The downloaded Kokoro voice order does not match the catalog')
   tokens=''.join(f'{token} {value}\n' for token,value in vocab.items())
   (staging/'tokens.txt').write_text(tokens,encoding='utf-8')
   config={
    'catalog_id':v['id'],'catalog_engine':'Kokoro','engine':'kokoro_misaki',
    'id':v['id'],'name':v['name'],'display_language':v.get('language','English (United States)'),
    'language':'en_US','lang':'en-us','quality':v.get('quality','7M FP32 native Misaki'),
    'model':'model.onnx','tokens':'tokens.txt','fixed_voice':bool(v.get('fixed_voice')),
    'phonemizer':'sonata-misaki.dll','sample_rate':24000,
    'speakers':{str(i):name for i,name in enumerate(names)},'default_speaker':0,
    'voice_input':bool(v.get('voice_input')),
    'speaker_accents':{str(i):accent for i,accent in enumerate(accents)},
    'model_revision':v.get('model_revision'),
    'license':v.get('license',''),'source':v.get('source',''),
   }
   if not config['fixed_voice']:config['voices']='voices.bin'
   (staging/'voice.json').write_text(json.dumps(config,indent=2),encoding='utf-8')
   promote_model_staging(staging,dest)
  except Exception:
   if staging.exists(): shutil.rmtree(staging)
   raise
  wx.CallAfter(dlg.Update,100,_('Kokoro voice installed'))
  wx.CallAfter(self._finishInstallDialog,dlg,self._success,v)

 def _installSanoTTS(self,v,dlg):
  VOICES.mkdir(parents=True,exist_ok=True)
  dest=VOICES/('catalog-'+v['id'].replace('/','_'))
  staging=dest.with_name(dest.name+'-installing')
  if staging.exists(): shutil.rmtree(staging)
  staging.mkdir(parents=True)
  try:
   with tempfile.TemporaryDirectory() as td:
    wx.CallAfter(dlg.Update,10,_('Downloading sanoTTS voice...'))
    if v.get('hf_package'):
     package=v['hf_package'].strip('/')
     apiReq=urllib.request.Request(
      'https://huggingface.co/api/models/ampixa/sanoTTS',
      headers={'User-Agent':'NVDA Sonata Sherpa Voices'})
     with network.urlopen(apiReq,timeout=60) as src:
      listing=json.loads(src.read().decode('utf-8'))
     prefix=package+'/'
     files=[item.get('rfilename','') for item in listing.get('siblings',())
            if item.get('rfilename','').startswith(prefix)]
     if not files: raise RuntimeError('The sanoTTS voice package was not found upstream')
     for index,rfilename in enumerate(files):
      relative=Path(rfilename[len(prefix):])
      if not relative.parts or relative.is_absolute() or '..' in relative.parts:
       raise RuntimeError('The sanoTTS package contains an unsafe file path')
      target=staging/relative
      target.parent.mkdir(parents=True,exist_ok=True)
      url='https://huggingface.co/ampixa/sanoTTS/resolve/main/'+urllib.parse.quote(rfilename,safe='/')+'?download=true'
      req=urllib.request.Request(url,headers={'User-Agent':'NVDA Sonata Sherpa Voices'})
      with network.urlopen(req,timeout=120) as src, open(target,'wb') as out:
       shutil.copyfileobj(src,out,1024*1024)
      wx.CallAfter(dlg.Update,10+int(65*(index+1)/len(files)),_('Downloading sanoTTS voice...'))
    else:
     archive=Path(td)/'voice.tar.gz'
     req=urllib.request.Request(v['archive_url'],headers={'User-Agent':'NVDA Sonata Sherpa Voices'})
     with network.urlopen(req,timeout=120) as src, open(archive,'wb') as out:
      shutil.copyfileobj(src,out,1024*1024)
     wx.CallAfter(dlg.Update,75,_('Installing sanoTTS voice...'))
     with tarfile.open(archive,'r:gz') as tf:
      _safeExtractTar(tf,staging)
   if v.get('sano_runtime') == 'nano':
    required=('meta.json',)
    meta=json.loads((staging/'meta.json').read_text(encoding='utf-8')) if (staging/'meta.json').is_file() else {}
    required=required+tuple(meta.get(key,'') for key in ('front','dec'))+('nano_q8_meta.h',)
    required=tuple(name for name in required if name)
   else:
    required=('manifest.json','weights.fp16.bin','piper-phoneme-config.json')
   missing=[name for name in required if not (staging/name).is_file()]
   if missing: raise RuntimeError('The sanoTTS voice package is incomplete: '+', '.join(missing))
   metadataFile=staging/('meta.json' if v.get('sano_runtime') == 'nano' else 'manifest.json')
   manifest=json.loads(metadataFile.read_text(encoding='utf-8'))
   sampleRate=int(manifest.get('sample_rate') or 0)
   if sampleRate <= 0: raise RuntimeError('The sanoTTS voice has no valid sample rate')
   config={
    'catalog_id':v['id'],'catalog_engine':'sanoTTS','engine':'sanotts',
    'id':v['id'],'name':v['name'],'display_language':v.get('language','English'),
    'language':v.get('lang','en-us').replace('-','_'),'quality':v.get('quality','Compact'),
    'voice_dir':'.','sano_voice':v['sano_voice'],'sample_rate':sampleRate,
    'speakers':{},'license':v.get('license',''),'source':v.get('source',''),
   }
   (staging/'voice.json').write_text(json.dumps(config,indent=2),encoding='utf-8')
   promote_model_staging(staging,dest)
  except Exception:
   if staging.exists(): shutil.rmtree(staging)
   raise
  wx.CallAfter(dlg.Update,100,_('sanoTTS voice installed'))
  wx.CallAfter(self._finishInstallDialog,dlg,self._success,v)

 def _installNabraSherpa(self,v,dlg):
  """Install the upstream sherpa-formatted Nabra package.

  Nabra is a Kokoro-family model, but it retains Sonata's Nabra frontend so
  Arabic is vocalized and normalized exactly as it is for the FP32 release.
  """
  VOICES.mkdir(parents=True,exist_ok=True)
  dest=VOICES/('catalog-'+v['id'].replace('/','_'))
  staging=dest.with_name(dest.name+'-installing')
  if staging.exists(): shutil.rmtree(staging)
  staging.mkdir(parents=True)
  try:
   with tempfile.TemporaryDirectory() as td:
    archive=Path(td)/'model.tar.bz2'
    req=urllib.request.Request(v['url'],headers={'User-Agent':'NVDA Sonata Sherpa Voices'})
    with network.urlopen(req,timeout=300) as src, open(archive,'wb') as out:
     total=int(src.headers.get('Content-Length') or 0); got=0
     while True:
      block=src.read(1024*1024)
      if not block: break
      out.write(block); got+=len(block)
      pct=min(90,int(got*90/total)) if total else 0
      wx.CallAfter(dlg.Update,pct,_('Downloading Nabra files...'))
    extracted=Path(td)/'extract'; extracted.mkdir()
    with tarfile.open(archive,'r:bz2') as tf: _safeExtractTar(tf,extracted)
    dirs=[path for path in extracted.iterdir() if path.is_dir()]
    source=dirs[0] if len(dirs)==1 else extracted
    for item in source.iterdir():
     target=staging/item.name
     if item.is_dir(): shutil.copytree(item,target)
     else: shutil.copy2(item,target)
   model=staging/v.get('model','model.int8.onnx')
   if not model.is_file() or model.stat().st_size < 50*1024*1024:
    raise RuntimeError('The downloaded Nabra INT8 model is unexpectedly small')
   if not (staging/'tokens.txt').is_file() or not (staging/'voices.bin').is_file():
    raise RuntimeError('The downloaded Nabra package is incomplete')
   sharedData=shared_espeak.share_extracted_data(staging,staging,SHARED)
   if sharedData is None:
    sharedData=shared_espeak.shared_relative_path(staging,SHARED)
   config={
    'catalog_id':v['id'],'catalog_engine':'Kokoro','engine':'nabra',
    'id':v['id'],'name':v['name'],'display_language':'Arabic (Modern Standard)',
    'language':'ar','lang':'ar','quality':v.get('quality','Compact INT8'),
    'model':model.name,'tokens':'tokens.txt','voice':'voices.bin',
    'sample_rate':24000,'speakers':{'0':'Arabic female'},'default_speaker':0,
    'data_dir':sharedData,'license':v.get('license',''),'source':v.get('source',''),
   }
   (staging/'voice.json').write_text(json.dumps(config,indent=2),encoding='utf-8')
   promote_model_staging(staging,dest)
  except Exception:
   if staging.exists(): shutil.rmtree(staging)
   raise
  wx.CallAfter(dlg.Update,100,_('Nabra voice installed'))
  wx.CallAfter(self._finishInstallDialog,dlg,self._success,v)

 def _installArabicMixerTTS(self,v,dlg):
  VOICES.mkdir(parents=True,exist_ok=True)
  dest=VOICES/('catalog-'+v['id'].replace('/','_'))
  staging=dest.with_name(dest.name+'-installing')
  if staging.exists(): shutil.rmtree(staging)
  staging.mkdir(parents=True)
  try:
   variantSpecs=list(v.get('variants') or ())
   if not variantSpecs: raise RuntimeError('Arabic Mixer-TTS has no installable variants')
   variants={}
   symbols=['_pad_','_eos_','_sil_','_dbl_','_+_','.',',','?','!','<','b','t','^','j','H','x','d','*','r','z','s','$','S','D','T','Z','E','g','f','q','k','l','m','n','h','w','y','v','a','u','i','aa','uu','ii']
   modelConfig={'phoonnx_version':'1.0','engine':'mixer_tts','phoneme_type':'mantoq','alphabet':'buckwalter','lang_code':'ar','audio':{'sample_rate':22050},'num_symbols':len(symbols),'num_speakers':4,'phoneme_id_map':{symbol:index for index,symbol in enumerate(symbols)}}
   (staging/'model-config.json').write_text(json.dumps(modelConfig,indent=2),encoding='utf-8')
   vocoderFolder=str(v.get('vocoder_folder') or 'tts-arabic-vocos22')
   vocoderDir=SHARED/'vocoders'/vocoderFolder
   vocoder=vocoderDir/'model.onnx'
   vocoderConfig=vocoderDir/'vocoder.json'
   if not vocoder.is_file() or vocoder.stat().st_size < 10*1024*1024:
    temp=vocoderDir.with_name(vocoderDir.name+'-installing')
    if temp.exists(): shutil.rmtree(temp)
    temp.mkdir(parents=True)
    try:
     wx.CallAfter(dlg.Update,55,_('Downloading shared Arabic Vocos vocoder...'))
     req=urllib.request.Request(v['vocoder_url'],headers={'User-Agent':'NVDA Sonata Sherpa Voices'})
     with network.urlopen(req,timeout=300) as src, open(temp/'model.onnx','wb') as out:
      shutil.copyfileobj(src,out,1024*1024)
     if (temp/'model.onnx').stat().st_size < 10*1024*1024:
      raise RuntimeError('The downloaded Arabic Vocos model is unexpectedly small')
     (temp/'vocoder.json').write_text('{}',encoding='utf-8')
     if vocoderDir.exists(): shutil.rmtree(vocoderDir)
     temp.rename(vocoderDir)
    except Exception:
     if temp.exists(): shutil.rmtree(temp)
     raise
   speakers={str(index):name for index,name in enumerate(v.get('speaker_names') or ())}
   for index,spec in enumerate(variantSpecs):
    variantId=str(spec['id'])
    modelName=f'model-{variantId}.onnx'
    wx.CallAfter(dlg.Update,65+int(index*25/max(1,len(variantSpecs))),_('Downloading {name} Arabic Mixer-TTS model...').format(name=spec['name']))
    req=urllib.request.Request(spec['model_url'],headers={'User-Agent':'NVDA Sonata Sherpa Voices'})
    with network.urlopen(req,timeout=300) as src, open(staging/modelName,'wb') as out:
     shutil.copyfileobj(src,out,1024*1024)
    if (staging/modelName).stat().st_size < 5*1024*1024:
     raise RuntimeError(f"The downloaded {spec['name']} Arabic Mixer-TTS model is unexpectedly small")
    variantConfig={
     'catalog_id':v['id'],'catalog_engine':'Mixer-TTS','engine':'mixer_tts','pipeline':'arabic_split',
     'id':v['id'],'name':v['name'],'display_language':v.get('language','Arabic'),
     'language':'ar','lang':'ar','quality':spec['name'],'model':modelName,
     'model_config':'model-config.json','sample_rate':22050,'speakers':speakers,'default_speaker':0,
     'phoneme_type':'mantoq','minimum_tokens':2,
     'vocoder':os.path.relpath(os.fspath(vocoder),os.fspath(staging)).replace('\\','/'),
     'vocoder_config':os.path.relpath(os.fspath(vocoderConfig),os.fspath(staging)).replace('\\','/'),
     'license':v.get('license',''),'source':v.get('source',''),
     'model_variant_id':variantId,'model_variant_name':spec['name'],
    }
    configName=f'voice-{variantId}.json'
    (staging/configName).write_text(json.dumps(variantConfig,indent=2),encoding='utf-8')
    variants[variantId]={'name':spec['name'],'config':configName}
   defaultId='standard' if 'standard' in variants else next(iter(variants))
   baseConfig=json.loads((staging/variants[defaultId]['config']).read_text(encoding='utf-8'))
   baseConfig['variants']=variants
   (staging/'voice.json').write_text(json.dumps(baseConfig,indent=2),encoding='utf-8')
   promote_model_staging(staging,dest)
  except Exception:
   if staging.exists(): shutil.rmtree(staging)
   raise
  wx.CallAfter(dlg.Update,100,_('Arabic Mixer-TTS installed'))
  wx.CallAfter(self._finishInstallDialog,dlg,self._success,v)

 def _installGlowTTS(self,v,dlg):
  VOICES.mkdir(parents=True,exist_ok=True)
  dest=VOICES/('catalog-'+v['id'].replace('/','_'))
  staging=dest.with_name(dest.name+'-installing')
  if staging.exists(): shutil.rmtree(staging)
  staging.mkdir(parents=True)
  try:
   for i,(name,url) in enumerate((('model.onnx',v['model_url']),('config.json',v['config_url']))):
    wx.CallAfter(dlg.Update,i*35,_('Downloading {name}...').format(name=name))
    req=urllib.request.Request(url,headers={'User-Agent':'NVDA Sonata Sherpa Voices'})
    with network.urlopen(req,timeout=180) as src, open(staging/name,'wb') as out:
     shutil.copyfileobj(src,out,1024*1024)
   if (staging/'model.onnx').stat().st_size < 1024*1024:
    raise RuntimeError('The downloaded GlowTTS model is unexpectedly small')
   modelConfig=json.loads((staging/'config.json').read_text(encoding='utf-8'))
   if not isinstance(modelConfig.get('phoneme_id_map'),dict):
    raise RuntimeError('The GlowTTS model has no phoneme map')
   sampleRate=int((modelConfig.get('audio') or {}).get('sample_rate') or 0)
   if sampleRate <= 0: raise RuntimeError('The GlowTTS model has no valid sample rate')
   vocoderPaths={}
   catalogId=str(v.get('id','')).casefold()
   sourceVoiceId=str(v.get('voice_id','')).casefold()
   isLarynx=('larynx/' in sourceVoiceId or catalogId.startswith('glowtts-larynx-') or catalogId.startswith('larynx/'))
   vocoderSpecs=LARYNX_VOCODERS if isLarynx else ({
    'id':'default','name':'Default',
    'folder':v.get('vocoder_folder') or v['vocoder_url'].split('/resolve/',1)[-1].rsplit('/',1)[0].replace('/','-'),
    'model_url':v['vocoder_url'],'config_url':v['vocoder_config_url'],
   },)
   for vocoderIndex,spec in enumerate(vocoderSpecs):
    vocoderDir=SHARED/'vocoders'/spec['folder']
    vocoder=vocoderDir/'model.onnx'; vocoderConfig=vocoderDir/'vocoder.json'
    if not vocoder.is_file() or vocoder.stat().st_size < 1024*1024 or not vocoderConfig.is_file():
     temp=vocoderDir.with_name(vocoderDir.name+'-installing')
     if temp.exists(): shutil.rmtree(temp)
     temp.mkdir(parents=True)
     try:
      wx.CallAfter(dlg.Update,45+(vocoderIndex*12),_('Downloading {name} GlowTTS vocoder...').format(name=spec['name']))
      if spec.get('archive_url'):
       archive=temp/'vocoder.tar.gz'
       req=urllib.request.Request(spec['archive_url'],headers={'User-Agent':'NVDA Sonata Sherpa Voices'})
       with network.urlopen(req,timeout=300) as src, open(archive,'wb') as out:
        shutil.copyfileobj(src,out,1024*1024)
       with tarfile.open(archive,'r:gz') as tf:
        files={Path(member.name).name:member for member in tf.getmembers() if member.isfile()}
        for sourceName,targetName in (('generator.onnx','model.onnx'),('config.json','vocoder.json')):
         member=files.get(sourceName)
         if member is None: raise RuntimeError(f"The {spec['name']} vocoder archive is incomplete")
         source=tf.extractfile(member)
         if source is None: raise RuntimeError(f"The {spec['name']} vocoder archive could not be read")
         with source, open(temp/targetName,'wb') as out: shutil.copyfileobj(source,out,1024*1024)
       archive.unlink()
      else:
       for name,url in (('model.onnx',spec['model_url']),('vocoder.json',spec['config_url'])):
        req=urllib.request.Request(url,headers={'User-Agent':'NVDA Sonata Sherpa Voices'})
        with network.urlopen(req,timeout=180) as src, open(temp/name,'wb') as out:
         shutil.copyfileobj(src,out,1024*1024)
      if (temp/'model.onnx').stat().st_size < 1024*1024:
       raise RuntimeError(f"The downloaded {spec['name']} GlowTTS vocoder is unexpectedly small")
      json.loads((temp/'vocoder.json').read_text(encoding='utf-8'))
      if vocoderDir.exists(): shutil.rmtree(vocoderDir)
      temp.rename(vocoderDir)
     except Exception:
      if temp.exists(): shutil.rmtree(temp)
      raise
    vocoderPaths[spec['id']]=(spec,vocoder,vocoderConfig)
   sharedData=None
   if str(modelConfig.get('phoneme_type') or '').casefold()=='espeak':
    wx.CallAfter(dlg.Update,88,_('Preparing shared eSpeak data...'))
    try: sharedData=shared_espeak.shared_relative_path(staging,SHARED)
    except Exception:
     with tempfile.TemporaryDirectory() as td:
      archive=Path(td)/'espeak-ng-data.tar.bz2'
      req=urllib.request.Request(SHERPA_ESPEAK_DATA_URL,headers={'User-Agent':'NVDA Sonata Sherpa Voices'})
      with network.urlopen(req,timeout=120) as src, open(archive,'wb') as out:
       shutil.copyfileobj(src,out,1024*1024)
      extracted=Path(td)/'extract'; extracted.mkdir()
      with tarfile.open(archive,'r:bz2') as tf:
       _safeExtractTar(tf,extracted)
      sharedData=shared_espeak.share_extracted_data(extracted,staging,SHARED)
    if not sharedData: raise RuntimeError('The shared eSpeak archive contains no usable data')
   gruutLanguages=None
   sourceVoiceId=str(v.get('voice_id') or '')
   if sourceVoiceId.casefold().startswith('larynx/'):
    gruutLanguages=self._ensureGruutLanguage(v.get('lang'),dlg)
   config={
    'catalog_id':v['id'],'catalog_engine':'GlowTTS','engine':'glowtts',
    'id':v['id'],'name':v['name'],'display_language':v.get('language','Unknown'),
    'language':v.get('lang','und').replace('-','_'),'lang':v.get('lang','und'),
    'quality':v.get('quality','Larynx FP32'),'model':'model.onnx',
    'model_config':'config.json','sample_rate':sampleRate,
    'speakers':{},'license':v.get('license',''),'source':v.get('source',''),
   }
   if sharedData:
    config['data_dir']=sharedData
   if gruutLanguages:
    gruutLanguage=str(v.get('lang') or '').replace('_','-').split('-',1)[0].casefold()
    gruutUrl,gruutHash=GRUUT_LANGUAGE_PACKS[gruutLanguage]
    config['gruut_languages']=os.path.relpath(
     os.fspath(gruutLanguages),os.fspath(staging)
    ).replace('\\','/')
    config['gruut_language']=gruutLanguage
    config['gruut_language_url']=gruutUrl
    config['gruut_language_sha256']=gruutHash
   variants={}
   for variantId,(spec,vocoder,vocoderConfig) in vocoderPaths.items():
    variantConfig=dict(config)
    variantConfig.update({
     'vocoder_variant_id':variantId,'vocoder_variant_name':spec['name'],
     'vocoder':os.path.relpath(os.fspath(vocoder),os.fspath(staging)).replace('\\','/'),
     'vocoder_config':os.path.relpath(os.fspath(vocoderConfig),os.fspath(staging)).replace('\\','/'),
    })
    configName=f'voice-vocoder-{variantId}.json'
    (staging/configName).write_text(json.dumps(variantConfig,indent=2),encoding='utf-8')
    variants[variantId]={'name':spec['name'],'config':configName}
   defaultId='small' if 'small' in vocoderPaths else next(iter(vocoderPaths))
   baseConfig=json.loads((staging/variants[defaultId]['config']).read_text(encoding='utf-8'))
   baseConfig['vocoder_variants']=variants
   (staging/'voice.json').write_text(json.dumps(baseConfig,indent=2),encoding='utf-8')
   promote_model_staging(staging,dest)
  except Exception:
   if staging.exists(): shutil.rmtree(staging)
   raise
  wx.CallAfter(dlg.Update,100,_('GlowTTS voice installed'))
  wx.CallAfter(self._finishInstallDialog,dlg,self._success,v)

 def _finishInstallDialog(self,dlg,callback,*args):
  # Destroying a wx window is deferred. Starting another modal dialog in the
  # same event turn leaves the ProgressDialog alive underneath it and can crash
  # NVDA when focus is restored. Hide it now, then continue only after wx has
  # processed the pending destruction.
  try:
   dlg.Hide()
   dlg.Destroy()
  finally:
   wx.CallLater(250,self._completeInstall,callback,*args)

 def _completeInstall(self,callback,*args):
  try:
   callback(*args)
  finally:
   handoff=getattr(self,'_modelUpdateHandoff',None)
   self._modelUpdateHandoff=None
   if handoff is not None:
    try:
     if handoff.restore():
      self.restartRequired=self._modelUpdateRestartBefore
      ui.message(_('Your speech selection has been restored.'))
    except Exception as error:
     log.exception('Could not restore speech after model update')
     gui.messageBox(str(error),_('Speech restoration'),wx.OK|wx.ICON_ERROR)
   # Restoration may create a new driver, or the user may have deliberately
   # stayed on another synth. Resolve the actual owner only after the lease.
   pending=getattr(self,'_modelRefreshPending',None)
   self._modelRefreshPending=None
   if pending is not None:self._refreshModels(pending,retired=handoff is not None)
   self._offerFirstModel()

 def _usableInstalledModels(self):
  # A known current profile must have its declared required files. Older or
  # external profiles are conservatively counted,not declared broken merely
  # because this Manager has no exact matching historical component manifest.
  contracts={str(v['id']):v for v in [*NATIVE_MODELS,*getattr(self,'catalog',[])]}
  result=[]
  for installed in readInstalledVoices():
   contract=contracts.get(str(installed['id']));metadata=installed['config']
   if contract and metadata.get('model_revision')==contract.get('model_revision'):
    if catalog_update_available(contract,metadata,installed['folder']):continue
   result.append(installed)
  return result

 def _rememberFirstInstall(self,v,installed):
  from .first_model import profiles
  contexts=getattr(self,'_firstInstallContexts',None)
  if contexts is None:self._firstInstallContexts=contexts={}
  expected=VOICES/('catalog-'+v['id'].replace('/','_'))
  fresh=(installed is None and not expected.exists() and not v.get('upgrade_source_id')
         and not v.get('upgrade_source_folder'))
  contexts[v['id']]=dict(eligible=fresh and not self._usableInstalledModels(),profiles=profiles(config.conf))

 def _offerFirstModel(self):
  if getattr(self,'_modelUpdateHandoff',None) is not None:return
  pending=getattr(self,'_firstModelOffer',None);self._firstModelOffer=None
  if pending is None:return
  from . import first_model
  import synthDriverHandler
  if first_model.profiles(config.conf)!=pending['profiles']:return
  installed=self._usableInstalledModels()
  if not any(v['folder'].resolve()==pending['root'] for v in installed):return
  current=synthDriverHandler.getSynth()
  if getattr(current,'name',None)=='sonata_sherpa':return
  answer=gui.messageBox(_('Your first voice is ready. Would you like to start using Sonata Sherpa Voices now?'),
      'Sonata Sherpa Voices',wx.YES_NO|wx.NO_DEFAULT|wx.ICON_INFORMATION)
  if answer!=wx.YES:return
  if synthDriverHandler.getSynth() is not current or first_model.profiles(config.conf)!=pending['profiles']:return
  try:first_model.activate(synthDriverHandler,config.conf)
  except Exception as error:
   log.exception('Could not activate Sonata after first model installation')
   gui.messageBox(str(error).strip() or type(error).__name__,_('Speech restoration'),wx.OK|wx.ICON_ERROR)

 def _refreshModels(self,root,*,retired=False):
  self._refreshPocketRegistration()
  if getattr(self,'_modelUpdateHandoff',None) is not None:
   self._modelRefreshPending=root
   return
  import synthDriverHandler
  current=synthDriverHandler.getSynth()
  if getattr(current,'name',None)!='sonata_sherpa':return
  try:
   current.refreshModels(None if retired else root)
  except Exception as error:
   log.exception('Installed models could not be refreshed in the active Sonata driver')
   gui.messageBox(str(error),_('Speech restoration'),wx.OK|wx.ICON_ERROR)

 def _refreshPocketRegistration(self):
  # Only the already-running global plugin may update its settings category.
  # Never import/enable it or activate a synth merely because files arrived.
  plugin=sys.modules.get('globalPlugins.sonata_sherpa_pocket_voice_manager')
  if plugin is not None:
   try:plugin.refreshRegistration()
   except Exception:log.exception('Could not refresh the Pocket Voice Manager settings category')

 def _installFailed(self,v,error):
  getattr(self,'_firstInstallContexts',{}).pop(v['id'],None)
  gui.messageBox(
    _('Could not install {name}.\n\n{error}').format(name=v['name'],error=error),
    _('Installation failed'),
   wx.OK|wx.ICON_ERROR,
  )

 def _success(self,v):
  installed=self.installedVoice(v)
  if not installed:
   self._installFailed(v,'Installed model profile was not found; update remains pending')
   return
  if installed:
   configPath=installed['folder']/'voice.json'
   metadata=json.loads(configPath.read_text(encoding='utf-8'))
   if v.get('model_revision'):
    metadata['model_revision']=v['model_revision']
    temporary=configPath.with_suffix('.json.tmp')
    temporary.write_text(json.dumps(metadata,indent=2),encoding='utf-8')
    os.replace(temporary,configPath)
   if catalog_update_available(v,metadata,installed['folder']):
    self._installFailed(v,'Required model components were not installed; update remains pending')
    return
   try:
    finish_model_update(installed['folder'],{v['id'],v.get('upgrade_source_id'),*v.get('replaces_catalog_ids',())})
   except Exception as error:
    log.exception('Model update completed, but older update backups could not be cleaned up')
    if metadata.get('pocket_bank_upgrade')==1:
     self._installFailed(v,'Pocket bank upgrade could not be finalized;original data was restored or retained. Update remains pending.\n\n'+str(error))
     return
  self._refreshModels(installed['folder'])
  first=getattr(self,'_firstInstallContexts',{}).pop(v['id'],None)
  if first and first['eligible']:
   usable=self._usableInstalledModels()
   if len(usable)==1 and usable[0]['folder'].resolve()==installed['folder'].resolve():
    self._firstModelOffer=dict(root=installed['folder'].resolve(),profiles=first['profiles'])
    wx.CallAfter(self._offerFirstModel)
  self.installedPanel.populate()
  # Return directly to the installed model. Its Status column now confirms
  # installation without requiring a redundant modal message.
  self.downloadPanel.populate(v.get('id'),v.get('id'))
  self.downloadPanel.list.SetFocus()
  queue=getattr(self,'pendingUpgradeItems',[])
  if queue and queue[0]['id']==v['id']:
   queue.pop(0)
   wx.CallLater(250,self._installNextUpgrade)

 def _installNextUpgrade(self):
  queue=getattr(self,'pendingUpgradeItems',[])
  if queue:
   self.installVoice(queue[0])
  else:
   MODEL_UPGRADE_MARKER.unlink(missing_ok=True)

class GlobalPlugin(globalPluginHandler.GlobalPlugin):
 def __init__(self):
  super().__init__(); self.menu=gui.mainFrame.sysTrayIcon.toolsMenu; self.item=self.menu.Append(wx.ID_ANY,_('Sonata Sherpa &Voice Manager...')); gui.mainFrame.sysTrayIcon.Bind(wx.EVT_MENU,self.onOpen,self.item)
  wx.CallAfter(self._finishFirstRunSetup)
 def _finishFirstRunSetup(self):
  """Finish the Windows prerequisite before offering the first voice."""
  if LONG_PATH_FIX.is_file():
   try:
    completed=subprocess.run(
     [os.fspath(LONG_PATH_FIX),'--check'],
     timeout=10,
     creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),
     check=False,
    )
    if completed.returncode==10:
     subprocess.Popen([os.fspath(LONG_PATH_FIX)])
     return
    if completed.returncode!=0:
     log.error('Sonata long-path prerequisite check exited with code %d',completed.returncode)
   except Exception:
    log.exception('Could not run the Sonata long-path prerequisite check')
  else:
   log.error('Sonata long-path prerequisite checker is missing: %s',LONG_PATH_FIX)
  if not self._offerInstalledUpdates(): self._offerManagerWhenEmpty()

 def _offerInstalledUpdates(self):
  if not MODEL_UPGRADE_MARKER.exists(): return False
  updates=pending_model_updates(downloadable_offers(NATIVE_MODELS),readInstalledVoices())
  if not updates:
   MODEL_UPGRADE_MARKER.unlink(missing_ok=True)
   return False
  self._openManager(updates)
  return True
 def _hasInstalledVoices(self):
  return bool(readInstalledVoices())
 def _offerManagerWhenEmpty(self):
  if self._hasInstalledVoices() or PROMPT_MARKER.exists(): return
  try: DATA.mkdir(parents=True,exist_ok=True); PROMPT_MARKER.touch()
  except Exception: log.exception('Could not record Sonata Sherpa first-run prompt state')
  answer=gui.messageBox(_('Sonata Sherpa Voices has no speech models installed. Open the Voice Manager now to choose and install voices?'),_('No voices installed'),wx.YES_NO|wx.ICON_INFORMATION)
  if answer==wx.YES:self._openManager()
 def _openManager(self,updates=()):
  manager=VoiceManager(gui.mainFrame)
  manager.pendingUpgradeItems=list(updates)
  def onClosed(*args):
   if manager.restartRequired:
    wx.CallAfter(self._offerRestart)
  gui.runScriptModalDialog(manager,onClosed)
  if updates: wx.CallAfter(manager._installNextUpgrade)
 def _offerRestart(self):
  answer=gui.messageBox(_('Voice changes will take effect after NVDA restarts. Restart NVDA now?'),_('Restart NVDA'),wx.YES_NO|wx.ICON_INFORMATION)
  if answer==wx.YES:
   core.restart()
 def onOpen(self,e): self._openManager()
 def terminate(self):
  try: gui.mainFrame.sysTrayIcon.Unbind(wx.EVT_MENU,handler=self.onOpen,source=self.item); self.menu.Remove(self.item.Id)
  except: pass
