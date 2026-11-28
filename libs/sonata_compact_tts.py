"""Pinned model-only contracts for Paradee1.3 and Junco; no model imports."""
PARADEE_ID='kokoro-paradee-8m-en-int8'
JUNCO_ID='junco-en-us-v0_1'
PARADEE_BASE='https://huggingface.co/sahilmahendrakar/Paradee-8M-v1.3/resolve/81bf1454a4f8478b1d1842dc173fccd69e8e54c6'
JUNCO_BASE='https://huggingface.co/flockspeech/junco/resolve/f67a58520a62c094bcfd8fce68486628be4e0223'
PARADEE_REV='paradee-1.3-81bf1454-languages-v1'
JUNCO_REV='junco-v0.1-f67a5852-v1'
PARADEE_NAMES=['af_heart','bf_isabella','am_puck','bm_fable','hf_alpha','hm_omega','ff_siwis','em_alex']
PARADEE_LANGUAGES={
    'en':('English','en_US',[0,1,2,3]),'hi':('Hindi','hi',[4,5]),
    'fr':('French','fr_FR',[6]),'es':('Spanish','es',[7]),
}
PARADEE_ASSETS={
    'model.onnx':('onnx/paradee_int8.onnx',8462503,'f68ed87562d040693dd0dd34e99c11b35ca24294e2149b840503bd1f25a2199f'),
    'config.json':('config.json',2103,'021428dbdf35d2cc1d25f66e012ca2fef0439326eb3d60bea79955e223fdd713'),
    'MODEL_CARD.md':('README.md',134,'6006083ae9efbb42f03ff71ec40297fd3f8a35f7d72bebea54ab70db96743272'),
    'LICENSE':('LICENSE',11358,'cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30'),
}
JUNCO_ASSETS={
    'encoder.onnx':('onnx/encoder.onnx',7074814,'6c275f1f7329f91a4e2dd7f6013f3ff82091e5fe759512836f891b41d0f47ed0'),
    'decoder-int8.onnx':('onnx/decoder-int8.onnx',9814988,'2056805e1856cdbdf9ecdc04a33673c17ed1eda8ef614cd61b3a4b58d11dcf2f'),
    'vocoder.onnx':('onnx/vocoder.onnx',27075761,'37986edecdc33478490dbfcb2f8bcfdb07fcfaf4f3af0726a9c88c92907630f4'),
    'junco.json':('onnx/junco.json',340,'d6aba647409b1ef60c5b7480b40af9b9e6fd780db0bd6ab4cf5b2f572f2bef1f'),
    'LICENSE-vocos':('onnx/LICENSE-vocos',1069,'8f36ba0c214d4f487ffd7ee0b8528da9b67b459bef2d115de9cd001316589f46'),
    'LICENSE':('LICENSE',11358,'cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30'),
    'NOTICE':('NOTICE',700,'574c0681907a006aa0bc015f6bb0f98e517853fef32c2d976916df518e0492f7'),
    'MODEL_CARD.md':('README.md',9784,'9db586fe0becf20b486f4c97eca1df587a28ead433285c4de716c9e1f02c4228'),
}


def offers():
    result=[]
    for identity,name,language,lang,base,assets,revision in [
        (PARADEE_ID,'Paradee 8M','English, Hindi, French and Spanish','en-us',PARADEE_BASE,PARADEE_ASSETS,PARADEE_REV),
        (JUNCO_ID,'Junco v0.1','English (United States)','en-us',JUNCO_BASE,JUNCO_ASSETS,JUNCO_REV),
    ]:
        paradee=identity==PARADEE_ID
        item=dict(id=identity,name=name,language=language,lang=lang,
            languages=['en_US','en_GB','hi','fr_FR','es'] if paradee else ['en_US'],
            engine='Kokoro' if paradee else 'Junco',
            quality='8M INT8, four language variants' if paradee else '11.4M INT8, fixed reading voice',
            speakers=8 if paradee else 1,
            speaker_names=PARADEE_NAMES[:] if paradee else ['Junco'],
            fixed_voice=True,voice_input=paradee,compact_tts_native=True,
            model_revision=revision,required_files={n:s for n,(_p,s,_h) in assets.items()},
            url=base.split('/resolve/')[0],license='Apache-2.0' if paradee else 'Apache-2.0; Vocos MIT',
            source='Paradee by Sahil Mahendrakar; distilled from hexgrad/Kokoro-82M. The four original English speaker IDs are retained. Other presets use the existing eSpeak frontend.' if paradee else
                'Junco by Flock Speech. One US English reader trained on the public-domain LJ Speech dataset (Keith Ito and Linda Johnson). Vocos by Charactr Inc. No voice cloning. Runtime uses existing GPL eSpeak; models are downloaded separately.',
            notes='One installation; select language in Variant and speaker in Speaker.' if paradee else 'Fixed US English reading voice; CPU ONNX, no PyTorch. Numbers are prepared by Sonata; pronunciation is supplied by eSpeak.')
        if paradee:
            item['required_files'].update({'tokens.txt':0,**{'voice-'+lang+'.json':0 for lang in PARADEE_LANGUAGES}})
            item['required_components']={'paradee_languages':'1.3-v1'}
            item.update(model_url=base+'/onnx/paradee_int8.onnx',model_sha256=assets['model.onnx'][2],
                config_url=base+'/config.json',config_sha256=assets['config.json'][2],
                speaker_accents=['us','gb','us','gb','hi','hi','fr','es'])
        result.append(item)
    return result


def paradee_profile(language):
    display,tag,ids=PARADEE_LANGUAGES[language]
    accents={0:'us',1:'gb',2:'us',3:'gb'}
    return dict(id=PARADEE_ID+'-'+language,catalog_id=PARADEE_ID,catalog_engine='Kokoro',
        name='Paradee 8M',engine='kokoro_misaki',language=tag,lang=tag.replace('_','-').lower(),
        languages=['en_US','en_GB'] if language=='en' else [tag],display_language=display,
        paradee_language=language,quality=display,model='model.onnx',tokens='tokens.txt',
        model_voice_count=8,fixed_voice=True,voice_input=True,sample_rate=24000,
        speakers={str(i):PARADEE_NAMES[i] for i in ids},default_speaker=ids[0],
        speaker_accents={str(i):accents[i] for i in ids if i in accents},
        speaker_languages={str(i):('en-'+accents[i] if i in accents else {'hi':'hi','fr':'fr-fr','es':'es'}[language]) for i in ids},
        model_revision=PARADEE_REV,license='Apache-2.0')


def junco_profile():
    return dict(id=JUNCO_ID,catalog_id=JUNCO_ID,catalog_engine='Junco',name='Junco v0.1',
        engine='phoonnx',pipeline='junco_onnx',language='en_US',languages=['en_US'],
        model_config='junco.json',sample_rate=24000,speakers={'0':'Junco'},default_speaker=0,
        quality='11.4M INT8',model_revision=JUNCO_REV,license='Apache-2.0; Vocos MIT')
