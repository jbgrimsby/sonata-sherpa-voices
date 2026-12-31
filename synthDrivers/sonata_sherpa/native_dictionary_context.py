"""Optional caller-owned dictionary context;never infer from text or reprocess.

Released NVDA lacks the proposed core command. The optional driver-opt-in Sonata
compatibility bridge can instead emit its own equivalent,owned command there.
Both explicit replacements and the bridge's unclassified native output can be
protected from further rewriting. Unmarked input acquires no dictionary provenance.
"""


def bind(sequence,command,metadata,language):
    clean=[];positions=[];current=None
    for item in sequence:
        if type(item) is command:
            source=getattr(item,'source',None);replacement=getattr(item,'replacement',None)
            if getattr(item, 'native_output_only', False) is True:
                if source is not None or type(replacement) is not str or not 0 < len(replacement) <= 16384:
                    raise ValueError('Invalid protected native output')
                current=(None,replacement)
            elif source is None and replacement is None:current=None
            elif (type(source) is str and 0<len(source)<=16384 and
                    type(replacement) is str and len(replacement)<=16384):
                current=(source,replacement)
            else:raise ValueError('Invalid native dictionary context')
            continue
        if type(item) is str and current is not None:
            if item!=current[1]:raise ValueError('Native dictionary context no longer matches its text')
            positions.append(len(clean))
            current=None
        clean.append(item)
    return clean,tuple(positions)


def reindex(sequence,command,dispatch):
    """Keep already-consumed original-review bindings after marker removal."""
    mapping={};position=0
    for index,item in enumerate(sequence):
        if type(item) is command:continue
        mapping[index]=position;position+=1
    return tuple((mapping[index],value) for index,value in dispatch if index in mapping)
