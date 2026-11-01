"""Bounded native-script Gagauz/Karakalpak cardinals from primary facts.

See sourced-lexical-data/gag-kaa-cardinal-facts.json. Existing digit tables and
zero fallback are deliberately independent. No related-language morphology.
"""
_UNITS={
 'gag':'бир ики ӱч дӧрт беш алты еди секиз докуз'.split(),
 'kaa':'бир еки үш төрт бес алты жети сегиз тоғыз'.split(),
}
_TENS={
 'gag':'он ирми отуз кырк елли алтмыш етмиш сексӓн доксан'.split(),
 'kaa':'он жигирма отыз қырық елиў алпыс жетпис сексен тоқсан'.split(),
}
def _group(n,code):
    units=_UNITS[code];parts=[]
    hundreds,rest=divmod(n,100)
    if hundreds:
        if code=='gag':parts.append((''if hundreds==1 else units[hundreds-1])+'ӱз')
        else:parts.extend((units[hundreds-1],'жүз'))
    tens,ones=divmod(rest,10)
    if code=='gag' and tens==1 and ones:parts.append('он'+units[ones-1])
    else:
        if tens:parts.append(_TENS[code][tens-1])
        if ones:parts.append(units[ones-1])
    return ' '.join(parts)
def cardinal(n,code):
    if not isinstance(n,int) or isinstance(n,bool) or code not in _UNITS or not 1<=n<1000000:
        raise ValueError('Outside primary Gagauz/Karakalpak positive cardinal scope')
    thousands,rest=divmod(n,1000);parts=[]
    if thousands:
        if code=='kaa' or thousands!=1:parts.append(_group(thousands,code))
        parts.append('бин'if code=='gag'else'мың')
    if rest:parts.append(_group(rest,code))
    return ' '.join(parts)
