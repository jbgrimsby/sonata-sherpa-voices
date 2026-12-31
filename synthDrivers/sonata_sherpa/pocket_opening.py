"""English Pocket PCM opening treatment;not a generic noise gate.

The helper owns this per-request filter before transport,not NVDA or a player.
No text,bank,voice/model or output-sample changes beyond one optional prefix.
Uses the already bundled MIT SileroV6 graph and existing reference VAD contract.
"""
import hashlib
import json
import math
from pathlib import Path
import time

import numpy as np

MODEL_SHA256='4cbf549b8326f60f80f2536d9eefeb450a9abe83365a098031c89719f1be17d2'
# Historical constant names retained for old diagnostic callers. Jim accepted
# the bounded long/zero-fixed-lead treatment;it is now the English default.
PRIVATE_LONG_OPENING_BUILD=True
PRIVATE_NOISE_OPENING_BUILD=True


class Detector:
    def __init__(self):
        import onnxruntime as ort
        model=Path(__file__).resolve().parents[2]/'resources/pocket_vad/silero_vad_v6.onnx'
        if model.stat().st_size!=1245151 or hashlib.sha256(model.read_bytes()).hexdigest()!=MODEL_SHA256:
            raise ValueError('Opening trial detector integrity mismatch')
        options=ort.SessionOptions();options.intra_op_num_threads=options.inter_op_num_threads=1
        options.enable_cpu_mem_arena=False;options.log_severity_level=3
        self.session=ort.InferenceSession(str(model),options,providers=['CPUExecutionProvider'])
        if [v.name for v in self.session.get_inputs()]!=['input','h','c']:
            raise ValueError('Opening trial detector contract mismatch')

    def step(self,frame,context,h,c):
        p,h,c=self.session.run(None,dict(input=np.concatenate((context,frame))[None],h=h,c=c))
        value=float(np.asarray(p).reshape(-1)[0])
        if not math.isfinite(value) or not 0<=value<=1:
            raise ValueError('Invalid opening trial probability')
        return value,h,c


def trial_for(host,engine,emit,*,enabled=False):
    """Explicit option or private-build activation;no user config/UI change."""
    if enabled is not True and host.options.get('_pocket_opening_filter_trial') is not True:
        return None
    if getattr(engine,'sample_rate',None)!=24000:return None
    analysis_frames=32
    long_opening=host.options.get('_pocket_opening_long_trial',PRIVATE_LONG_OPENING_BUILD) is True
    if engine.__class__.__name__=='PocketTTSCpp':
        if engine.bundle_dir.name not in('onnx','standard-onnx','fastdec-onnx'):return None
        bundle_path=engine.bundle_dir/'bundle.json'
        bundle=json.loads(bundle_path.read_text('utf8'))
        known=bundle.get('language')in('english_2026-04','en-wer-rl-6l-202610')
        # The already published Standard export retains its original QA name.
        # Admit its exact pinned metadata,not arbitrary similarly named graphs.
        if not known and not(engine.bundle_dir.name=='standard-onnx'and bundle.get('language')=='qa-wer-rl'
            and hashlib.sha256(bundle_path.read_bytes()).hexdigest()=='4300d3f361143ee851396b2c7569a9d3c4256abbf960ddb888ecc4cbc9156a62'):return None
        packet_budget=2
        if long_opening:
            # Separate inactive experiment:up to2048ms of AUDIO,not a timer.
            # Native speech/ambiguous activity still releases immediately.
            packet_budget=8;analysis_frames=64
    elif engine.__class__.__name__=='PocketTTSRust':
        if (getattr(engine,'definition',None)or{}).get('bundle')not in('english_7m_2026-10','english_2m_2026-10'):
            return None
        # Rust transports80ms per packet;C++ normally sends80+320ms first.
        # Same400ms AUDIO evidence ceiling,not a weaker speech threshold.
        packet_budget=5
        if long_opening:
            # Rust transports80ms packets:26 cover the SAME2048ms analysis
            # plus resampler lookahead. Eight packets would stop at640ms.
            packet_budget=26;analysis_frames=64
    else:return None
    if host.options.get('_pocket_noise_opening_trial',PRIVATE_NOISE_OPENING_BUILD) is True:
        started=time.perf_counter()
        initialization_error=None
        if not getattr(host,'_noise_opening_ready',False):
            # Pay numpy's one-time FFT/statistics initialization BEFORE native
            # generation,not while the first typing PCM is being withheld.
            try:
                noise_opening_boundary(bytes(3120*2))
                host._noise_opening_ready=True
            except Exception as error:
                # Only optional analysis initialization failed. Keep the
                # selected model and all native audio,not a synth fallback.
                initialization_error=type(error).__name__
        speech_detector=None
        speech_error=None
        # Qualified here only for the current English Big Fast graph. Other
        # sizes/checkpoints retain their already accepted noise-only behavior.
        speech_eligible=(engine.__class__.__name__=='PocketTTSCpp'
            and engine.bundle_dir.name=='onnx'and bundle.get('language')=='en-wer-rl-6l-202610')
        if speech_eligible and host.options.get('_pocket_speech_onset_fallback',True) is True:
            try:
                speech_detector=getattr(host,'_private_opening_detector',None)
                if speech_detector is None:
                    speech_detector=Detector();host._private_opening_detector=speech_detector
            except Exception as error:speech_error=type(error).__name__
        cls=SpeechOpeningFilter if speech_detector is not None else NoiseOpeningFilter
        if speech_detector is not None and host.options.get('_pocket_rumble_opening',True) is True:
            cls=RumbleOpeningFilter
        result=cls(speech_detector,emit,chunk_budget=packet_budget,analysis_frames=analysis_frames)
        if speech_error:result.metrics['speechDetectorSetupError']=speech_error
        result._noise_initialization_error=initialization_error
        result.metrics.update(policy='noise-floor-zero-prefix',noiseFrameMs=10,
            noiseFrameBudget=208,retainedLeadMs=0)
        result.metrics['detectorInitMs']=(time.perf_counter()-started)*1000
        return result
    # Cache only this small inference session;recurrent state is per request.
    started=time.perf_counter()
    detector=getattr(host,'_private_opening_detector',None)
    if detector is None:
        detector=Detector();host._private_opening_detector=detector
    # Big reuses its existing reserve. Small may wait up to three additional
    # short packet arrivals;measure that cost rather than call it zero overhead.
    result=OpeningFilter(detector,emit,chunk_budget=packet_budget,analysis_frames=analysis_frames)
    result.metrics['detectorInitMs']=(time.perf_counter()-started)*1000
    return result


class OpeningFilter:
    """Bounded cumulative resampling,causal VAD and exact original PCM suffix.

    Conversion is recomputed only over<=1056ms opening PCM(default)or2080ms
    (explicit private long trial)and processed VAD
    frames are never revisited. Sixteen detector samples(1ms)lookahead keeps block edges
    independent of incoming chunk sizes;tests compare against whole-prefix
    conversion. Output is the ORIGINAL24k PCM,not resampled detector audio.
    """
    def __init__(self,detector,emit,chunk_budget=None,analysis_frames=32):
        if analysis_frames not in(32,64):raise ValueError('Unqualified opening analysis budget')
        self.detector=detector;self.emit=emit;self.pending=bytearray();self.open=False;self.cancelled=False
        self.parts=[];self.chunk_budget=chunk_budget
        self.analysis_frames=analysis_frames
        self.probabilities=[];self.h=np.zeros((1,1,128),np.float32);self.c=self.h.copy()
        self.context=np.zeros(64,np.float32);self.started=time.perf_counter()
        self.metrics=dict(policy='private-silero-v6-prefix96',reason='pending',cutSamples=0,
            inputSamples=0,outputSamples=0,detectorMs=0.,resampleMs=0.,processedFrames=0,
            firstIncomingMs=None,firstOutgoingMs=None,decisionMs=None,arrivals=[],chunkBudget=chunk_budget,
            analysisFramesBudget=analysis_frames)

    def _emit(self,pcm):
        if not pcm:return
        if self.metrics['firstOutgoingMs'] is None:
            self.metrics['firstOutgoingMs']=(time.perf_counter()-self.started)*1000
        self.metrics['outputSamples']+=len(pcm)//2;self.emit(pcm)

    def _release(self,cut,reason):
        self.open=True;self.metrics['cutSamples']=cut;self.metrics['reason']=reason
        self.metrics['decisionMs']=(time.perf_counter()-self.started)*1000
        parts=self.parts;self.parts=[];self.pending.clear();skip=cut*2
        # Keep native transport packet boundaries. Joining kept packets would
        # force the unchanged adaptive player to wait for a second packet again.
        for part in parts:
            n=min(skip,len(part));skip-=n;self._emit(part[n:])

    def _consider(self):
        p=self.probabilities;i=len(p)-1
        # These observations mathematically prevent any later nonzero cut
        # under the qualified policy. Keep PCM immediately instead of waiting
        # for two confident frames just to reach the same no-cut decision.
        if ((i<5 and p[i]>=.1)or(.1<=p[i]<.15)
                or(i and p[i]<.15 and p[i-1]>=.15)):
            return 0,'early_irrevocable_veto_kept'
        if i and p[i]>=.5 and p[i-1]>=.5:
            edge=i-1
            while edge and p[edge-1]>=.15:edge-=1
            cut=0 if edge<5 or any(v>=.1 for v in p[:edge]) else (edge-3)*768
            return cut,'low_prefix_then_confident_speech'if cut else'early_or_ambiguous_kept'
        elif i==1 and any(v>=.15 for v in p[:2]):
            return 0,'immediate_possible_speech_kept'
        elif i>=self.analysis_frames-1:
            return 0,'uncertain_or_timeout_kept'

    def _analyze(self,finished=False):
        import sys
        # Same bundled resampler location used by sonata_pocket_speech_activity.
        # The embedded helper deliberately does not inherit the host venv paths.
        library=str(Path(__file__).resolve().with_name('lib'))
        if library not in sys.path:sys.path.insert(0,library)
        import miniaudio
        started=time.perf_counter()
        converted=miniaudio.convert_frames(miniaudio.SampleFormat.SIGNED16,1,24000,
            bytes(self.pending[:(self.analysis_frames+1)*1536]),miniaudio.SampleFormat.FLOAT32,1,16000)
        audio=np.frombuffer(converted,dtype=np.float32)
        self.metrics['resampleMs']+=(time.perf_counter()-started)*1000
        # No artificial padding into a speech decision. EOF keeps short frames.
        count=min(self.analysis_frames,max(0,(len(audio)-(0 if finished else 16))//512))
        while len(self.probabilities)<count and not self.open:
            i=len(self.probabilities);frame=audio[i*512:(i+1)*512]
            started=time.perf_counter()
            p,self.h,self.c=self.detector.step(frame,self.context,self.h,self.c)
            self.metrics['detectorMs']+=(time.perf_counter()-started)*1000
            if not math.isfinite(p) or not 0<=p<=1:raise ValueError('Invalid opening probability')
            self.context=frame[-64:].copy();self.probabilities.append(p)
            self.metrics['processedFrames']=len(self.probabilities)
            choice=self._consider()
            if choice is not None:return choice

    def feed(self,pcm):
        if self.cancelled:return
        if len(pcm)%2:raise ValueError('Invalid monoPCM opening input')
        if not pcm:return
        at=(time.perf_counter()-self.started)*1000
        if self.metrics['firstIncomingMs'] is None:self.metrics['firstIncomingMs']=at
        if len(self.metrics['arrivals'])<32:self.metrics['arrivals'].append(dict(atMs=at,samples=len(pcm)//2))
        self.metrics['inputSamples']+=len(pcm)//2
        if self.open:self._emit(pcm);return
        # The trial cannot impose unbounded buffering on a changed producer.
        if len(self.pending)+len(pcm)>max(96000,(self.analysis_frames+12)*1536):
            self.pending.extend(pcm);self.parts.append(pcm);self._release(0,'oversize_kept');return
        self.pending.extend(pcm)
        self.parts.append(pcm)
        try:choice=self._analyze()
        except Exception as error:
            # Detector-only failure cannot break speech,change model or recover
            # missing text by guessing. Release the original buffered PCM.
            self.metrics['detectorError']=type(error).__name__;choice=(0,'detector_error_kept')
        # Transport/output errors must propagate,not be caught as VAD failures.
        if choice is not None:self._release(*choice)
        elif self.chunk_budget is not None and len(self.parts)>=self.chunk_budget:
            self._release(0,'existing_startup_budget_kept')

    def finish(self,cancelled=False):
        if cancelled:
            self.pending.clear();self.parts=[];self.open=True;self.cancelled=True;self.metrics['reason']='cancelled';return
        if not self.open:
            try:choice=self._analyze(finished=True)
            except Exception as error:
                self.metrics['detectorError']=type(error).__name__;choice=None
            self._release(*(choice if choice is not None else(0,'short_or_uncertain_kept')))


def _noise_profile_shape(frame):
    """Exact previously auditioned noise-profile feature;detector audio only."""
    power=np.abs(np.fft.rfft((frame-frame.mean())*np.hanning(len(frame))))**2+1e-18
    bands=np.array([sum(power[a:b])for a,b in((1,3),(3,6),(6,11),(11,21),(21,41),(41,121))])
    return bands/max(float(sum(bands)),1e-18)


def noise_opening_boundary(raw):
    """Only a stable noise profile followed by a level rise can trim PCM.

    24k monoS16,10ms frames;profile20..100ms,12dB sustained rise/30ms,
    backtrack to6dB or spectral change. ZERO fixed retained lead. The initial
    pulse is excluded from statistics ONLY,never automatically removed.
    This is an inferred acoustic edge,not universal speech/noise certainty.
    """
    audio=np.frombuffer(raw,dtype='<i2').astype(np.float64)/32768
    n=min(len(audio)//240,208);audio=audio[:n*240]
    detail=dict(policy='noise-floor-zero-prefix',noiseFrameMs=10,analyzedFrames=n,retainedLeadMs=0)
    def keep(reason):return dict(detail,cutSamples=0,reason=reason,decisionFrames=n)
    if n<13:return keep('too_short_for_noise_profile')
    frames=audio.reshape(-1,240);rms=np.sqrt(np.mean(frames*frames,axis=1))
    p=rms[2:10];floor=float(np.quantile(p,.9));early=float(np.median(p[:4]));late=float(np.median(p[4:]))
    detail.update(noiseRMS=floor,profileLevelTrend=late/max(early,1e-12))
    if max(early,late)/max(min(early,late),1e-12)>2:return keep('profile_level_trend_uncertain')
    shapes=np.array([_noise_profile_shape(f)for f in frames]);reference=np.median(shapes[2:10],axis=0)
    reference/=max(float(sum(reference)),1e-18)
    drift=float(np.quantile(np.sum(np.abs(shapes[2:10]-reference),axis=1),.75))
    detail['profileShapeDrift']=drift
    silent=bool(np.max(np.abs(frames[:10]))<=1/32768)
    if not silent and drift>.50:return keep('profile_spectrum_variable')
    base=audio[480:2400]-np.mean(audio[480:2400]);acf=[]
    for lag in range(48,385,8):
        x,y=base[:-lag],base[lag:];acf.append(float(x@y/max(np.sqrt((x@x)*(y@y)),1e-18)))
    periodic=any(acf[i]>.50 and acf[i]-max(acf[i-3],acf[i+3])>.12 for i in range(3,len(acf)-3))
    detail['periodicPeak']=periodic
    if periodic:return keep('periodic_or_voiced_profile_kept')
    high=max(floor*4,4/32768);weak=max(floor*2,2/32768)
    rise=None
    for end in range(12,n):
        if np.all(rms[end-2:end+1]>=high):rise=end-2;break
    if rise is None:return keep('no_clear_sustained_rise_kept')
    onset=rise
    for i in range(10,rise+1):
        changed=bool(i+1<n and np.all(np.sum(np.abs(shapes[i:i+2]-reference),axis=1)>.50))
        if rms[i]>=weak or(changed and not silent):onset=i;break
    cut=onset*240
    if cut>48000:return keep('prefix_over_budget_kept')
    detail.update(riseFrame=rise,onsetFrame=onset,decisionFrames=rise+3,thresholdRMS=high,
        cutSamples=cut,reason='stable_noise_then_level_rise')
    return detail


class NoiseOpeningFilter(OpeningFilter):
    """One-shot noise-floor opening;all original transport/cancel code reused."""
    def _analyze(self,finished=False):
        initialization_error=getattr(self,'_noise_initialization_error',None)
        if initialization_error:
            self.metrics['noiseInitializationError']=initialization_error
            return 0,'noise_initialization_error_kept'
        count=min(len(self.pending)//480,208)
        # A partial10ms frame cannot change this decision. Avoid repeating
        # FFT/statistics on fragmented transport input while awaiting it.
        if not finished and count==getattr(self,'_noise_seen_frames',-1):return None
        self._noise_seen_frames=count
        started=time.perf_counter()
        result=noise_opening_boundary(bytes(self.pending[:208*480]))
        elapsed=(time.perf_counter()-started)*1000
        self.metrics['detectorMs']+=elapsed
        self.metrics.update(policy='noise-floor-zero-prefix',noiseFrameMs=10,
            noiseFrameBudget=208,retainedLeadMs=0,processedFrames=result['analyzedFrames'])
        if result['reason']in('too_short_for_noise_profile','no_clear_sustained_rise_kept'):
            return (0,'eof_noise_uncertain_kept')if finished else None
        for key in('noiseRMS','onsetFrame','riseFrame','profileShapeDrift','periodicPeak'):
            if key in result:self.metrics[key]=result[key]
        return result['cutSamples'],result['reason']


class SpeechOpeningFilter(NoiseOpeningFilter):
    """Keep qualified noise cuts;try the existing guarded VAD on refusals.

    No lower speech threshold or shorter96ms consonant margin. A VAD veto is
    sticky for the request. It cannot erase an earlier possible speech frame.
    Native packet/cancel/output ownership and the original PCM suffix remain.
    """
    def _analyze(self,finished=False):
        noise=super()._analyze(finished)
        # Repeated partial input cannot change either detector's evidence.
        # Still allow EOF to resolve a prior incomplete detector window.
        if not hasattr(self,'_speech_choice'):
            self._speech_choice=None
        if self._speech_choice is None:
            try:self._speech_choice=OpeningFilter._analyze(self,finished)
            except Exception as error:
                self.metrics['speechDetectorError']=type(error).__name__
                self._speech_choice=(0,'speech_detector_error_kept')
        self.metrics['speechFallbackAvailable']=True
        self.metrics['speechFrames']=len(self.probabilities)
        if noise is not None:
            if noise[0]:return noise
            self._noise_refusal=noise
        # Preserve current noise policy's pending/EOF and startup budget.
        if getattr(self,'_noise_refusal',None)is None:return None
        if self._speech_choice is not None:
            if self._speech_choice[0]:
                self.metrics['noiseRefusal']=self._noise_refusal[1]
                self.metrics['boundaryDetector']='guarded-speech-fallback'
                return self._speech_choice
            return self._noise_refusal
        if finished:return self._noise_refusal
        return None


def rumble_profile(raw):
    """Independent low-frequency profile,not a speaker/loudness lookup.

    Seven overlapping40ms windows across40..200ms reduce the stochastic
    variation of10ms spectra. Keep the existing.50 spectral drift bound and
    require dominant sub150Hz energy. Near-digital-silence belongs to the
    accepted speech path,not a noise-profile estimate at quantization floor.
    """
    audio=np.frombuffer(raw,dtype='<i2').astype(np.float64)/32768
    if len(audio)<4800:return dict(eligible=False,reason='rumble_profile_incomplete')
    rows=[]
    for ms in range(0,161,20):
        x=audio[ms*24:(ms+40)*24];x=x-x.mean()
        power=np.abs(np.fft.rfft(x*np.hanning(len(x))))**2+1e-18
        total=float(sum(power));bands=np.array([sum(power[a:b])for a,b in((4,12),(12,24),(24,44),(44,84),(84,164),(164,481))])
        shape=bands/max(float(sum(bands)),1e-18)
        rms=float(np.sqrt(np.mean(x*x)))
        rows.append(dict(shape=shape,low=float(sum(power[:6])/total),rms=rms,
            mid=rms*float(np.sqrt(sum(power[10:])/total))))
    profile=rows[2:];reference=np.median([r['shape']for r in profile],axis=0);reference/=sum(reference)
    drift=float(np.quantile([sum(abs(r['shape']-reference))for r in profile],.75))
    low=float(np.median([r['low']for r in profile]));floor=float(np.quantile([r['mid']for r in profile],.9))
    rms=float(np.median([r['rms']for r in profile]))
    detail=dict(eligible=False,reason='not_qualified_rumble',rumbleShapeDrift=drift,
        rumbleLowShare=low,rumbleMidFloor=floor,rumbleRMS=rms)
    # No new fixed amplitude speech threshold. This floor merely refuses to
    # classify quantization-scale input as a measured tonal-noise profile.
    if drift>.50 or low<.70 or rms<8/32768:return detail
    # An earlier distinct consonant/burst cannot be erased by the later hum.
    if any(r['mid']>max(2*floor,8/32768)for r in rows[:2]):
        detail['reason']='earlier_nonrumble_activity_kept';return detail
    detail.update(eligible=True,reason='low_frequency_rumble_profile')
    return detail


def rumble_opening_boundary(raw,probabilities,profile):
    """Corroborated rumble AND later confident speech;original PCM suffix.

    This second model-specific proof does not weaken the accepted VAD rule.
    It can distinguish a narrow rumble class despite weak false speech scores,
    but retains any stronger early activity,short/ambiguous input,or failed
    profile. The96ms guard remains and an earlier speech-band rise can only
    move the proposed cut EARLIER,never later into speech.
    """
    detail=dict(profile,cutSamples=0,reason='rumble_speech_pending')
    if not profile.get('eligible'):return detail
    p=list(probabilities)
    pair=next((i for i in range(1,len(p))if p[i]>=.5 and p[i-1]>=.5),None)
    if pair is None:return detail
    edge=pair-1
    while edge and p[edge-1]>=.2:edge-=1
    if edge<5 or any(v>=.2 for v in p[:edge]):
        detail['reason']='earlier_possible_speech_kept';return detail
    cut=(edge-3)*768
    audio=np.frombuffer(raw,dtype='<i2').astype(np.float64)/32768
    # Backtrack against the independently measured speech-band floor,using
    # two consecutive40ms windows and another20ms before their start.
    threshold=max(2*profile['rumbleMidFloor'],8/32768);active=[]
    for ms in range(0,min(len(audio)//24-39,pair*32+32),20):
        x=audio[ms*24:(ms+40)*24];x=x-x.mean()
        power=np.abs(np.fft.rfft(x*np.hanning(len(x))))**2+1e-18
        mid=float(np.sqrt(np.mean(x*x))*np.sqrt(sum(power[10:])/sum(power)))
        active.append((ms,mid>threshold))
    for i in range(1,len(active)):
        if active[i][1]and active[i-1][1]:
            cut=min(cut,max(0,active[i-1][0]-20)*24);break
    if cut<=0 or cut>48000:
        detail['reason']='rumble_boundary_uncertain_kept';return detail
    detail.update(cutSamples=cut,reason='rumble_then_confident_speech',rumbleSpeechEdgeFrame=edge)
    return detail


class _SpeechEvidence(OpeningFilter):
    # Read all available bounded VAD evidence,without making output decisions.
    def _consider(self):return None


class RumbleOpeningFilter(SpeechOpeningFilter):
    """A second proof for low-frequency rumble,only after old paths refuse."""
    def _analyze(self,finished=False):
        self.metrics['rumbleFallbackAvailable']=True
        choice=super()._analyze(finished)
        if choice is None or choice[0]:return choice
        if self.metrics.get('speechDetectorError')or self.metrics.get('noiseInitializationError'):return choice
        if len(self.pending)<9600:
            return choice if finished else None
        if not hasattr(self,'_rumble_profile'):
            self._rumble_profile=rumble_profile(bytes(self.pending[:9600]))
        profile=self._rumble_profile
        self.metrics['rumbleProfileReason']=profile['reason']
        if not profile['eligible']:return choice
        if not hasattr(self,'_rumble_evidence'):
            self._rumble_evidence=_SpeechEvidence(self.detector,lambda pcm:None,analysis_frames=self.analysis_frames)
        probe=self._rumble_evidence;probe.pending=self.pending
        before=probe.metrics['detectorMs']+probe.metrics['resampleMs']
        try:
            probe._analyze(finished)
            result=rumble_opening_boundary(bytes(self.pending[:208*480]),probe.probabilities,profile)
        except Exception as error:
            self.metrics['rumbleDetectorError']=type(error).__name__;return choice
        self.metrics['detectorMs']+=probe.metrics['detectorMs']+probe.metrics['resampleMs']-before
        self.metrics.update({k:v for k,v in result.items()if k.startswith('rumble')})
        self.metrics['rumbleSpeechFrames']=len(probe.probabilities)
        if result['cutSamples']:
            self.metrics['boundaryDetector']='corroborated-low-frequency-rumble'
            return result['cutSamples'],result['reason']
        if result['reason']=='rumble_speech_pending'and not finished:return None
        return choice
