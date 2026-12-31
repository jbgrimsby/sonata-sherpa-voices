"""One bounded source/voice audition, with no installed bank until adoption.

The caller owns UI/playback and serializes operations. Original media is never
changed. Existing checked download and reference decoders are reused; encoder
output stays in memory, and conditioning caches belong to this temporary session.
"""
from pathlib import Path
import shutil
import tempfile
import queue
import threading

MEDIA_SUFFIXES = ('.wav', '.flac', '.ogg', '.mp3', '.m4a', '.webm')


class Prefetch:
    """Prepare bounded Pocket PCM during source playback; never play it early."""
    BLOCK_BYTES = 24000  # Quarter second of24kHz,16-bit,identical stereo.
    QUEUE_BLOCKS = 8     # At most two seconds/192kB of queued generated PCM.

    def __init__(self, session, chunks):
        self.session, self.chunks = session, tuple(chunks)
        self._queue = queue.Queue(self.QUEUE_BLOCKS)
        self._stop = threading.Event()
        self.first_ready = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True, name='PocketPreviewPreparation')

    def start(self):
        self._thread.start()

    def _put(self, kind, value):
        while not self._stop.is_set():
            self.session.check()
            try:
                self._queue.put((kind, value), timeout=.05)
                if kind == 'pcm':self.first_ready.set()
                return
            except queue.Full:
                pass
        raise InterruptedError('Pocket preview preparation stopped')

    def _run(self):
        stream = None
        error = None
        try:
            stream = self.session.voice_pcm(self.chunks)
            for data in stream:
                for offset in range(0, len(data), self.BLOCK_BYTES):
                    self._put('pcm', data[offset:offset+self.BLOCK_BYTES])
        except Exception as failure:
            error = failure
        finally:
            try:
                if stream is not None:stream.close()
            except Exception as failure:
                error = error or failure
            if not self._stop.is_set():
                try:self._put('error' if error else 'done', error)
                except InterruptedError:pass

    def __iter__(self):
        while not self._stop.is_set():
            self.session.check()
            try:kind, value = self._queue.get(timeout=.05)
            except queue.Empty:continue
            if kind == 'done':return
            if kind == 'error':raise value
            yield value
        raise InterruptedError('Pocket preview preparation stopped')

    def close(self):
        self._stop.set()
        if self._thread.ident is not None:
            self._thread.join()  # Join generation before the owner frees it.
        while not self._queue.empty():
            try:self._queue.get_nowait()
            except queue.Empty:break


def stereo_pcm(samples):
    import numpy as np
    signal = np.asarray(samples, dtype=np.float32)
    if signal.ndim != 1 or not np.isfinite(signal).all():
        raise ValueError('Invalid Pocket preview audio')
    mono = (np.clip(signal, -1., 1.) * 32767).astype('<i2')
    return np.repeat(mono[:, None], 2, axis=1).tobytes()


class Session:
    def __init__(self, target, item, languages, engine_factory, *, source=None,
                 opener=None, restore=None, cancel_check=None):
        self.target, self.item = dict(target), dict(item)
        self.languages, self.engine_factory = languages, engine_factory
        self.source = Path(source).resolve() if source is not None else None
        self.opener, self.restore = opener, restore
        self.cancel_check = cancel_check
        self._temporary = None
        self.folder = self.source_wav = self.voice_wav = None
        self.engine = self.embedding = self.prepared_voice = None
        self.reference_windows = None
        self.reference_tuning = None
        self.native_variants = None
        self.source_signature = None
        self._raw_source = self._raw_signature = None
        self._closed = False

    def check(self):
        if self._closed or (self.cancel_check and self.cancel_check()):
            raise InterruptedError('Pocket audition cancelled')
        if self.source is not None and self.source_signature is not None:
            stat = self.source.stat()
            if (stat.st_size, stat.st_mtime_ns) != self.source_signature:
                raise ValueError('The source recording changed; open it again to audition the new version')

    def prepare(self):
        self.check()
        if self.source_wav is not None:
            return self.source_wav
        if self._temporary is None:
            self._temporary = tempfile.TemporaryDirectory(prefix='sonata-pocket-audition-')
            self.folder = Path(self._temporary.name)
        if self._raw_source is not None:
            raw = self._raw_source
            stat = raw.stat()
            if (stat.st_size, stat.st_mtime_ns) != self._raw_signature:
                raise ValueError('The source recording changed; open it again to audition the new version')
        elif self.source is not None:
            raw = self.source
            if raw.suffix.casefold() not in MEDIA_SUFFIXES:
                raise ValueError('Unsupported source media format')
            stat = raw.stat()
            self.source_signature = (stat.st_size, stat.st_mtime_ns)
        else:
            raw = self.folder / ('source' + self.languages.recording_suffix(self.item))
            receipt = self.languages.download(self.item, raw, self.opener, self.cancel_check)
            if receipt:
                self.item.update(receipt)
        self._raw_source = raw
        stat = raw.stat()
        self._raw_signature = (stat.st_size, stat.st_mtime_ns)
        # The encoder already limits references to30s. Bound decoding BEFORE
        # allocation too, and use that same prepared recording for both auditions.
        # Source preflight and all codec work belong to prepare_reference's
        # killable worker, not this thread: even native open can fail to return.
        prepared_item = dict(self.item, reference_duration_seconds=min(
            self.languages.reference_seconds(self.target['bundle']), self.item.get('reference_duration_seconds', 30)))
        if self.source is not None:prepared_item.setdefault('normalize_peak',.95)
        # Only explicit local selection bypasses download-size policy. Every
        # supported local codec decodes a bounded opening, never the whole file.
        # This flag is not accepted from untrusted catalog item metadata.
        options={'local_source':True} if self.source is not None else {}
        if self.target['bundle']=='english_2026-04'and self.restore is None:
            from sonata_pocket_reference_windows import prepare_source,prepare_catalog
            if self.source is not None:
                self.source_wav,self.reference_windows=prepare_source(raw,self.folder,self.cancel_check,
                    normalize_peak=prepared_item['normalize_peak'])
            else:
                self.source_wav,self.reference_windows=prepare_catalog(raw,self.folder,self.cancel_check,
                    normalize_peak=prepared_item.get('normalize_peak'),
                    seconds=prepared_item['reference_duration_seconds'])
        elif self._clone_tuning_supported():
            value=self.languages.clone_reference_support().prepare(self.target['bundle'],raw,self.folder,self.cancel_check,
                local_source=self.source is not None,normalize_peak=prepared_item.get('normalize_peak'),
                decode_only=self.restore is not None,maximum_seconds=prepared_item['reference_duration_seconds'])
            if self.restore is not None:self.source_wav=value
            else:self.source_wav,self.reference_tuning=value
        else:self.source_wav = self.languages.prepare_reference(prepared_item, raw, self.folder, self.cancel_check,**options)
        self.item['reference_duration_seconds']=prepared_item['reference_duration_seconds']
        if self.source is not None:self.item['normalize_peak']=prepared_item['normalize_peak']
        self.check()
        return self.source_wav

    def _clone_tuning_supported(self):
        if self.target['bundle']=='english_2026-04':return False
        return self.languages.clone_reference_support().supported(self.target['bundle'])

    def source_pcm(self, decoder):
        path = self.prepare()
        audio = decoder.decode_file(str(path), output_format=decoder.SampleFormat.SIGNED16,
            nchannels=2, sample_rate=24000)
        self.check()
        # A source may have speech in only one channel. Centre the audition in
        # BOTH ears without modifying the original or the encoder input.
        import numpy as np
        stereo = np.frombuffer(audio.samples.tobytes(),dtype='<i2').reshape(-1,2)
        return stereo_pcm(stereo.astype(np.float32).mean(axis=1)/32768.)

    def encode(self):
        self.prepare()
        self.check()
        if self.embedding is None:
            self.voice_wav = self.source_wav
            if self.restore is not None:
                restored = Path(self.restore(str(self.source_wav)))
                destination = self.folder/'restored-reference.wav'
                try:
                    shutil.copy2(restored,destination)
                finally:
                    # restorationHelper owns this exact unique temporary output,
                    # not an arbitrary user recording or a whole temp directory.
                    if (restored.name.startswith('sonataPocketResembleEnhanced-') and
                            restored.parent.resolve()==Path(tempfile.gettempdir()).resolve()):
                        restored.unlink(missing_ok=True)
                self.voice_wav = destination
                self.reference_windows=None
                self.reference_tuning=None
            self.check()
            if self.engine is None:
                self.engine = self.engine_factory()
            from sonata_pocket_native_recording import supported,create_pair
            if supported(self.target):
                self.embedding,self.native_variants,self.voice_wav=create_pair(self.target['root'],self.voice_wav,self.folder,self.engine,self.cancel_check)
                return self.embedding
            if (self.target['bundle']=='english_2026-04'
                    and self.engine.conditioning_dim==1024 and self.reference_windows is None):
                from sonata_pocket_reference_windows import prepare
                self.voice_wav,self.reference_windows=prepare(
                    self.voice_wav,self.folder,self.cancel_check)
            elif self._clone_tuning_supported()and self.reference_tuning is None:
                self.voice_wav,self.reference_tuning=self.languages.clone_reference_support().prepare(self.target['bundle'],self.voice_wav,
                    self.folder,self.cancel_check,local_source=True,
                    maximum_seconds=self.item['reference_duration_seconds'])
            self.check()
            value = self.languages.clone_reference_support().encode(self.engine,self.voice_wav,
                self.target['bundle'],self.reference_tuning) if self.reference_tuning is not None else self.engine.encode_voice(str(self.voice_wav))
            import numpy as np
            if (not isinstance(value, np.ndarray) or value.ndim != 3 or value.shape[0] != 1 or
                    value.shape[1] < 1 or value.shape[-1] != self.engine.conditioning_dim or
                    not np.isfinite(value).all()):
                raise ValueError('The target-model encoder produced an invalid voice')
            if self.reference_windows is not None and self.reference_windows.get('revision')==2:
                from sonata_pocket_reference_windows import pack_small
                record=self.reference_windows
                small=value
                if record['small_end_frame']!=record['big_end_frame']:
                    # Encode the exact short PCM boundary independently. Slicing
                    # Big's80ms latents can include the next word across a brief
                    # pause,or force the desired endpoint back into speech.
                    import soundfile as sf
                    with sf.SoundFile(self.voice_wav)as source:
                        signal=source.read(record['small_end_frame'],dtype='float32',always_2d=True)
                        rate=source.samplerate
                    short_path=self.folder/'speech-ended-small-reference.wav'
                    sf.write(short_path,signal,rate,subtype='FLOAT');self.check()
                    small=self.engine.encode_voice(str(short_path));self.check()
                pack_small(record,value,small)
            self.embedding = value
            # A stopped preview may hand this validated conditioning to Install
            # once its worker has joined. Playback still observes cancellation.
            self.check()
        return self.embedding

    def voice_pcm(self, chunks):
        self.encode()
        if self.prepared_voice is None:
            self.prepared_voice = self.engine.prepare_audition(self.embedding, self.folder / 'conditioning')
        for text in chunks:
            self.check()
            stream=self.engine.stream(text=text, voice=self.prepared_voice,
                target_buffer_sec=.25, cancel_check=self.cancel_check, playback_speed=1.)
            try:
                for signal in stream:
                    self.check()
                    yield stereo_pcm(signal)
            finally:
                stream.close()
        self.check()

    def installation_input(self):
        self.encode()
        return dict(bundle=self.target['bundle'], item=dict(self.item),
            reference=str(self.voice_wav), embedding=self.embedding,
            reference_windows=self.reference_windows,reference_tuning=self.reference_tuning,native_variants=self.native_variants)

    def set_restoration(self, restore):
        """Install-time choice invalidates a raw preview, but retains its source."""
        self.check()
        if restore is self.restore:return
        if self.engine is not None:self.engine.close()
        self.engine=self.embedding=self.prepared_voice=None
        self.reference_windows=None
        self.reference_tuning=None
        self.native_variants=None
        self.voice_wav=None
        if self.target['bundle']=='english_2026-04'or self._clone_tuning_supported()or self.target.get('native_english'):
            # A preview may already have capped its prepared reference. A new
            # restoration choice must begin with the retained ORIGINAL, not
            # restore that capped preview or download the catalog item again.
            self.source_wav=None
        self.restore=restore

    def close(self):
        if self._closed:
            return
        self._closed = True
        try:
            if self.engine is not None:
                self.engine.close()
        finally:
            self.engine = self.embedding = self.prepared_voice = None
            self.native_variants = None
            if self._temporary is not None:
                self._temporary.cleanup()
                self._temporary = None
