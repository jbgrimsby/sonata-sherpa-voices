"""Official Málráðið acute name for actual received MMS spelling component."""
from .faroese_mms_eth import selected


def repair(packet,text,language,metadata,declared_language=None):
    if not selected(metadata,language,declared_language):return packet
    return[(raw,'frambroddur','bundled_faroese_mms_explicit_acute_name')
           if raw=='\u0301'and words is None else(raw,words,kind)
           for raw,words,kind in packet]
