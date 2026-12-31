"""Deadline/cancellation containment for reference-media preparation only.

Native codecs run in a disposable private Python process, never NVDA's worker
thread. This is hang containment, not an OS security sandbox. No network/model
work is performed here; checked downloads still belong to their existing owner.
"""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
DEADLINE_SECONDS = 60.
MAX_RESULT_BYTES = 8192
MAX_WAV_BYTES = 32 * 1024**2


def _stop(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=1.)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=2.)
    else:
        process.wait()


def prepare(item, recording, folder, cancel_check=None, local_source=False, *,
            _launch=None, _timeout=DEADLINE_SECONDS, _operation='decode', _guarded_edges=False):
    """Return the same reference contract, but bound even native open/close.

    Private launch/deadline seams support a simulated stuck worker in tests;
    neither comes from catalog metadata, requests or user configuration.
    """
    source = Path(recording).resolve()
    folder = Path(folder).resolve()
    if type(_guarded_edges)is not bool or (_guarded_edges and _operation not in('clone_reference_decode','clone_reference_tune')):
        raise ValueError('Invalid model-owned reference edge policy')
    if type(local_source) is not bool or not 0 < _timeout <= DEADLINE_SECONDS or _operation not in ('decode','pocket_reference_ends','pocket_source_reference','pocket_catalog_reference','clone_reference_decode','clone_reference_tune'):
        raise ValueError('Invalid audio preparation process contract')
    def check():
        if cancel_check and cancel_check():
            raise InterruptedError('Pocket audio preparation cancelled')
    check()
    # Only existing pure preparation controls cross the process boundary. Do not
    # serialize source rights/download metadata or accept a worker/timeout path.
    controls = {key: item[key] for key in ('reference_duration_seconds', 'normalize_peak') if key in item}
    request_data=dict(schema=1,source=str(source),item=controls,local_source=local_source,operation=_operation)
    if _guarded_edges:request_data['guarded_edges']=True
    request = json.dumps(request_data, allow_nan=False)
    if len(request.encode('utf8')) > 65536:
        raise ValueError('Audio preparation request exceeds its budget')
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix='.sonata-decode-', dir=folder) as name:
        job = Path(name)
        (job/'request.json').write_text(request, encoding='utf8')
        args = [str(ROOT/'speechRuntime/python.exe'), '-I', str(Path(__file__).resolve()), str(job)]
        process = (_launch or subprocess.Popen)(args, stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            # Windows limits CreateProcess current-directory length even when
            # the child can open longer absolute data paths. Neither this
            # script nor its worker relies on the job being the current folder.
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0), cwd=ROOT/'speechRuntime')
        try:
            while process.poll() is None:
                check()
                if time.monotonic()-started >= _timeout:
                    raise TimeoutError('Audio preparation exceeded its processing budget')
                time.sleep(.025)
            check()
            if time.monotonic()-started >= _timeout:
                raise TimeoutError('Audio preparation exceeded its processing budget')
            response = job/'result.json'
            if process.returncode != 0 or not response.is_file() or response.stat().st_size > MAX_RESULT_BYTES:
                raise RuntimeError('The audio preparation process failed; try another recording')
            result = json.loads(response.read_text(encoding='utf8'))
            if not isinstance(result, dict) or type(result.get('ok')) is not bool:
                raise ValueError('Invalid audio preparation result')
            if not result['ok']:
                errors = {'ValueError': ValueError, 'RuntimeError': RuntimeError,
                          'InterruptedError': InterruptedError, 'OSError': OSError}
                raise errors.get(result.get('kind'), ValueError)(result.get('message', 'Audio preparation failed'))
            reported = Path(result['path'])
            prepared = reported.resolve()
            # The no-op contract may return the exact original. Every generated
            # result must otherwise be one regular bounded WAV in this job.
            if prepared == source and _operation in('decode','clone_reference_decode'):
                check()
                return source
            maximum_bytes=64*1024**2 if _operation=='clone_reference_decode'else MAX_WAV_BYTES
            if (prepared.parent != job.resolve() or prepared.suffix.lower() != '.wav'
                    or reported.is_symlink() or not prepared.is_file()
                    or not 0 < prepared.stat().st_size <= maximum_bytes):
                raise ValueError('Audio preparation result escapes its bounded job')
            destination = folder/prepared.name
            if destination.is_symlink() or destination.resolve() == source or destination.resolve().parent != folder:
                raise ValueError('Decoded reference must not replace the original')
            check()
            if _operation not in('decode','clone_reference_decode'):
                record=result.get('reference_windows')
                if not isinstance(record,dict)or record.get('revision')!=2:
                    raise ValueError('Invalid speech-boundary record')
            os.replace(prepared, destination)
            if _operation not in('decode','clone_reference_decode'):
                return destination,record
            return destination
        finally:
            # Reap before removing output or allowing another preview to start.
            _stop(process)


def _worker(job):
    import sys
    job = Path(job).resolve()
    response = job/'result.json'
    try:
        request_path = job/'request.json'
        if request_path.stat().st_size > 65536:
            raise ValueError('Invalid audio preparation request')
        request = json.loads(request_path.read_text(encoding='utf8'))
        if (request.get('schema') != 1 or type(request.get('local_source')) is not bool
                or type(request.get('guarded_edges',False))is not bool):
            raise ValueError('Invalid audio preparation request')
        sys.path[:0] = [str(ROOT/'synthDrivers/sonata_sherpa'), str(ROOT/'libs')]
        from speech_runtime import initialize
        initialize(ROOT/'speechRuntime')
        import sonata_pocket_languages as languages
        # This replaces the old in-NVDA audition preflight. Native open is now
        # covered by the parent's deadline, including library initialization.
        source = Path(request['source'])
        operation=request.get('operation','decode')
        if operation not in ('decode','pocket_reference_ends','pocket_source_reference','pocket_catalog_reference','clone_reference_decode','clone_reference_tune'):
            raise ValueError('Unknown audio preparation operation')
        if source.suffix.casefold() in ('.wav', '.flac', '.mp3'):
            import soundfile as sf
            with sf.SoundFile(source) as audio:
                if not 8000 <= audio.samplerate <= 96000 or audio.channels not in (1, 2) or audio.frames < 1:
                    raise ValueError('Unsupported or empty speech reference format')
        if operation in ('clone_reference_decode','clone_reference_tune'):
            if not request['local_source']and source.stat().st_size>16*1024**2:
                raise ValueError('Oversized downloaded clone reference')
            # Decode only BEFORE optional restoration. No VAD/quiet-gap edits
            # until after restoration,otherwise tune now. Bound to60s total.
            source=languages._prepare_local_reference(dict(reference_duration_seconds=30),source,job,None,_speech_scan=True)
            if operation=='clone_reference_decode':result=dict(ok=True,path=str(Path(source).resolve()))
            else:
                from sonata_pocket_clone_reference import _prepare_in_process
                prepared,record=_prepare_in_process(source,job,request['item'].get('reference_duration_seconds',30),
                    normalize_peak=request['item'].get('normalize_peak'),guarded_edges=request.get('guarded_edges',False))
                result=dict(ok=True,path=str(Path(prepared).resolve()),reference_windows=record)
        elif operation in ('pocket_reference_ends','pocket_source_reference','pocket_catalog_reference'):
            import sonata_pocket_reference_windows as windows
            if operation in ('pocket_source_reference','pocket_catalog_reference'):
                if operation=='pocket_catalog_reference' and (request['local_source'] or source.stat().st_size>16*1024**2):
                    raise ValueError('Oversized or invalid downloaded reference')
                # Decode at most60s BEFORE the speech-start crop: up to30s
                # onset search plus30s speech. This prevents a noisy lead-in
                # from consuming the actual reference's duration budget.
                source=languages._prepare_local_reference(dict(reference_duration_seconds=30),source,job,None,_speech_scan=True)
            prepared,record=windows._prepare_in_process(source,job,
                _source_scan=operation in ('pocket_source_reference','pocket_catalog_reference'),
                _normalize_peak=request['item'].get('normalize_peak')if operation in ('pocket_source_reference','pocket_catalog_reference')else None,
                _maximum_seconds=request['item'].get('reference_duration_seconds',30)if operation=='pocket_catalog_reference'else 30)
            result=dict(ok=True,path=str(Path(prepared).resolve()),reference_windows=record)
        else:
            prepared = languages._prepare_reference_in_process(request['item'], source, job,
                local_source=request['local_source'])
            result = dict(ok=True, path=str(Path(prepared).resolve()))
    except Exception as error:
        result = dict(ok=False, kind=type(error).__name__, message=str(error)[:2000])
    response.write_text(json.dumps(result, ensure_ascii=True), encoding='utf8')


if __name__ == '__main__':
    import sys
    if len(sys.argv) != 2:
        raise SystemExit(2)
    _worker(sys.argv[1])
