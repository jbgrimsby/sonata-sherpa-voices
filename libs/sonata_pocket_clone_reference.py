"""Non-English clone preparation;accepted English windows remain separate.

Only existing offered checkpoint identities qualify. No model/bank conversion,
global normalization,source overwrite or generated-audio filtering. Native
analysis stays in the existing cancellable/deadline-contained audio worker.
"""
import hashlib
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
POLICY='nonenglish-speech-ends-quiet-gaps-v1'
# Speech-edge/quiet-gap preparation is a recording rule, not a language reading
# table. Jim directs it across every existing African cloning target. The
# finite factory-reference audit covers every selector separately; audio or
# content failures remain explicit rather than becoming a native-quality pass.
AFRICA_QUALIFIED=frozenset('ada aha ajg amh bas bci bem bin bsq bum cce cjk daf dga din dua dyu ewe ewo fat fon gaa gur guw gxx hau her ibo iso kab kam kbp kea kik kin kmb kri kss leh lin lom lub lue lug lun mer mfe mgh mlg mos naq nba ndo ngb ngl nnb nse nso nya nzi pov rng run sag seh sfw shr sna sop ssw swh tir tiv tll tog toh toi tsc tso tui tum twi umb urh ven vmw wol xho xpe yao yor zul'.split())
# Enabled only after the corresponding selected encoder/content comparison.
QUALIFIED=frozenset({
    name+'-6l-20261029' for name in (
        'persian','dutch','french','german','italian','portuguese','spanish','czech',
        'polish','indonesian','turkish','gujarati','russian','korean','greek',
        'japanese','marathi','kannada','tamil','basque','estonian','hindi','malayalam',
    )
} | {'zh-4l-r23-20261030','persian-v2-public-087cf633','wolof-6l-20261031'}|{'africa-tts-'+code for code in AFRICA_QUALIFIED})

def candidates():
    data=json.loads((ROOT/'resources/pocket_models.json').read_text('utf8'))
    rows={v['pocket_bundle'] for v in data['models'] if v.get('pocket_bundle')and not v['pocket_bundle'].startswith('africa-tts-')}
    rows.add('zh-4l-r23-20261030')
    rows.add('persian-v2-public-087cf633')
    # Inventory includes held selectors too;support remains separately gated.
    # The shared Africa encoder is NOT a language's content qualification.
    africa=json.loads((ROOT/'resources/africa_tts.json').read_text('utf8'))
    rows.update('africa-tts-'+code for code in africa['languages'])
    return frozenset(rows)

def supported(bundle):
    return bundle!='english_2026-04' and bundle in QUALIFIED

def seconds(bundle):
    if bundle not in candidates()and bundle!='persian-v2-private':
        raise ValueError('Unqualified clone reference target')
    if bundle=='persian-v2-private':return 5
    if bundle=='persian-v2-public-087cf633':return 4.96
    if bundle.startswith('africa-tts-')and supported(bundle):return 10
    import importlib.util
    spec=importlib.util.spec_from_file_location('_clone_reference_limit',ROOT/'synthDrivers/sonata_sherpa/pocket_reference_policy.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module.seconds(bundle)

def prepare(bundle,source,folder,cancel_check=None,*,local_source=False,normalize_peak=None,decode_only=False,maximum_seconds=None):
    """The bundle/pause controls are trusted caller inputs,not catalog fields."""
    import sonata_audio_process
    limit=seconds(bundle)
    if maximum_seconds is not None:
        if type(maximum_seconds)not in(int,float)or not 1<=maximum_seconds<=limit:raise ValueError('Invalid target reference duration')
        limit=maximum_seconds
    controls=dict(reference_duration_seconds=limit)
    if normalize_peak is not None:controls['normalize_peak']=normalize_peak
    return sonata_audio_process.prepare(controls,source,folder,cancel_check,local_source,
        _operation='clone_reference_decode'if decode_only else'clone_reference_tune',
        _guarded_edges=bundle.startswith('africa-tts-'))

def encode(engine,source,bundle,record=None):
    """The preparation owner, not a filename, authorizes the no-retrim seam."""
    if (str(bundle).startswith('africa-tts-') and supported(bundle) and isinstance(record,dict)
            and record.get('decision')=='prepared' and record.get('quiet_edge_policy')=='near-zero-pcm-edges-20ms-v1'):
        return engine.encode_prepared_voice(str(source),record)
    return engine.encode_voice(str(source))


def bind(bank,bundle,record):
    if not supported(bundle)or record.get('preparation_policy')!=POLICY:raise ValueError('Unqualified reference tuning metadata')
    limit=record.get('maximum_seconds');rate=record.get('samplerate');frames=record.get('prepared_frames')
    digest=record.get('prepared_sha256','')
    if(type(limit)not in(int,float)or not 1<=limit<=seconds(bundle)
      or type(rate)is not int or not 8000<=rate<=96000 or type(frames)is not int or not 0<frames<=round(limit*rate)
      or record.get('decision')not in('prepared','retained_legacy_boundary')
      or len(digest)!=64 or any(c not in'0123456789abcdef'for c in digest)):
        raise ValueError('Invalid reference tuning metadata')
    value=json.loads(json.dumps(record,allow_nan=False))
    with Path(bank).open('rb')as stream:value['bank_sha256']=hashlib.file_digest(stream,'sha256').hexdigest()
    value['target_bundle']=bundle
    return value

def _prepare_in_process(source,folder,seconds,cancel_check=None,*,normalize_peak=None,_activity=None,_pause_activity=None,guarded_edges=False):
    import soundfile as sf
    import sonata_pocket_reference_windows as windows
    import sonata_pocket_languages as languages
    if type(seconds)not in(int,float)or not 1<=seconds<=30:raise ValueError('Invalid clone reference limit')
    source=Path(source).resolve();folder=Path(folder).resolve()
    # Reuse accepted detection/edge/gap logic,never its English bank binding or
    # Big/Small latent scheme. This one recording is encoded by its OWN model.
    try:
        path,record=windows._prepare_in_process(source,folder,cancel_check,
            _activity=_activity,_source_scan=True,_normalize_peak=normalize_peak,
            _maximum_seconds=seconds,_pause_activity=_pause_activity,_guarded_edges=guarded_edges)
        record=dict(record,preparation_policy=POLICY,maximum_seconds=seconds,decision='prepared')
    except ValueError as error:
        # Optional tuning must not reject a formerly usable continuous phrase.
        # These exact boundary uncertainties retain the previous bounded input.
        # Codec/NaN/model damage/unrelated exceptions are NOT swallowed.
        if str(error)not in('No non-speech boundary before the duration limit; use a shorter complete phrase',
          'No reliable speech activity detected in the bounded reference','No speech start within the opening30 seconds'):
            raise
        controls=dict(reference_duration_seconds=seconds)
        if normalize_peak is not None:controls['normalize_peak']=normalize_peak
        legacy=folder/'legacy-clone-decode';legacy.mkdir(exist_ok=False)
        path=languages._prepare_reference_in_process(controls,source,legacy,cancel_check,local_source=True)
        destination=folder/'legacy-clone-reference.wav'
        if destination.exists()or destination.resolve()==source:raise ValueError('Clone fallback must not overwrite existing media')
        Path(path).replace(destination);path=destination
        record=dict(revision=2,preparation_policy=POLICY,maximum_seconds=seconds,
          decision='retained_legacy_boundary',reason=str(error),silence_added=False)
    with sf.SoundFile(path)as audio:
        if not 0<audio.frames<=round(seconds*audio.samplerate):raise ValueError('Prepared clone reference exceeds target limit')
        record.update(prepared_frames=audio.frames,samplerate=audio.samplerate)
        # FLOAT WAV may carry a creation timestamp in its PEAK chunk. Keep a
        # separate decoded-PCM hash for deterministic comparisons,not just RIFF.
        pcm=audio.read(dtype='float32',always_2d=True)
        record['prepared_pcm_sha256']=hashlib.sha256(pcm.astype('<f4').tobytes()).hexdigest()
    with Path(path).open('rb')as stream:record['prepared_sha256']=hashlib.file_digest(stream,'sha256').hexdigest()
    return path,record
