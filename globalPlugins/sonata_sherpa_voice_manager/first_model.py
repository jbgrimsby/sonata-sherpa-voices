"""Explicit opt-in after a confirmed first install; no background synth switch."""
from .update_speech import plain, restore_values


def profiles(conf):
    return tuple(id(p) for p in getattr(conf, 'profiles', ()))


def activate(handler, conf):
    """Use NVDA's switch API; preserve the previous speech on load failure."""
    original=handler.getSynth()
    if getattr(original,'name',None)=='sonata_sherpa':return True
    owner=profiles(conf);preference=conf['speech'].get('synth')
    name=getattr(original,'name',None)
    saved=plain(conf['speech'].get(name,{}))if name else None
    sonata=plain(conf['speech'].get('sonata_sherpa',{}))
    settings=[]
    names=['voice','variant','speaker','rate','rateBoost','volume','pitch']
    names.extend(getattr(setting,'id',None)for setting in getattr(original,'supportedSettings',())
                 if getattr(setting,'useConfig',True))
    for key in dict.fromkeys(names):
        if not key:continue
        # Native base properties can exist but raise NotImplementedError for
        # drivers such as OneCore. hasattr only handles AttributeError; never
        # let an unsupported optional control prevent an explicit synth switch.
        try:value=getattr(original,key)
        except (AttributeError,NotImplementedError):continue
        settings.append((key,value))
    try:
        if handler.setSynth('sonata_sherpa') and getattr(handler.getSynth(),'name',None)=='sonata_sherpa':
            return True
    except Exception:
        pass  # Restore below,just as for a normal False return.
    # setSynth normally recreates its previous driver itself. Do not replace
    # a deliberate intervening profile/synth preference with a stale snapshot.
    if profiles(conf)!=owner or conf['speech'].get('synth')!=preference:
        raise RuntimeError('Sonata could not be activated; the current speech choice was retained')
    current=handler.getSynth()
    if name and getattr(current,'name',None)!=name:
        handler.setSynth(name,isFallback=True);current=handler.getSynth()
    if name and getattr(current,'name',None)==name:
        for key,value in settings:setattr(current,key,value)
        restore_values(conf['speech'][name],saved)
    # NVDA AggregatedSection has no general setdefault/delete interface.
    if 'sonata_sherpa' in conf['speech']:
        restore_values(conf['speech']['sonata_sherpa'],sonata)
    if name and getattr(current,'name',None)!=name:
        raise RuntimeError('Sonata could not be activated; NVDA retained a fallback synthesizer')
    raise RuntimeError('Sonata could not be activated; the previous synthesizer remains in use')
