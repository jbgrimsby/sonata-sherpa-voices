# coding: utf-8
import os, json, shutil, tarfile, tempfile, threading, urllib.request, sys, hashlib
from pathlib import Path
import wx, gui, globalPluginHandler, addonHandler, core, globalVars, config, ui
from nvwave import WavePlayer
from logHandler import log
from .catalog import load_catalog, SHERPA_ESPEAK_DATA_URL
from .language_catalog import families_for_language, language_groups
from . import shared_espeak
addonHandler.initTranslation()
ADDON=Path(__file__).resolve().parents[2]
DATA=Path(globalVars.appArgs.configPath)/'sonataSherpaVoices'
VOICES=DATA/'voices'
MODELS=VOICES/'_models'
SHARED=DATA/'shared'
CACHE=DATA/'catalog'/'sherpa-piper-voices.json'
PROMPT_MARKER=DATA/'voice-manager-offered'

ENGINE_LABELS={'kokoro':'Kokoro','kitten':'Kitten','matcha':'Matcha','matcha_fused':'Matcha','mixer_tts':'Mixer-TTS','nabra':'Nabra','supertonic':'Supertonic','pocket':'PocketTTS','pocket_native':'PocketTTS Native','tinytts':'TinyTTS','optispeech':'OptiSpeech','glowtts':'GlowTTS','fastpitch':'FastPitch','vits':'Piper'}
LARYNX_VOCODERS=(
 {'id':'small','name':'Small','folder':'main-larynx-hifigan-vctk-small','model_url':'https://huggingface.co/OpenVoiceOS/phoonnx-vocoders/resolve/main/larynx-hifigan-vctk-small/model.onnx','config_url':'https://huggingface.co/OpenVoiceOS/phoonnx-vocoders/resolve/main/larynx-hifigan-vctk-small/vocoder.json'},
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
   folder=configPath.parent; folderKey=os.path.normcase(os.path.abspath(os.fspath(folder)))
   if folderKey in seenFolders: continue
   seenFolders.add(folderKey)
   try:
    config=json.loads(configPath.read_text(encoding='utf-8'))
   except Exception:
    log.exception('Could not read installed Sonata Sherpa voice configuration: %s',configPath)
    continue
   engine=config.get('engine','vits'); speakers=config.get('speakers') or {}
   engineLabel=config.get('catalog_engine') or ENGINE_LABELS.get(engine,engine.title())
   language=config.get('display_language') or config.get('language') or config.get('lang') or 'Unknown'
   quality=config.get('quality','standard')
   catalogId=str(config.get('catalog_id') or '')
   if engine=='glowtts' and catalogId.casefold().startswith('glowtts-coqui-'):
    quality='Coqui FP32'
   result.append({
    'folder':folder,'config':config,'id':config.get('catalog_id') or config.get('id') or folder.name,
    'name':config.get('name') or folder.name,'engine':engineLabel,
    'language':language,'quality':quality,'speakers':max(1,len(speakers)),
   })
 return sorted(result,key=lambda v:(str(v['name']).lower(),str(v['engine']).lower()))

def _familyLabel(value):
 value=str(value or 'Unknown')
 return 'Piper' if value in ('VITS / Piper','VITS','vits','Piper') else value

def _isVoiceCloningModel(item):
 return bool(item.get('voice_cloning')) or _familyLabel(item.get('engine')).startswith('PocketTTS')

def _speakerDisplay(item):
 return _('Voice cloning') if _isVoiceCloningModel(item) else str(item.get('speakers',1))

def _voiceIdentity(value):
 return str(value or '').strip().casefold()

def showDetails(item,title=None):
 if title is None: title=_('Model details')
 hidden={'url','model_url','config_url','speaker_names','extra_files','reference_voices','folder','config'}
 lines=[]
 for key,value in item.items():
  if key in hidden: continue
  if key in ('speakers','voice_cloning') and _isVoiceCloningModel(item): continue
  lines.append(f'{_(key.replace("_"," ").title())}: {value}')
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
  self.family.Set(families)
  self.family.SetStringSelection(current if current in families else allFamilies)
 def _matchesFilters(self,item,language,family):
  if language and language!=_('All languages') and language not in language_groups(item): return False
  if family and family!=_('All families') and _familyLabel(item.get('engine'))!=family: return False
  return True
 def onLanguageFilter(self,event):
  self._updateFamilyChoices()
  self.populate()
 def onFamilyFilter(self,event):
  self.populate()
 def populate(self,selectId=None,installedId=None):
  catalog=getattr(self,'catalog',[]); lang=self.language.GetStringSelection(); family=self.family.GetStringSelection(); q=self.search.GetValue().strip().lower()
  installedIds={_voiceIdentity(item.get('id')) for item in readInstalledVoices()}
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
    installed=_voiceIdentity(v.get('id')) in installedIds
    row=self.list.InsertItem(self.list.GetItemCount(),str(v.get('name','Unnamed model')))
    self.list.SetItem(row,1,str(v.get('language',_('Unknown')))); self.list.SetItem(row,2,_familyLabel(v.get('engine'))); self.list.SetItem(row,3,str(v.get('quality','')).title()); self.list.SetItem(row,4,_speakerDisplay(v)); self.list.SetItem(row,5,_('Installed') if installed else _('Available')); self.list.SetItemData(row,i)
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
  v=self.selected(); installed=bool(v and self.manager.installedFolder(v)); canInstall=bool(v and (v.get('url') or v.get('raw_piper')) and not installed); self.install.Enable(canInstall); self.uninstall.Enable(installed); self.details.Enable(bool(v))
  if installed:self.uninstall.SetDefault()
  elif canInstall:self.install.SetDefault()
  names=list(v.get('speaker_names') or []) if v else []
  ids=list(v.get('speaker_ids') or range(len(names))) if v else []
  if not names and v:
    names=[_('Default speaker')]; ids=[0]
  self._previewSpeakerIds=ids
  self.speaker.Set(names)
  if names:self.speaker.SetSelection(0)
  canPreview=bool(v and _familyLabel(v.get('engine'))=='Piper' and v.get('preview_base') and names)
  self.speaker.Enable(bool(canPreview and len(names)>1 and not self._previewActive)); self.preview.Enable(bool(canPreview or self._previewActive))
  self.preview.SetLabel(_('&Preview stop') if self._previewActive else _('&Preview'))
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
  url=f"{v['preview_base']}/speaker_{speakerId}.mp3"
  self._previewToken+=1; token=self._previewToken; cancel=threading.Event(); self._previewCancel=cancel; self._previewActive=True
  self.updateButtons(); self.status.SetLabel(_('Playing preview for {name}...').format(name=v.get('name',_('voice'))))
  def work():
   try:
    with urllib.request.urlopen(url,timeout=30) as response: mp3=response.read()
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
  if self.manager.installedFolder(v):self.onUninstall(e)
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
  close=wx.Button(p,wx.ID_CANCEL,closeLabel); s.Add(close,0,wx.ALIGN_RIGHT|wx.LEFT|wx.RIGHT|wx.BOTTOM,8); p.SetSizer(s)
  self.categoryList.Bind(wx.EVT_LIST_ITEM_FOCUSED,self.onCategoryChange); self.categoryList.Bind(wx.EVT_LIST_ITEM_SELECTED,self.onCategoryChange)
  self.Bind(wx.EVT_CHAR_HOOK,self.onCharHook); self.Bind(wx.EVT_BUTTON,self.onClose,close); self.Bind(wx.EVT_CLOSE,self.onClose)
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
  self.downloadPanel.stopPreview()
  if self.IsModal():self.EndModal(wx.ID_CANCEL)
  else:self.Destroy()
 def installedFolder(self,item):
  installed=self.installedVoice(item)
  return installed['folder'] if installed else None
 def installedVoice(self,item):
  itemId=_voiceIdentity(item.get('id'))
  for installed in readInstalledVoices():
   if _voiceIdentity(installed['id'])==itemId: return installed
  return None
 def uninstallVoice(self,voice):
  if gui.messageBox(_('Uninstall {name}?').format(name=voice['name']),_('Uninstall model'),wx.YES_NO|wx.ICON_WARNING)!=wx.YES:return
  sharedModelId=voice['config'].get('shared_model_id')
  gruutLanguage=voice['config'].get('gruut_language')
  try:
   shutil.rmtree(voice['folder'])
  except Exception as ex:
   log.exception('Failed to uninstall sherpa voice'); gui.messageBox(_('Could not uninstall {name}.\n\n{error}').format(name=voice['name'],error=ex),_('Uninstall failed'),wx.OK|wx.ICON_ERROR); return
  # The voice is now removed. Optional shared-data cleanup must not turn that
  # completed operation into a false failure or leave the manager stale.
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
     shutil.rmtree(modelFolder)
  except Exception:
   log.exception('Voice was removed, but its unused shared model could not be cleaned up')
  try:
   stressModel=voice['config'].get('stress_model')
   if stressModel:
    stillUsed=any(x['config'].get('stress_model')==stressModel for x in readInstalledVoices())
    stressFolder=(voice['folder']/stressModel).resolve()
    if not stillUsed and stressFolder.exists():
     shutil.rmtree(stressFolder)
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
     shutil.rmtree(languageFolder)
  except Exception:
   log.exception('Voice was removed, but its unused pronunciation data could not be cleaned up')
  self.restartRequired=True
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
  if not v or not (v.get('url') or v.get('raw_piper')):return
  dlg=wx.ProgressDialog(_('Downloading {name}').format(name=v['name']),_('Starting download...'),100,parent=self,style=wx.PD_APP_MODAL|wx.PD_AUTO_HIDE)
  threading.Thread(target=self._install,args=(v,dlg),daemon=True).start()
 def _install(self,v,dlg):
  try:
   if v.get('native_pocket'):
    self._installNativePocket(v,dlg)
    return
   if v.get('tinytts_native'):
    self._installTinyTTS(v,dlg)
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
   if v.get('phoonnx_native'):
    self._installPhoonnx(v,dlg)
    return
   if v.get('raw_piper'):
    self._installRawPiper(v,dlg)
    return
   VOICES.mkdir(parents=True,exist_ok=True)
   sharedModelId=v.get('shared_model_id')
   isProfile=bool(v.get('profile_only') and sharedModelId)
   modelDest=MODELS/sharedModelId.replace('/','_') if isProfile else VOICES/('catalog-'+v['id'].replace('/','_'))
   profileDest=VOICES/('catalog-'+v['id'].replace('/','_'))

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
     with urllib.request.urlopen(req,timeout=60) as src, open(archive,'wb') as out:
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
    if dest.exists(): shutil.rmtree(dest)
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
     with urllib.request.urlopen(req,timeout=60) as src, open(extra_dest,'wb') as out:
      shutil.copyfileobj(src,out,1024*256)

   def find(name):
    xs=list(modelDest.rglob(name)); return rel(xs[0]) if xs else name

   sharedData=shared_espeak.share_extracted_data(modelDest,dest,SHARED)
   if sharedData is None and isProfile and engine=='kokoro':
    sharedData=shared_espeak.shared_relative_path(dest,SHARED)

   if engine=='kokoro':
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
   wx.CallAfter(self._finishInstallDialog,dlg,self._success,v)
  except Exception as ex:
   log.exception('Failed to install sherpa voice')
   wx.CallAfter(self._finishInstallDialog,dlg,self._installFailed,v,ex)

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
   downloads=[('model.onnx',v['model_url']),('config.json',v['config_url'])]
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
     with urllib.request.urlopen(req,timeout=180) as src, open(partial,'wb') as out: shutil.copyfileobj(src,out,1024*1024)
     os.replace(partial,target)
   if v.get('style_url'):
    styleName=v.get('style_name') or 'style.bin'; styleTarget=staging/styleName
    req=urllib.request.Request(v['style_url'],headers={'User-Agent':'NVDA Sonata Sherpa Voices'})
    with urllib.request.urlopen(req,timeout=120) as src, open(styleTarget,'wb') as out: shutil.copyfileobj(src,out,1024*1024)
   rel=lambda p:os.path.relpath(os.fspath(p),os.fspath(staging)).replace('\\','/')
   config={'catalog_id':v['id'],'catalog_engine':v['engine'],'engine':'phoonnx','id':v['id'],'name':v['name'],'display_language':v['language'],'language':v['lang'].replace('-','_'),'quality':v['quality'],'model':rel(modelRoot/'model.onnx'),'model_config':rel(modelRoot/'config.json'),'phoneme_type':v['phoneme_type'],'alphabet':v['alphabet'],'speakers':{'0':'Default speaker'},'default_speaker':0,'shared_model_id':sharedId,'shared_model_path':rel(modelRoot)}
   if v.get('dictionary_url'): config['dictionary']=rel(modelRoot/'dictionary')
   if v.get('stress_urls'): config['stress_model']=rel(stressRoot)
   if v.get('style_url'): config['style']=v.get('style_name') or 'style.bin'
   if v.get('lowercase_text'): config['lowercase_text']=True
   (staging/'voice.json').write_text(json.dumps(config,indent=2),encoding='utf-8')
   if dest.exists(): shutil.rmtree(dest)
   staging.rename(dest)
  except Exception:
   if staging.exists(): shutil.rmtree(staging)
   raise
  wx.CallAfter(dlg.Update,100,_('Voice installed'))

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
    req=urllib.request.Request(url,headers={'User-Agent':'NVDA Sonata Sherpa Voices'})
    with urllib.request.urlopen(req,timeout=120) as src, open(target,'wb') as out:
     shutil.copyfileobj(src,out,1024*1024)
   model=staging/'model.onnx'
   if model.stat().st_size < 1024*1024:
    raise RuntimeError('The downloaded Piper model is unexpectedly small')
   piperConfig=json.loads((staging/'model.onnx.json').read_text(encoding='utf-8'))
   phonemes=piperConfig.get('phoneme_id_map')
   if not isinstance(phonemes,dict) or not phonemes:
    raise RuntimeError('The Piper configuration has no phoneme ID map')
   tokenRows=[]
   usedIds=set()
   for token,ids in phonemes.items():
    if not isinstance(token,str) or '\r' in token or '\n' in token:
     raise RuntimeError('The Piper configuration contains an invalid phoneme token')
    if not isinstance(ids,list) or len(ids)!=1:
     raise RuntimeError('The Piper configuration contains an unsupported phoneme mapping')
    tokenId=int(ids[0])
    if tokenId < 0 or tokenId in usedIds:
     raise RuntimeError('The Piper configuration contains duplicate phoneme IDs')
    usedIds.add(tokenId); tokenRows.append((tokenId,token))
   tokenRows.sort()
   if [row[0] for row in tokenRows] != list(range(len(tokenRows))):
    raise RuntimeError('The Piper phoneme IDs are not contiguous')
   (staging/'tokens.txt').write_text(
    ''.join(f'{token} {tokenId}\n' for tokenId,token in tokenRows),
    encoding='utf-8',
   )
   wx.CallAfter(dlg.Update,85,_('Preparing shared eSpeak data...'))
   try:
    sharedData=shared_espeak.shared_relative_path(staging,SHARED)
   except Exception:
    with tempfile.TemporaryDirectory() as td:
     archive=Path(td)/'espeak-ng-data.tar.bz2'
     req=urllib.request.Request(SHERPA_ESPEAK_DATA_URL,headers={'User-Agent':'NVDA Sonata Sherpa Voices'})
     with urllib.request.urlopen(req,timeout=120) as src, open(archive,'wb') as out:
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
    'sample_rate':sampleRate,'speakers':{'0':'Default speaker'},'default_speaker':0,
    'license':v.get('license',''),'source':v.get('source',''),
   }
   (staging/'voice.json').write_text(json.dumps(config,indent=2),encoding='utf-8')
   if dest.exists(): shutil.rmtree(dest)
   staging.rename(dest)
  except Exception:
   if staging.exists(): shutil.rmtree(staging)
   raise
  wx.CallAfter(dlg.Update,100,_('Piper voice installed'))
  wx.CallAfter(self._finishInstallDialog,dlg,self._success,v)
 def _installNativePocket(self,v,dlg):
  VOICES.mkdir(parents=True,exist_ok=True)
  dest=VOICES/('catalog-'+v['id'].replace('/','_'))
  staging=dest.with_name(dest.name+'-installing')
  if staging.exists(): shutil.rmtree(staging)
  modelDir=staging/'onnx'; voicesDir=staging/'voices'
  modelDir.mkdir(parents=True); voicesDir.mkdir(parents=True)
  try:
   repo=v['repo_url'].rstrip('/')
   files=list(v.get('model_files') or [])
   total=max(1,len(files))
   for i,remote in enumerate(files):
    wx.CallAfter(dlg.Update,int(i*80/total),_('Downloading {name}...').format(name=Path(remote).name))
    target=modelDir/Path(remote).name
    req=urllib.request.Request(f'{repo}/{remote}',headers={'User-Agent':'NVDA Sonata Sherpa Voices'})
    with urllib.request.urlopen(req,timeout=180) as src, open(target,'wb') as out:
     shutil.copyfileobj(src,out,1024*1024)
   upstreamVoices=(
    'alba','anna','azelma','bill_boerst','caro_davy','charles','cosette',
    'eponine','estelle','eve','fantine','george','giovanni','jane','javert',
    'jean','juergen','lola','marius','mary','michael','paul','peter_yearsley',
    'rafael','stuart_bell','vera',
   )
   defaultVoice=v.get('default_voice') or 'alba'
   orderedVoices=(defaultVoice,)+tuple(name for name in upstreamVoices if name != defaultVoice)
   voiceBundle=v.get('pocket_voice_bundle',v['pocket_bundle'])
   banks=[]
   for i,voice in enumerate(orderedVoices):
    voiceName=voice+'.safetensors'
    voiceUrl=(
     'https://huggingface.co/OpenVoiceOS/phoonnx-pocket-tts/resolve/main/'
     +voiceBundle+'/voices/'+voiceName
    )
    wx.CallAfter(
     dlg.Update,80+int((i+1)*15/len(orderedVoices)),
     _('Downloading {name} voice...').format(name=voice),
    )
    req=urllib.request.Request(voiceUrl,headers={'User-Agent':'NVDA Sonata Sherpa Voices'})
    bank=voicesDir/voiceName
    with urllib.request.urlopen(req,timeout=180) as src, open(bank,'wb') as out:
     shutil.copyfileobj(src,out,1024*1024)
    banks.append(bank)
   # These additional banks are unavailable from the shared collection. They
   # were cloned for the current English Pocket model and are added only there.
   if v.get('lang','').lower().startswith('en'):
    bundled=ADDON/'pocketVoices'
    bundledBanks=sorted(bundled.glob('*.npy'))
    if not bundledBanks: raise RuntimeError('No bundled PocketTTS voice banks were found')
    for sourceBank in bundledBanks:
     bank=voicesDir/sourceBank.name
     shutil.copy2(sourceBank,bank)
     sourceRecording=sourceBank.with_name(sourceBank.stem+'-source.wav')
     if sourceRecording.is_file():
      shutil.copy2(sourceRecording,voicesDir/sourceRecording.name)
     banks.append(bank)
   speakers={str(i):bank.stem.replace('_',' ').title() for i,bank in enumerate(banks)}
   voiceBanks={str(i):f'voices/{bank.name}' for i,bank in enumerate(banks)}
   config={
    'catalog_id':v['id'],'engine':'pocket_native','id':v['id'],'name':v['name'],
    'display_language':v.get('language','English'),'language':v.get('lang','en-us').replace('-','_'),'quality':v.get('quality','INT8'),
    'model_dir':'onnx','tokenizer':'onnx/tokenizer.model','pocket_bundle':v.get('pocket_bundle'),
    'speakers':speakers,'voice_banks':voiceBanks,'default_speaker':0,'sample_rate':24000,
   }
   (staging/'voice.json').write_text(json.dumps(config,indent=2),encoding='utf-8')
   if dest.exists(): shutil.rmtree(dest)
   staging.rename(dest)
  except Exception:
   if staging.exists(): shutil.rmtree(staging)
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
    with urllib.request.urlopen(req,timeout=120) as src, open(local,'wb') as out:
     shutil.copyfileobj(src,out,1024*1024)
   required=['text_encoder.onnx','duration_predictor.onnx','flow.onnx','decoder.onnx']
   missing=[name for name in required if not (staging/'onnx'/name).is_file()]
   if missing: raise RuntimeError('TinyTTS model files are missing: '+', '.join(missing))
   config={'catalog_id':v['id'],'engine':'tinytts','id':v['id'],'name':v['name'],'display_language':v.get('language','English'),'language':v.get('lang','en-us').replace('-','_'),'quality':v.get('quality','ONNX FP32'),'model_dir':'onnx','cmudict':'cmudict.rep','symbols':'symbols.py','speakers':{}}
   (staging/'voice.json').write_text(json.dumps(config,indent=2),encoding='utf-8')
   if dest.exists(): shutil.rmtree(dest)
   staging.rename(dest)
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
    with urllib.request.urlopen(req,timeout=120) as src, open(staging/name,'wb') as out:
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
     with urllib.request.urlopen(req,timeout=120) as src, open(archive,'wb') as out:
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
   if dest.exists(): shutil.rmtree(dest)
   staging.rename(dest)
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
   with urllib.request.urlopen(req,timeout=180) as src, open(archive,'wb') as out:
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
     with urllib.request.urlopen(req,timeout=300) as src, open(staging/name,'wb') as out:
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
       with urllib.request.urlopen(req,timeout=300) as src, open(temp/name,'wb') as out:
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
   if dest.exists(): shutil.rmtree(dest)
   staging.rename(dest)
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
    with urllib.request.urlopen(req,timeout=300) as src, open(staging/name,'wb') as out:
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
      with urllib.request.urlopen(req,timeout=120) as src, open(archive,'wb') as out:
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
   if dest.exists(): shutil.rmtree(dest)
   staging.rename(dest)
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
   with urllib.request.urlopen(req,timeout=300) as src, open(staging/'model.onnx','wb') as out:
    shutil.copyfileobj(src,out,1024*1024)
   if (staging/'model.onnx').stat().st_size < 10*1024*1024:
    raise RuntimeError('The downloaded Mixer-TTS model is unexpectedly small')
   wx.CallAfter(dlg.Update,88,_('Preparing shared eSpeak data...'))
   try: sharedData=shared_espeak.shared_relative_path(staging,SHARED)
   except Exception:
    with tempfile.TemporaryDirectory() as td:
     archive=Path(td)/'espeak-ng-data.tar.bz2'
     req=urllib.request.Request(SHERPA_ESPEAK_DATA_URL,headers={'User-Agent':'NVDA Sonata Sherpa Voices'})
     with urllib.request.urlopen(req,timeout=120) as src, open(archive,'wb') as out:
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
   if dest.exists(): shutil.rmtree(dest)
   staging.rename(dest)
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
   files=(
    ('model.onnx',v['model_url'],10),
    ('vocab.json',v['vocab_url'],82),
    ('voices_af_msa.pt',v['voice_url'],86),
   )
   for filename,url,percent in files:
    wx.CallAfter(dlg.Update,percent,_('Downloading Nabra files...'))
    req=urllib.request.Request(url,headers={'User-Agent':'NVDA Sonata Sherpa Voices'})
    with urllib.request.urlopen(req,timeout=300) as src, open(staging/filename,'wb') as out:
     shutil.copyfileobj(src,out,1024*1024)
   if (staging/'model.onnx').stat().st_size < 300*1024*1024:
    raise RuntimeError('The downloaded Nabra FP32 model is unexpectedly small')
   if (staging/'voices_af_msa.pt').stat().st_size < 500*1024:
    raise RuntimeError('The downloaded Nabra speaker pack is unexpectedly small')
   try: sharedData=shared_espeak.shared_relative_path(staging,SHARED)
   except Exception:
    with tempfile.TemporaryDirectory() as td:
     archive=Path(td)/'espeak-ng-data.tar.bz2'
     req=urllib.request.Request(SHERPA_ESPEAK_DATA_URL,headers={'User-Agent':'NVDA Sonata Sherpa Voices'})
     with urllib.request.urlopen(req,timeout=120) as src, open(archive,'wb') as out:
      shutil.copyfileobj(src,out,1024*1024)
     extracted=Path(td)/'extract'; extracted.mkdir()
     with tarfile.open(archive,'r:bz2') as tf: _safeExtractTar(tf,extracted)
     sharedData=shared_espeak.share_extracted_data(extracted,staging,SHARED)
   config={
    'catalog_id':v['id'],'catalog_engine':'Kokoro','engine':'nabra',
    'id':v['id'],'name':v['name'],'display_language':'Arabic',
    'language':'ar','lang':'ar','quality':'FP32','model':'model.onnx',
    'vocab':'vocab.json','voice':'voices_af_msa.pt','sample_rate':24000,
    'speakers':{'0':'Arabic female'},'default_speaker':0,
    'data_dir':sharedData,
    'license':v.get('license',''),'source':v.get('source',''),
   }
   (staging/'voice.json').write_text(json.dumps(config,indent=2),encoding='utf-8')
   if dest.exists(): shutil.rmtree(dest)
   staging.rename(dest)
  except Exception:
   if staging.exists(): shutil.rmtree(staging)
   raise
  wx.CallAfter(dlg.Update,100,_('Nabra voice installed'))
  wx.CallAfter(self._finishInstallDialog,dlg,self._success,v)

 def _installSanoTTS(self,v,dlg):
  VOICES.mkdir(parents=True,exist_ok=True)
  dest=VOICES/('catalog-'+v['id'].replace('/','_'))
  staging=dest.with_name(dest.name+'-installing')
  if staging.exists(): shutil.rmtree(staging)
  staging.mkdir(parents=True)
  try:
   with tempfile.TemporaryDirectory() as td:
    archive=Path(td)/'voice.tar.gz'
    wx.CallAfter(dlg.Update,10,_('Downloading sanoTTS voice...'))
    req=urllib.request.Request(v['archive_url'],headers={'User-Agent':'NVDA Sonata Sherpa Voices'})
    with urllib.request.urlopen(req,timeout=120) as src, open(archive,'wb') as out:
     shutil.copyfileobj(src,out,1024*1024)
    wx.CallAfter(dlg.Update,75,_('Installing sanoTTS voice...'))
    with tarfile.open(archive,'r:gz') as tf:
     _safeExtractTar(tf,staging)
   required=('manifest.json','weights.fp16.bin','piper-phoneme-config.json')
   missing=[name for name in required if not (staging/name).is_file()]
   if missing: raise RuntimeError('The sanoTTS voice package is incomplete: '+', '.join(missing))
   manifest=json.loads((staging/'manifest.json').read_text(encoding='utf-8'))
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
   if dest.exists(): shutil.rmtree(dest)
   staging.rename(dest)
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
    with urllib.request.urlopen(req,timeout=300) as src, open(archive,'wb') as out:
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
   if dest.exists(): shutil.rmtree(dest)
   staging.rename(dest)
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
     with urllib.request.urlopen(req,timeout=300) as src, open(temp/'model.onnx','wb') as out:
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
    with urllib.request.urlopen(req,timeout=300) as src, open(staging/modelName,'wb') as out:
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
   if dest.exists(): shutil.rmtree(dest)
   staging.rename(dest)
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
    with urllib.request.urlopen(req,timeout=180) as src, open(staging/name,'wb') as out:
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
    'folder':v['vocoder_url'].split('/resolve/',1)[-1].rsplit('/',1)[0].replace('/','-'),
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
       with urllib.request.urlopen(req,timeout=300) as src, open(archive,'wb') as out:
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
        with urllib.request.urlopen(req,timeout=180) as src, open(temp/name,'wb') as out:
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
      with urllib.request.urlopen(req,timeout=120) as src, open(archive,'wb') as out:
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
   if dest.exists(): shutil.rmtree(dest)
   staging.rename(dest)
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
   wx.CallLater(250,callback,*args)

 def _installFailed(self,v,error):
  gui.messageBox(
    _('Could not install {name}.\n\n{error}').format(name=v['name'],error=error),
    _('Installation failed'),
   wx.OK|wx.ICON_ERROR,
  )

 def _success(self,v):
  self.restartRequired=True
  self.installedPanel.populate()
  # Return directly to the installed model. Its Status column now confirms
  # installation without requiring a redundant modal message.
  self.downloadPanel.populate(v.get('id'),v.get('id'))
  self.downloadPanel.list.SetFocus()

class GlobalPlugin(globalPluginHandler.GlobalPlugin):
 def __init__(self):
  super().__init__(); self.menu=gui.mainFrame.sysTrayIcon.toolsMenu; self.item=self.menu.Append(wx.ID_ANY,_('Sonata Sherpa &Voice Manager...')); gui.mainFrame.sysTrayIcon.Bind(wx.EVT_MENU,self.onOpen,self.item)
  wx.CallAfter(self._offerManagerWhenEmpty)
 def _hasInstalledVoices(self):
  return bool(readInstalledVoices())
 def _offerManagerWhenEmpty(self):
  if self._hasInstalledVoices() or PROMPT_MARKER.exists(): return
  try: DATA.mkdir(parents=True,exist_ok=True); PROMPT_MARKER.touch()
  except Exception: log.exception('Could not record Sonata Sherpa first-run prompt state')
  answer=gui.messageBox(_('Sonata Sherpa Voices has no speech models installed. Open the Voice Manager now to choose and install voices?'),_('No voices installed'),wx.YES_NO|wx.ICON_INFORMATION)
  if answer==wx.YES:self._openManager()
 def _openManager(self):
  manager=VoiceManager(gui.mainFrame)
  def onClosed(*args):
   if manager.restartRequired:
    wx.CallAfter(self._offerRestart)
  gui.runScriptModalDialog(manager,onClosed)
 def _offerRestart(self):
  answer=gui.messageBox(_('Voice changes will take effect after NVDA restarts. Restart NVDA now?'),_('Restart NVDA'),wx.YES_NO|wx.ICON_INFORMATION)
  if answer==wx.YES:
   core.restart()
 def onOpen(self,e): self._openManager()
 def terminate(self):
  try: gui.mainFrame.sysTrayIcon.Unbind(wx.EVT_MENU,handler=self.onOpen,source=self.item); self.menu.Remove(self.item.Id)
  except: pass
