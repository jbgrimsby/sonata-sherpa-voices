"""Opt-in English rebuild windows, with contained speech-activity selection.

Existing banks have no window record and retain their exact old behavior. New
rebuilds keep the full Big embedding and bind a shorter prefix to its hash for
the Small family. No source/bank is changed by selection or runtime reading.
"""
import hashlib
import json
import math
import base64
from pathlib import Path

REVISION = 2
SMALL_SECONDS = 10
POLICIES={1:'measured-quiet-prefix-v1',2:'speech-activity-prefix-v2'}
DETECTOR_SHA256='4cbf549b8326f60f80f2536d9eefeb450a9abe83365a098031c89719f1be17d2'

def _valid_v2(record):
    return (record.get('detector')=='silero-vad-v6'and record.get('detector_sha256')==DETECTOR_SHA256
        and record.get('big_end_kind')in('source_end_untrimmed','non_speech_at_cap','backtracked_non_speech')
        and record.get('small_end_kind')in('source_end_untrimmed','non_speech_at_cap','backtracked_non_speech')
        and _valid_internal_pauses(record))


def _valid_internal_pauses(record):
    """Optional v2 extension; old banks/readers retain their existing contract."""
    if 'interior_pauses' not in record:
        return True
    item = record['interior_pauses']
    rate = record.get('samplerate')
    if (not isinstance(item, dict) or type(rate) is not int or not 8000 <= rate <= 96000
            or item.get('policy') != 'long-quiet-gap-cap-100ms-v1'
            or item.get('cap_ms') != 100 or item.get('minimum_gap_ms') != 600
            or item.get('decision') not in ('capped', 'unchanged', 'analysis_unavailable')):
        return False
    big, small = item.get('original_big_end_frame'), item.get('original_small_end_frame')
    cuts = item.get('cuts')
    if (type(big) is not int or type(small) is not int or not 0 < small <= big <= 30 * rate
            or not isinstance(cuts, list) or len(cuts) > 48
            or any(type(item.get(key)) is not int for key in ('removed_big_frames','removed_small_frames'))
            or any(type(record.get(key)) is not int for key in ('big_end_frame','small_end_frame'))):
        return False
    total = short = previous = 0
    for cut in cuts:
        if not isinstance(cut, list) or len(cut) != 4 or any(type(x) is not int for x in cut):
            return False
        start, end, left, right = cut
        if (not previous <= start < left < right < end <= big
                or end - start <= round(.5 * rate) + round(.1 * rate)
                or (end - start) - (right - left) != round(.1 * rate)
                or start < small < end):
            return False
        total += right - left
        if right <= small:
            short += right - left
        previous = end
    return (item.get('removed_big_frames') == total
        and item.get('removed_small_frames') == short
        and record.get('big_end_frame') == big - total
        and record.get('small_end_frame') == small - short
        and ((item['decision'] == 'capped') == bool(cuts)))


def _cap_internal_pauses(signal, rate, small_end, cancel_check=None, *, _activity=None):
    """Shorten only proven long quiet gaps inside a frozen speech excerpt.

    This runs in the existing deadline-contained preparation worker. Neither
    short pauses nor reference edges are changed, and no new words refill the
    freed duration. Protect the independently chosen Small endpoint so its
    exact encoding remains a prefix of the prepared Big PCM, not its latents.
    """
    import numpy as np
    def check():
        if cancel_check and cancel_check():
            raise InterruptedError('Pocket reference selection cancelled')
    check()
    record = dict(policy='long-quiet-gap-cap-100ms-v1', cap_ms=100, minimum_gap_ms=600,
        original_big_end_frame=len(signal), original_small_end_frame=small_end,
        cuts=[], removed_big_frames=0, removed_small_frames=0, decision='unchanged')
    # An inconclusive extra analysis must not turn an otherwise usable short
    # recording into a failed clone. Decoder/encoder errors are NOT caught here.
    try:
        if _activity is None:
            from sonata_pocket_speech_activity import probabilities
            activity = probabilities(signal, rate)
        else:
            activity = _activity(signal, rate)
        p = np.asarray(activity, dtype='float32')
        if (p.ndim != 1 or len(p) != math.ceil(len(signal) / rate / .032)
                or not np.isfinite(p).all() or np.any((p < 0) | (p > 1))):
            raise ValueError('Invalid interior speech activity')
    except InterruptedError:
        raise
    except Exception as error:
        check()
        record.update(decision='analysis_unavailable', analysis_error=type(error).__name__)
        return signal, small_end, record
    check()
    if not np.any(p >= .5):
        return signal, small_end, record
    # Either channel protects sound: never cancel stereo or dilute one channel
    # into a falsely low floor. Mono matches the independently listened trial.
    level = max(float(np.quantile(np.abs(signal[:, channel].astype('float64')), .9))
                for channel in range(signal.shape[1]))
    threshold = min(10 ** (-35 / 20), level * 10 ** (-15 / 20))
    keep = round(.1 * rate)
    edges = np.flatnonzero(np.diff(np.r_[False, p < .15, False])).reshape(-1, 2)
    for first, last in edges:
        check()
        start, end = round(first * .032 * rate), min(len(signal), round(last * .032 * rate))
        if (first == 0 or last >= len(p) or end - start <= round(.5 * rate) + round(.1 * rate)
                or start < small_end < end
                or not (np.any(p[:first] >= .5) and np.any(p[last:] >= .5))):
            continue
        rms = float(np.max(np.sqrt(np.mean(signal[start:end].astype('float64') ** 2, axis=0))))
        if rms > threshold:
            continue
        left, right = start + keep // 2, end - (keep - keep // 2)
        record['cuts'].append([start, end, left, right])
    if not record['cuts']:
        return signal, small_end, record
    parts, previous = [], 0
    for start, end, left, right in record['cuts']:
        parts.append(signal[previous:left])
        previous = right
        record['removed_big_frames'] += right - left
        if right <= small_end:
            record['removed_small_frames'] += right - left
    parts.append(signal[previous:])
    record['decision'] = 'capped'
    check()
    return np.concatenate(parts), small_end - record['removed_small_frames'], record


def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def _endpoint(signal, rate, seconds, activity):
    import numpy as np
    limit = min(len(signal), int(seconds * rate))
    # A complete short recording is NOT an artificial duration cutoff. Keep
    # it,including its last phoneme,without demanding appended silence. This
    # records source EOF,not a claim the original recording was never clipped.
    if len(signal)<int(seconds*rate):return len(signal),'source_end_untrimmed'
    p=np.asarray(activity,dtype='float32')
    if p.ndim!=1 or not len(p)or not np.isfinite(p).all()or np.any((p<0)|(p>1)):
        raise ValueError('Invalid reference speech activity')
    if not np.any(p>=.5):raise ValueError('No reliable speech activity detected in the bounded reference')
    # The PCM boundary is independent of Mimi's80ms embedding grid. A real
    # short pause must not disappear merely because no embedding tick fits it.
    last=min(len(p)-1,int((limit-1)/rate/.032))
    for i in range(last,-1,-1):
        frame=limit if i==last and p[i]<.35 else min(limit,int(round((i+.5)*.032*rate)))
        if frame>=min(rate,limit//2)and p[i]<.35 and np.any(p[:i]>=.5):
            return frame,'non_speech_at_cap'if frame==limit else'backtracked_non_speech'
    raise ValueError('No non-speech boundary before the duration limit; use a shorter complete phrase')


def prepare(source, folder, cancel_check=None):
    """Native speech detection/codec work stays outside the NVDA process."""
    import sonata_audio_process
    return sonata_audio_process.prepare({},source,folder,cancel_check,
        _operation='pocket_reference_ends')


def prepare_source(source, folder, cancel_check=None, *, normalize_peak=.95):
    """Local English source:decode+speech onset+endpoints in one bounded job."""
    import sonata_audio_process
    return sonata_audio_process.prepare({'normalize_peak':normalize_peak},source,folder,cancel_check,
        local_source=True,_operation='pocket_source_reference')


def prepare_catalog(source, folder, cancel_check=None, *, normalize_peak=None, seconds=30):
    """Checked downloaded recording: same boundaries, never local size bypass."""
    import sonata_audio_process
    controls={'reference_duration_seconds':seconds}
    if normalize_peak is not None:controls['normalize_peak']=normalize_peak
    return sonata_audio_process.prepare(controls,source,folder,cancel_check,
        _operation='pocket_catalog_reference')


def _speech_start(activity,rate):
    import numpy as np
    p=np.asarray(activity)
    strong=np.flatnonzero(p>=.5)
    if not len(strong):return 0,'source_start_no_confident_speech'
    first=int(strong[0]);edge=first
    # Walk back through the rising speech probability and retain64ms of
    # pre-roll. VAD is frame-based,not a phoneme-alignment guarantee.
    while edge>0 and p[edge-1]>=.15:edge-=1
    block=max(0,edge-2)
    return block,'speech_onset_with_64ms_preroll'


def _speech_tail_end(end,rate,activity):
    """Remove only the trailing non-speech region,not pauses inside speech.

    End at the right edge of the last speech-bearing detector frame. An
    uncertain/tonal short recording keeps its existing endpoint;it is not
    rejected or called clean. No PCM padding/fade or Mimi-grid rounding.
    """
    import numpy as np
    p=np.asarray(activity,dtype='float32')
    if p.ndim!=1 or not len(p)or not np.isfinite(p).all()or np.any((p<0)|(p>1)):
        raise ValueError('Invalid reference speech activity')
    last=int((end-1)/rate/.032)
    if last>=len(p):raise ValueError('Incomplete reference speech activity')
    observed=p[:last+1]
    if not np.any(observed>=.5):return end
    speech=np.flatnonzero(observed>=.35)
    return min(end,int(round((int(speech[-1])+1)*.032*rate)))


def _quiet_edges(signal, rate, activity, *, trim_head=True):
    """Refine only the quiet cushion around an already selected speech span.

    The detector chooses the phrase; this level pass does not identify words,
    breaths or clicks. It never removes interior pauses or hunts far into the
    recording for a louder vowel. Either stereo channel protects an edge.
    Uncertain evidence keeps the existing span rather than rejecting a voice.
    """
    import numpy as np
    count = len(signal)
    p = np.asarray(activity, dtype='float32')
    if (p.ndim != 1 or not len(p) or not np.isfinite(p).all()
            or np.any((p < 0) | (p > 1))):
        raise ValueError('Invalid reference speech activity')
    record = dict(policy='bounded-relative-envelope-v1', head_removed_frames=0,
                  tail_removed_frames=0, guard_ms=2, search_limit_ms=160)
    if not np.any(p >= .5):
        return 0, count, dict(record, decision='no_confident_speech')
    # Five-millisecond RMS gives a finer edge than32ms VAD frames. Use the
    # strongest channel, never a stereo average that can cancel speech.
    step = max(1, round(rate * .005))
    offsets = np.arange(0, count, step)
    lengths = np.minimum(step, count - offsets)
    energy = np.zeros(len(offsets), dtype='float64')
    for channel in range(signal.shape[1]):
        squared = signal[:, channel].astype('float64') ** 2
        energy = np.maximum(energy, np.sqrt(np.add.reduceat(squared, offsets) / lengths))
    detector_blocks = np.minimum(len(p)-1, (offsets / rate / .032).astype('int64'))
    spoken = energy[p[detector_blocks] >= .5]
    level = float(np.quantile(spoken, .75)) if len(spoken) else 0.
    if level <= 0:
        return 0, count, dict(record, decision='no_measured_speech_level')
    # A relative threshold avoids classifying a uniformly quiet recording as
    # silence. The absolute ceiling also protects quieter consonants in loud
    # recordings. These are conservative envelope controls, not a noise verdict.
    threshold = min(10 ** (-48 / 20), level * 10 ** (-36 / 20))
    active = np.flatnonzero(energy >= threshold)
    if not len(active):
        return 0, count, dict(record, decision='no_separable_edge')
    first = int(offsets[int(active[0])])
    last = int(offsets[int(active[-1])] + lengths[int(active[-1])])
    guard, budget = max(1, round(rate * .002)), round(rate * .160)
    start = max(0, first - guard) if trim_head and first <= budget else 0
    end = min(count, last + guard) if count - last <= budget else count
    if end - start < min(count, round(.5 * rate)):
        return 0, count, dict(record, decision='insufficient_retained_span')
    record.update(head_removed_frames=start, tail_removed_frames=count-end,
                  threshold_rms=threshold, speech_level_rms=level,
                  decision='cropped_quiet_edges' if start or end<count else 'unchanged')
    return start, end, record


def _near_silent_edges(signal, rate):
    """Remove near-zero PCM edges, never sound just because VAD is uncertain.

    Reuses the tested Dinka20ms rule. Either channel protects a frame. Non-quiet
    noise is not called speech or discarded; restoration is a separate choice.
    """
    import numpy as np
    step=max(1,round(rate*.01))
    active=[]
    for start in range(0,len(signal),step):
        frame=signal[start:start+step].astype('float64')
        quiet=(float(np.max(np.sqrt(np.mean(frame*frame,axis=0))))<=.0005
               and float(np.max(np.abs(frame)))<=.002)
        if not quiet:active.append(start)
    if not active:
        return 0,len(signal),dict(policy='near-zero-pcm-edges-20ms-v1',decision='no_separable_sound',
            head_removed_frames=0,tail_removed_frames=0,guard_ms=20)
    padding=round(rate*.02)
    start=max(0,active[0]-padding)
    end=min(len(signal),active[-1]+step+padding)
    return start,end,dict(policy='near-zero-pcm-edges-20ms-v1',decision='cropped'if start or end<len(signal)else'unchanged',
        head_removed_frames=start,tail_removed_frames=len(signal)-end,guard_ms=20,
        quiet_rms_maximum=.0005,quiet_peak_maximum=.002,window_ms=10)


def _prepare_in_process(source, folder, cancel_check=None, *, _activity=None,_source_scan=False,_normalize_peak=None,_maximum_seconds=30,_pause_activity=None,_guarded_edges=False):
    """Select speech-ended excerpts and cap long quiet gaps;private worker only."""
    import numpy as np
    import soundfile as sf
    def check():
        if cancel_check and cancel_check():
            raise InterruptedError('Pocket reference selection cancelled')
    check()
    if type(_maximum_seconds)not in(int,float)or not 1<=_maximum_seconds<=30:
        raise ValueError('Invalid bounded reference duration')
    source, folder = Path(source).resolve(), Path(folder).resolve()
    with sf.SoundFile(source) as audio:
        rate = audio.samplerate
        if not 8000 <= rate <= 96000 or audio.channels not in (1, 2):
            raise ValueError('Unsupported reference audio format')
        signal = audio.read(min(len(audio), (60 if _source_scan else 30) * rate), dtype='float32', always_2d=True)
    check()
    if not signal.size or not np.isfinite(signal).all() or np.max(np.abs(signal)) < .0001:
        raise ValueError('Reference audio is empty, invalid or silent')
    guarded_record=None
    if _guarded_edges:
        guarded_start,guarded_end,guarded_record=_near_silent_edges(signal,rate)
        signal=signal[guarded_start:guarded_end]
    if _activity is None:
        from sonata_pocket_speech_activity import probabilities
        activity=probabilities(signal,rate)
    else:activity=_activity(signal,rate) # Developer-only deterministic mask seam.
    check()
    start_block,start_kind=(0,'pcm_backed_near_zero_edges')if _guarded_edges else _speech_start(activity,rate)
    start_frame=int(round(start_block*.032*rate))
    if start_frame>=30*rate:raise ValueError('No speech start within the opening30 seconds')
    signal=signal[start_frame:]
    activity=activity[start_block:]
    big,big_kind = _endpoint(signal, rate, _maximum_seconds,activity)
    original_big=big
    if not _guarded_edges:big=_speech_tail_end(big,rate,activity)
    if big<original_big:big_kind='backtracked_non_speech'
    small,small_kind = _endpoint(signal[:big], rate, SMALL_SECONDS,activity)
    original_small=small
    if not _guarded_edges:small=_speech_tail_end(small,rate,activity)
    if small<original_small:small_kind='backtracked_non_speech'
    # Keep both phrase choices on the original detector grid. Refine their
    # envelopes only afterward, so a sub-frame start never shifts the VAD mask
    # or refills the duration budget with a different word at the other end.
    if _guarded_edges:
        head=0
        edges=dict(guarded_record,head_removed_frames=0,tail_removed_frames=0)
        small_edges=dict(edges)
        start_frame+=guarded_start
    else:
        head,big,edges=_quiet_edges(signal[:big],rate,activity)
        _,small,small_edges=_quiet_edges(signal[:small],rate,activity,trim_head=False)
    if edges['tail_removed_frames']:big_kind='backtracked_non_speech'
    if small_edges['tail_removed_frames']:small_kind='backtracked_non_speech'
    signal=signal[head:]
    start_frame+=head
    big-=head;small-=head
    if head:start_kind='speech_onset_with_quiet_edge_trim'
    if small > big:
        raise ValueError('Small reference exceeds Big reference')
    path = folder / 'quiet-ended-big-reference.wav'
    if path.resolve() == source:
        raise ValueError('Reference selection must not overwrite the source')
    gain=1.
    if _normalize_peak is not None:
        if type(_normalize_peak)not in(int,float)or not .1<=_normalize_peak<=.99:
            raise ValueError('Invalid reference normalization target')
        peak=float(np.max(np.abs(signal[:big])))
        if peak<_normalize_peak:gain=_normalize_peak/peak
    # Session.prepare uses this for raw/catalog sources only without restoration.
    # A selected restoration uses ordinary decode first,then calls this exact
    # operation on restored-reference.wav in Session.encode. Never cap the
    # original first and again after restoration.
    big_tail_rms=float(np.sqrt(np.mean(signal[big-int(.24*rate):big].astype('float64')**2)))
    small_tail_rms=float(np.sqrt(np.mean(signal[small-int(.24*rate):small].astype('float64')**2)))
    prepared,small,pauses=_cap_internal_pauses(signal[:big]*gain,rate,small,cancel_check,
        _activity=_pause_activity)
    big=len(prepared)
    sf.write(path, prepared, rate, subtype='FLOAT')
    check()
    record=dict(revision=REVISION, big_seconds=big/rate,
        small_seconds=small/rate, small_frames=math.ceil(small/rate*12.5-1e-8),
        policy=POLICIES[REVISION], silence_added=False,
        big_end_kind=big_kind,small_end_kind=small_kind,
        source_start_frame=start_frame,source_start_seconds=start_frame/rate,
        source_start_kind=start_kind,speech_preroll_ms=20 if _guarded_edges else 2 if head else 64,gain=gain,
        detector_preroll_ms=64,quiet_edge_policy=edges['policy'],
        quiet_edges=edges,small_quiet_edges=small_edges,
        tail_policy='pcm-backed-near-zero-v1'if _guarded_edges else'after-last-detected-speech-v1',
        big_removed_quiet_tail_frames=original_big-(big+head),
        small_removed_quiet_tail_frames=original_small-(small+head),
        detector='silero-vad-v6',detector_sha256=DETECTOR_SHA256,
        samplerate=rate,big_end_frame=big,small_end_frame=small,
        interior_pauses=pauses,big_tail_rms=big_tail_rms,small_tail_rms=small_tail_rms)
    if _guarded_edges:record['guarded_source_edges']=guarded_record
    return path,record


def bind(bank, windows):
    """Bind only internally prepared metadata to the exact saved Big bank."""
    import numpy as np
    record = dict(windows)
    value = np.load(bank, allow_pickle=False)
    if (value.dtype != np.dtype('float32') or value.ndim != 3 or
            value.shape[0] != 1 or value.shape[2] != 1024 or
            not np.isfinite(value).all()):
        raise ValueError('Reference windows require a finite April English bank')
    count = record.get('small_frames')
    revision=record.get('revision')
    if (type(revision)is not int or revision not in POLICIES or type(count) is not int or
            not 1 <= count <= min(125, value.shape[1]) or
            record.get('silence_added') is not False or
            record.get('policy') != POLICIES[revision] or
            not 0<record.get('small_seconds',0)<=record.get('big_seconds',0)<=30 or
            (revision==1 and(abs(record['small_seconds']*12.5-count)>1e-6 or
                abs(record['big_seconds']*12.5-value.shape[1])>1e-6))or
            (revision==2 and(not _valid_v2(record)or record.get('big_encoded_frames')!=value.shape[1]))):
        raise ValueError('Invalid Pocket reference window record')
    if revision==2:
        if record.get('small_reference_same_as_big')is True:
            if count!=value.shape[1]or record['small_end_frame']!=record['big_end_frame']:
                raise ValueError('Invalid shared short reference')
        else:_unpack_small(record)
    record.update(bank_sha256=sha(bank), big_frames=value.shape[1])
    return record


def small_frames(bank, bank_hash=None):
    """No record means legacy behavior. A present broken record fails closed."""
    path = Path(bank).with_suffix('.pocket-voice.json')
    if not path.is_file():
        return None
    with path.open('rb') as stream:raw=stream.read(1024*1024+1)
    if b'"reference_windows"' not in raw:
        return None
    if len(raw)>1024*1024:raise ValueError('Pocket voice metadata exceeds its budget')
    record = json.loads(raw)['reference_windows']
    if not isinstance(record,dict):raise ValueError('Invalid Pocket reference windows')
    count = record.get('small_frames')
    revision=record.get('revision')
    if (type(revision)is not int or revision not in POLICIES or type(count) is not int or
            not 1 <= count <= 125 or record.get('silence_added') is not False or
            record.get('policy') != POLICIES[revision] or
            (revision==2 and not _valid_v2(record))or
            record.get('bank_sha256') != (bank_hash or sha(bank))):
        raise ValueError('Pocket reference windows do not match this bank; rebuild it from the source')
    return count


def pack_small(record, big, small):
    """Store a bounded independent short encoding in the existing atomic sidecar.

    No extra discoverable bank/name or filesystem pointer. Raw FP32,not pickle,
    and no compression/decompression or arbitrary shape/allocation requested.
    """
    import numpy as np
    for value in(big,small):
        if value.dtype!=np.dtype('float32')or value.ndim!=3 or value.shape[0]!=1 or value.shape[2]!=1024 or not np.isfinite(value).all():
            raise ValueError('Invalid independent Pocket reference encoding')
    if not 1<=small.shape[1]<=125 or not small.shape[1]<=big.shape[1]:
        raise ValueError('Independent Small reference exceeds its duration budget')
    record['small_frames']=int(small.shape[1]);record['big_encoded_frames']=int(big.shape[1])
    same=record['small_end_frame']==record['big_end_frame']
    record['small_reference_same_as_big']=same
    if same:return
    raw=np.ascontiguousarray(small,dtype='<f4').tobytes()
    record['small_reference']=dict(format='fp32-le-1xTx1024',frames=int(small.shape[1]),
        sha256=hashlib.sha256(raw).hexdigest(),data=base64.b64encode(raw).decode('ascii'))


def _unpack_small(record):
    import numpy as np
    row=record.get('small_reference');count=record.get('small_frames')
    if not isinstance(row,dict)or type(count)is not int or not 1<=count<=125:
        raise ValueError('Missing independent Small reference')
    if row.get('format')!='fp32-le-1xTx1024'or row.get('frames')!=count or type(row.get('data'))is not str or len(row['data'])>683000:
        raise ValueError('Invalid independent Small reference envelope')
    try:raw=base64.b64decode(row['data'],validate=True)
    except(ValueError,TypeError)as error:raise ValueError('Invalid independent Small reference data')from error
    if len(raw)!=count*1024*4 or hashlib.sha256(raw).hexdigest()!=row.get('sha256'):
        raise ValueError('Independent Small reference checksum mismatch')
    value=np.frombuffer(raw,dtype='<f4').reshape(1,count,1024)
    if not np.isfinite(value).all():raise ValueError('Invalid independent Small reference values')
    return value,row['sha256']


def independent_small(bank, bank_hash=None):
    # small_frames performs the existing parent-bank hash/policy validation.
    if small_frames(bank,bank_hash)is None:return None
    record=json.loads(Path(bank).with_suffix('.pocket-voice.json').read_text('utf8'))['reference_windows']
    if record['revision']==1 or record.get('small_reference_same_as_big')is True:return None
    return _unpack_small(record)
