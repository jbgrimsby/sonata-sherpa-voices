"""Read-only storage admission check for project downloads/builds/extractions.

No cleanup, relocation, setting changes or automatic retries are performed.
Peak budgets must include all simultaneously retained new files and temporary
copies. Existing files are already reflected in free-space measurements.
"""
from pathlib import Path
import argparse,json,math,os,shutil

GIB=1024**3
SYSTEM_RESERVE=25*GIB
SYSTEM_WARNING=35*GIB
OTHER_RESERVE=10*GIB

def decide(*,destination_free,system_free,peak_bytes,system_temp_peak=0,same_volume=True,margin=1.25):
    if peak_bytes<=0 or system_temp_peak<0:raise ValueError('An explicit positive peak budget and nonnegative system-temp budget are required')
    destination_peak=math.ceil(peak_bytes*margin)
    temp_peak=math.ceil(system_temp_peak*margin)
    system_remaining=system_free-temp_peak-(destination_peak if same_volume else 0)
    destination_remaining=destination_free-destination_peak-(temp_peak if same_volume else 0)
    reserve=SYSTEM_RESERVE if same_volume else OTHER_RESERVE
    blocked=system_remaining<SYSTEM_RESERVE or destination_remaining<reserve
    status='BLOCK' if blocked else ('WARN' if system_remaining<SYSTEM_WARNING else 'PASS')
    return {'status':status,'destinationFreeBytes':destination_free,'systemFreeBytes':system_free,'destinationPeakWithMargin':destination_peak,'systemTempPeakWithMargin':temp_peak,'estimatedSystemRemainingBytes':system_remaining,'estimatedDestinationRemainingBytes':destination_remaining,'systemReserveBytes':SYSTEM_RESERVE,'systemWarningBytes':SYSTEM_WARNING,'destinationReserveBytes':reserve,'contingencyFactor':margin,'sameVolume':same_volume,'action':'Do not start; reduce/reuse staging or use verified external storage' if blocked else 'Admission check passed; retain budget and monitor before next large stage'}

def existing_parent(path):
    p=Path(path).absolute()
    while not p.exists():
        if p.parent==p:raise FileNotFoundError(path)
        p=p.parent
    return p

def check(destination,peak_bytes,system_temp_peak=0):
    parent=existing_parent(destination)
    system=Path(os.environ.get('SystemDrive','C:')+'\\')
    same=os.stat(parent).st_dev==os.stat(system).st_dev
    result=decide(destination_free=shutil.disk_usage(parent).free,system_free=shutil.disk_usage(system).free,peak_bytes=peak_bytes,system_temp_peak=system_temp_peak,same_volume=same)
    result.update(destination=str(Path(destination).absolute()),measuredDestinationParent=str(parent),systemVolume=str(system),scope='Admission only; not a guarantee against concurrent disk use; no automatic deletion')
    return result

if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--destination',required=True);ap.add_argument('--peak-bytes',type=int,required=True);ap.add_argument('--system-temp-peak-bytes',type=int,default=0);ap.add_argument('--report')
    args=ap.parse_args();result=check(args.destination,args.peak_bytes,args.system_temp_peak_bytes)
    text=json.dumps(result,indent=2)+'\n';print(text,end='')
    if args.report:Path(args.report).write_text(text,encoding='utf-8')
    raise SystemExit(2 if result['status']=='BLOCK' else 0)
