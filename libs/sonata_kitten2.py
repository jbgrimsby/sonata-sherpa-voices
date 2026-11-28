"""Pure, frozen KittenTTS2 catalog/profile contracts (no NVDA/model imports)."""
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parent.parent
DATA=json.loads((ROOT/'resources/kitten2-models.json').read_text('utf-8'))
LANGUAGES={
    'en':('English','en_US'),'de':('German','de_DE'),'es':('Spanish','es_ES'),
    'it':('Italian','it_IT'),'pt':('Portuguese (Brazil)','pt_BR'),'ru':('Russian','ru_RU'),
    'hi':('Hindi','hi_IN'),'fr':('French','fr_FR'),'da':('Danish','da_DK'),
    'fi':('Finnish','fi_FI'),'ja':('Japanese','ja_JP'),'ko':('Korean','ko_KR'),
    'nl':('Dutch','nl_NL'),'sv':('Swedish','sv_SE'),'sw':('Swahili','sw'),
    'tr':('Turkish','tr_TR'),
}


def entry(identity):
    pieces=str(identity).split('-')
    if len(pieces)!=3 or pieces[0]!='kitten2' or pieces[1] not in DATA['families']:
        raise ValueError('Unknown Kitten2 model identity')
    family,language=pieces[1:]
    bundle=DATA['families'][family]
    if language not in bundle['languages']:raise ValueError('Unsupported Kitten2 language')
    return family,language,bundle


def store_id(identity):
    family,language,bundle=entry(identity)
    # Mini has ONE graph for all languages; Pico/Nano use a graph per language.
    return 'kitten2-'+family+('-'+language if family!='mini' else '')+'-'+bundle['revision'][:12]


def assets(identity):
    _,language,bundle=entry(identity)
    spec=bundle['languages'][language]
    names=['config.json','vocab.json','README.md',spec['model_file'],spec['voices']]
    if language=='en':names.append('g2p/cmu_misaki_us.json')
    return {name:bundle['files'][name] for name in names}


def offers():
    result=[]
    for family,bundle in DATA['families'].items():
        for language,spec in bundle['languages'].items():
            identity='kitten2-'+family+'-'+language
            voices=bundle['voices'][language]
            terms=('KittenML model and voice packs: Apache-2.0; preserve the pinned '
                   'model card. English uses the separately credited bundled '
                   'lightweight frontend; other non-Japanese languages use eSpeak NG. ')
            if language=='ja':
                terms+=('Japanese uses Misaki/Cutlet code (Apache-2.0/MIT) with '
                        'on-demand Fugashi/MeCab, jaconv and UniDic-lite; their '
                        'MIT/BSD and dictionary notices accompany those files. ')
            if language=='en':terms+='The downloaded CMU-derived name dictionary retains the original CMU BSD-style notice in CMUDICT-LICENSE.txt. '
            result.append(dict(id=identity,name='Kitten 2 '+family.title()+' — '+LANGUAGES[language][0],
                language=LANGUAGES[language][0],lang=LANGUAGES[language][1],engine='Kitten',
                quality=family.title(),speakers=len(voices),speaker_names=[v['name'] for v in voices],
                speaker_ids=list(range(len(voices))),kitten2_native=True,
                shared_model_id=store_id(identity),profile_only=True,
                model_revision='kitten2-'+bundle['revision']+'-sonata-v1',
                required_components={'kitten2':1},required_files={'voice.json':0},
                url='https://huggingface.co/'+bundle['repository']+'/blob/'+bundle['revision']+'/README.md',
                source='KittenML/KittenTTS; '+bundle['repository'],license=terms))
    return result


def profile(item,relative_store):
    family,language,bundle=entry(item['id']);spec=bundle['languages'][language]
    rel=lambda name:Path(relative_store,name).as_posix()
    voices=bundle['voices'][language]
    config=dict(catalog_id=item['id'],catalog_engine='Kitten',id=item['id'],name=item['name'],
        engine='phoonnx',pipeline='kitten2_onnx',sample_rate=24000,
        display_language=item['language'],language=LANGUAGES[language][1],quality=family.title(),
        kitten2_family=family,kitten2_language=language,phonemizer_version=bundle['phonemizer'],
        language_switch_group='kitten2-'+family,
        model=rel(spec['model_file']),voices=rel(spec['voices']),vocab=rel('vocab.json'),
        speakers={str(i):v['name'] for i,v in enumerate(voices)},
        speaker_keys={str(i):v['key'] for i,v in enumerate(voices)},default_speaker=0,
        shared_model_id=store_id(item['id']),shared_model_path=Path(relative_store).as_posix(),
        model_revision=item['model_revision'],components={'kitten2':1},
        license=item['license'],source=item['source'])
    if language=='en':config['cmu_lexicon']=rel('g2p/cmu_misaki_us.json')
    return config
