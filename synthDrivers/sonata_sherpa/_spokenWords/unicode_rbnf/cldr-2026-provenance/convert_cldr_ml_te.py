"""Convert pinned CLDR CDATA rules to bundled interpreter XML; no inference."""
import sys
sys.dont_write_bytecode=True
import hashlib,importlib.util,json,re
from pathlib import Path
from xml.etree import ElementTree as ET
TASK=Path(__file__).resolve().parent
SOURCE=TASK/'number-rule-research/cldr-ml-te-20261017'
OUT=SOURCE/'adapted'; OUT.mkdir(exist_ok=True)

def rule(parent,value,text):
    node=ET.SubElement(parent,'rbnfrule',value=str(value)); node.text=text+';'

def convert(language):
    path=SOURCE/f'{language}.xml'; text=path.read_text(encoding='utf-8')
    root=ET.fromstring(text); helpers=[]; alternative_count=0; original_sets=0
    for group in root.findall('rbnf/rulesetGrouping'):
        cdata=group.find('rbnfRules'); assert cdata is not None
        contents=cdata.text or ''; group.remove(cdata); current=None; current_name=None
        for line in contents.splitlines():
            line=line.strip()
            if not line or line.startswith('//'):continue
            if line.startswith('%') and line.endswith(':'):
                current_name=line[:-1].lstrip('%'); attrs={'type':current_name}
                if line.startswith('%%'):attrs['access']='private'
                current=ET.SubElement(group,'ruleset',attrs); original_sets+=1; continue
            assert current is not None and ':' in line and line.endswith(';'),line
            value,body=line[:-1].split(':',1); value=value.strip(); body=body.strip()
            if '|' not in body:
                rule(current,value,body); continue
            match=re.fullmatch(r'(.*?)\[([^\[\]]*)\|([^\[\]]*)\](.*)',body)
            assert match and value.isdecimal(),(language,current_name,value,body)
            prefix,nonzero,zero,suffix=match.groups(); alternative_count+=1
            helper_name=f'compat-remainder-{current_name}-{value}'
            # Explicit n/n+1 rules preserve the new zero/nonzero split. The
            # private remainder helper also keeps later exact multiples (3000,
            # 4000, etc.) in the zero form throughout a quotient rule's range.
            rule(current,value,prefix+zero+suffix)
            rule(current,int(value)+1,prefix+f'>%%{helper_name}>'+suffix)
            replacement=re.sub(r'>(%{1,2}[^<>]+)>',lambda m:'='+m[1]+'=',nonzero)
            replacement=replacement.replace('>>',f'=%{current_name}=')
            assert '>' not in replacement and '<' not in replacement,replacement
            helpers.append((group,helper_name,zero,replacement))
    for group,name,zero,nonzero in helpers:
        helper=ET.SubElement(group,'ruleset',type=name,access='private')
        rule(helper,0,zero); rule(helper,1,nonzero)
    ET.indent(root,space='  ')
    header=re.search(r'<!--(.*?)-->',text,re.S).group(1)
    rendered='<?xml version="1.0" encoding="UTF-8"?>\n<!--'+header+'-->\n<!-- Structural compatibility conversion; upstream lexical literals retained. -->\n'+ET.tostring(root,encoding='unicode')+'\n'
    assert '|' not in rendered
    target=OUT/f'{language}.xml'; target.write_text(rendered,encoding='utf-8')
    return {'language':language,'original_ruleset_count':original_sets,'conditional_alternatives_expanded':alternative_count,'private_helpers':len(helpers),'source_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'adapted_sha256':hashlib.sha256(target.read_bytes()).hexdigest(),'adapted_path':str(target)}

manifest=[convert(language) for language in ('ml','te')]
(OUT/'conversion.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
pkg=TASK/'development/sonata-text-words/synthDrivers/sonata_sherpa/_spokenWords'
spec=importlib.util.spec_from_file_location('cldr_adapter_words',pkg/'__init__.py',submodule_search_locations=[str(pkg)])
words=importlib.util.module_from_spec(spec);sys.modules[spec.name]=words;spec.loader.exec_module(words)
from cldr_adapter_words.unicode_rbnf import RbnfEngine
samples={}
for language in ('ml','te'):
    engine=RbnfEngine(language);engine.load_xml(ET.parse(OUT/f'{language}.xml').getroot())
    samples[language]={str(number):engine.format_number(number).text for number in (0,1,5,20,21,25,100,101,125,200,201,225,1000,1001,2000,2001,3000,3001,100000,100001,200000,200001,300000)}
(OUT/'samples.json').write_text(json.dumps(samples,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps({'conversion':manifest,'samples':samples},ensure_ascii=True))
