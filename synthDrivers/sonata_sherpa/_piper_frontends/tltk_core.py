"""TLTK 1.10 th2ipa dependency closure (25 original functions).
BSD-3-Clause, Wirote Aroonmanakun / Chulalongkorn University.
Extracted from the pinned wheel's tltk/nlp.py. No ML/statistical tagger paths.
Only adaptations: explicit data directory and UTF-8 text data on Windows.
See NOTICE.txt for provenance and license. No automatic model downloads.
"""
import re, math, os, bz2, pickle
from copy import deepcopy
from collections import defaultdict

def read_thdict(Filename):
    global TDICT
    fileObject = open(Filename, 'rb')
    TDICT = pickle.load(fileObject)

def g2p(Input):
    global SegSep
    global SSegSep
    output = ''
    out = ''
    Input = preprocess(Input)
    sentLst = Input.split(SegSep)
    for s in sentLst:
        inLst = s.split(SSegSep)
        for inp in inLst:
            if inp == '':
                continue
            objMatch = re.match('[^ก-์]+', inp)
            if objMatch:
                out = inp + '<tr/>' + inp
            else:
                y = sylparse(inp)
                out = wordparse(y)
            output = output + out + WordSep
        output = output + '<s/>'
    return output

def sylparse(Input):
    global SylSep
    global PRON
    global PRONUN
    PRONUN = defaultdict(list)
    schart = defaultdict(dict)
    probEnd = defaultdict(float)
    schartx = {}
    schart.clear()
    probEnd.clear()
    tmp = []
    EndOfInput = len(Input)
    for f in PRON:
        for i in range(EndOfInput):
            Inx = Input[i:]
            matchObj = re.match(f, Inx)
            if matchObj:
                keymatch = matchObj.group()
                try:
                    matchObj.group(3)
                    charmatch = matchObj.group(1) + ' ' + matchObj.group(2) + ' ' + matchObj.group(3)
                except IndexError:
                    try:
                        matchObj.group(2)
                        charmatch = matchObj.group(1) + ' ' + matchObj.group(2)
                    except IndexError:
                        try:
                            matchObj.group(1)
                            charmatch = matchObj.group(1)
                        except IndexError:
                            PRONUN[matchObj.group()].extend(PRON[f])
                k = i + len(matchObj.group())
                schart[i][k] = [matchObj.group()]
                for PronF in PRON[f]:
                    codematch = re.sub('[^AKYDZCRX]', '', PronF)
                    if codematch:
                        phone = ReplaceSnd(PronF, codematch, charmatch)
                        if NotExceptionSyl(codematch, charmatch, keymatch, phone):
                            phone, tone = ToneAssign(keymatch, phone, codematch, charmatch)
                            keymatch, phone = TransformSyl(keymatch, phone)
                            if tone < '5':
                                phone = re.sub('8', tone, phone)
                                PRONUN[''.join(schart[i][k])].append(phone)
                        if re.match('ทร', keymatch) and re.match('thr', phone):
                            phone = re.sub('thr', 's', phone)
                            PRONUN[''.join(schart[i][k])].append(phone)
                    else:
                        PRONUN[''.join(schart[i][k])].append(PronF)
                    probEnd[i, k] = prob_trisyl(schart[i][k])
    for j in range(EndOfInput):
        schartx = deepcopy(schart)
        if j in schart[0]:
            s1 = schart[0][j]
            for k in schart[j]:
                s2 = schart[j][k]
                tmp = mergekaran1(s1 + s2)
                if k not in schart[0]:
                    schartx[0][k] = tmp
                    probEnd[0, k] = prob_trisyl(tmp)
                else:
                    p = prob_trisyl(tmp)
                    if p > probEnd[0, k]:
                        schartx[0][k] = tmp
                        probEnd[0, k] = p
        schart = deepcopy(schartx)
    if EndOfInput in schart[0]:
        return SylSep.join(schart[0][EndOfInput])
    else:
        return '<Fail>' + Input + '</Fail>'

def ReplaceSnd(phone, codematch, charmatch):
    global stable
    snd = phone
    tmp1Lst = charmatch.split(' ')
    i = 0
    for x in list(codematch):
        s = stable[x][tmp1Lst[i]]
        snd = re.sub(x, s, snd)
        i += 1
    snd += '8'
    return snd

def NotExceptionSyl(codematch, charmatch, form, phone):
    if re.search('\\.', form):
        return True
    if 'CR' in codematch:
        if re.match('ผ ร|ด ล|ต ล|ท ล|ด ว|ต ว|ท ว|บ ว|ป ว|พ ว|ฟ ว|ผ ว|ส ล|ส ว|ร ร|ศ ล|ศ ว', charmatch):
            return False
    if 'AK' in codematch:
        clst = charmatch.split(' ')
        if clst[1] not in AK[clst[0]]:
            return False
    if re.search('\\u0E31[\\0E48-\\u0E4B]?ว]', form) and 'aw' in phone:
        return False
    if re.search('[ก-ฮ] ข', charmatch) and (not re.search('[\\u0E38\\u0E31\\u0E40]', form)):
        return False
    return True

def ToneAssign(keymatch, phone, codematch, charmatch):
    if phone == '':
        return ('', '9')
    lead = ''
    init = ''
    final = ''
    if re.search('[0-4]8', phone):
        phone = re.sub('([0-4])8', '\\1', phone)
        return (phone, '')
    if 'X' in codematch or codematch == 'GH' or codematch == 'EF':
        lx = charmatch.split(' ')
        lead = ''
        init = lx[0]
        if len(lx) > 1:
            final = lx[1]
        else:
            final = ''
    elif re.search('AK', codematch) or re.search('CR', codematch):
        lx = charmatch.split(' ')
        lead = lx[0]
        if len(lx) > 2:
            final = lx[2]
            init = lx[1]
        elif len(lx) > 1:
            init = lx[1]
            final = ''
    deadsyll = DeadSyl(phone)
    if "+'" in phone:
        if lead in 'ผฝถขสหฉศษ':
            phone = re.sub('\\+', '1', phone)
        elif lead in 'กจดตบปอ':
            phone = re.sub('\\+', '1', phone)
        else:
            phone = re.sub('\\+', '3', phone)
    if init in 'กจดตฎฏบปอ':
        if deadsyll == 'L':
            if re.search('\\u0E48', keymatch):
                return (phone, '1')
            elif re.search('\\u0E49', keymatch):
                return (phone, '2')
            elif re.search('\\u0E4A', keymatch):
                return (phone, '3')
            elif re.search('\\u0E4B', keymatch):
                return (phone, '4')
            else:
                return (phone, '0')
        elif re.search('\\u0E48', keymatch):
            return (phone, '9')
        elif re.search('\\u0E49', keymatch):
            return (phone, '2')
        elif re.search('\\u0E4A', keymatch):
            return (phone, '3')
        elif re.search('\\u0E4B', keymatch):
            return (phone, '4')
        else:
            return (phone, '1')
    elif init in 'ขฃฉฐถผฝสศษห':
        if deadsyll == 'L':
            if re.search('\\u0E48', keymatch):
                return (phone, '1')
            elif re.search('\\u0E49', keymatch):
                return (phone, '2')
            elif re.search('\\u0E4A', keymatch):
                return (phone, '9')
            elif re.search('\\u0E4B', keymatch):
                return (phone, '9')
            else:
                return (phone, '4')
        elif re.search('\\u0E48', keymatch):
            return (phone, '9')
        elif re.search('\\u0E49', keymatch):
            return (phone, '2')
        elif re.search('\\u0E4A', keymatch):
            return (phone, '9')
        elif re.search('\\u0E4B', keymatch):
            return (phone, '9')
        else:
            return (phone, '1')
    elif init in 'งญณนมยรลวฬ' and lead != '' and (lead in 'ขฃฉฐถผฝสศษห'):
        if deadsyll == 'L':
            if re.search('\\u0E48', keymatch):
                return (phone, '1')
            elif re.search('\\u0E49', keymatch):
                return (phone, '2')
            elif re.search('\\u0E4A', keymatch):
                return (phone, '9')
            elif re.search('\\u0E4B', keymatch):
                return (phone, '9')
            else:
                return (phone, '4')
        elif re.search('\\u0E48', keymatch):
            return (phone, '9')
        elif re.search('\\u0E49', keymatch):
            return (phone, '2')
        elif re.search('\\u0E4A', keymatch):
            return (phone, '9')
        elif re.search('\\u0E4B', keymatch):
            return (phone, '9')
        else:
            return (phone, '1')
    elif init in 'งญณนมยรลวฬ' and lead != '' and (lead in 'กจดตฎฏบปอ'):
        if deadsyll == 'L':
            if re.search('\\u0E48', keymatch):
                return (phone, '1')
            elif re.search('\\u0E49', keymatch):
                return (phone, '2')
            elif re.search('\\u0E4A', keymatch):
                return (phone, '3')
            elif re.search('\\u0E4B', keymatch):
                return (phone, '4')
            else:
                return (phone, '0')
        elif re.search('\\u0E48', keymatch):
            return (phone, '9')
        elif re.search('\\u0E49', keymatch):
            return (phone, '2')
        elif re.search('\\u0E4A', keymatch):
            return (phone, '3')
        elif re.search('\\u0E4B', keymatch):
            return (phone, '4')
        else:
            return (phone, '1')
    elif init in 'คฅฆชฌซฑฒทธพภฟฮงญณนมยรลวฬฤฦ':
        if deadsyll == 'L':
            if re.search('\\u0E48', keymatch):
                return (phone, '2')
            elif re.search('\\u0E49', keymatch):
                return (phone, '3')
            elif re.search('\\u0E4A', keymatch):
                return (phone, '9')
            elif re.search('\\u0E4B', keymatch):
                return (phone, '9')
            else:
                return (phone, '0')
        elif re.search('[aeiouxOU\\@][aeiouxOU\\@]+', phone):
            if re.search('\\u0E48', keymatch):
                return (phone, '9')
            elif re.search('\\u0E49', keymatch):
                return (phone, '3')
            elif re.search('\\u0E4A', keymatch):
                return (phone, '9')
            elif re.search('\\u0E4B', keymatch):
                return (phone, '4')
            else:
                return (phone, '2')
        elif re.search('\\u0E48', keymatch):
            return (phone, '2')
        elif re.search('\\u0E49', keymatch):
            return (phone, '9')
        elif re.search('\\u0E4A', keymatch):
            return (phone, '9')
        elif re.search('\\u0E4B', keymatch):
            return (phone, '4')
        else:
            return (phone, '3')

def DeadSyl(phone):
    inx = phone
    inx = re.sub('ch', 'C', inx)
    inx = re.sub('[0-4]', '', inx)
    if re.search('[mnwjlN]8?$', inx):
        return 'L'
    elif re.search('[pktfscC]8?$', inx):
        return 'D'
    elif re.search('([aeiouxOU\\@])\\1', inx):
        return 'L'
    else:
        return 'D'

def TransformSyl(form, phone):
    if re.search('xx[nmN][12]', phone):
        phone = re.sub('xx', 'x', phone)
    elif re.search('ee[nmN][12]', phone):
        phone = re.sub('ee', 'e', phone)
    elif re.search('\\@\\@[nmN][12]', phone):
        phone = re.sub('\\@\\@', '\\@', phone)
    if re.search('^อย่า$|^อยู่$|^อย่าง$|^อยาก$', form) and "'" in phone:
        x = phone.split("'")
        phone = x[-1]
    elif 'ห' in form and 'ha1' in phone and (not re.search('หนุ$|หก|หท|หพ|หฤ|หโ', form)):
        x = phone.split("'")
        phone = x[-1]
    elif re.search('[จซศส]ร', form) and re.search('[cs]r', phone) and re.search("[^']", phone):
        phone = re.sub('r', '', phone)
    return (form, phone)

def wordparse(Input):
    global TDICT
    global EndOfSent
    global chart
    global SegSep
    global WordSep
    global CollocSt
    maiyamok_find = '(<tr/>|\\|)' + "([?a-zENOU0-9~'@^]+?)" + '[|~]ๆ'
    maiyamok_rep = '\\1\\2' + WordSep + '\\2'
    part = []
    chart = defaultdict(dict)
    SylSep = '~'
    outx = ''
    chart.clear()
    CollocSt = defaultdict(float)
    part = Input.split(SegSep)
    for inx in part:
        SylLst = inx.split(SylSep)
        EndOfSent = len(SylLst)
        for i in range(EndOfSent):
            chart[i][i + 1] = [SylLst[i]]
        for i in range(EndOfSent):
            for j in range(i, EndOfSent + 1):
                wrd = ''.join(SylLst[i:j])
                chart[i][j] = ['~'.join(SylLst[i:j])]
                if j > i + 1:
                    St = 0.0
                    NoOfSyl = len(SylLst[i:j])
                    for ii in range(i, j - 1):
                        St += compute_colloc('mi', SylLst[ii], SylLst[ii + 1])
                    CollocSt[i, j] = St
                else:
                    CollocSt[i, j] = 0.0
        if chart_parse():
            outx += WordSep.join(chart[0][EndOfSent])
            outx = outx.replace('~ๆ', '|ๆ')
            outx += '<tr/>'
            outp = []
            for wx in chart[0][EndOfSent]:
                tmp = wx.split(SylSep)
                op = SelectPhones(tmp)
                outp.append(op)
            outx += WordSep.join(outp)
            outx = re.sub(maiyamok_find, maiyamok_rep, outx)
            return outx
        else:
            return '<Fail>' + Input + '</Fail>'

def SelectPhones(slst):
    global PRONUN
    p = ''
    out = []
    prmax = 0.0
    slst = ['|'] + slst + ['|']
    i = 1
    for i in range(1, len(slst) - 1):
        outp = ''
        prmax = 0.0
        if len(PRONUN[slst[i]]) == 1:
            out.append(PRONUN[slst[i]][0])
            continue
        else:
            for p in PRONUN[slst[i]]:
                pr = ProbPhone(p, slst[i - 1], slst[i], slst[i + 1])
                if pr > prmax:
                    prmax = pr
                    outp = p
                elif pr == prmax:
                    if re.search("'", p) and len(p) > len(outp):
                        prmax = pr
                        outp = p
        out.append(outp)
        i += 1
    return '~'.join(out)

def ProbPhone(p, pw, w, nw):
    global PhSTrigram
    global FrmSTrigram
    global PhSBigram
    global FrmSBigram
    global PhSUnigram
    global FrmSUnigram
    global AbsUnigram
    global AbsFrmSUnigram
    p3 = 0.0
    p2 = 0.0
    p1 = 0.0
    p0 = 0.0
    if PhSTrigram[pw, w, nw, p] > 0.0:
        p3 = (1.0 + math.log(PhSTrigram[pw, w, nw, p])) / (1.0 + math.log(FrmSTrigram[pw, w, nw]))
    if PhSBigram[pw, w, p] > 0.0:
        p2 = (1.0 + math.log(PhSBigram[pw, w, p])) / (1.0 + math.log(FrmSBigram[pw, w])) * 0.25
    if PhSBigram[w, nw, p] > 0.0:
        p2 = p2 + (1.0 + math.log(PhSBigram[w, nw, p])) / (1.0 + math.log(FrmSBigram[w, nw])) * 0.75
    if PhSUnigram[w, p] > 0.0:
        p1 = (1 + math.log(PhSUnigram[w, p])) / (1.0 + math.log(FrmSUnigram[w]))
    abs_w = re.sub('[่้๊๋]', '', w)
    abs_w = re.sub('[ก-ฮ]', 'C', abs_w)
    abs_p = re.sub('[0-9]', '', p)
    abs_p = re.sub('[^aeio@OuxU]', 'C', abs_p)
    if AbsUnigram[abs_w, abs_p] > 0.0:
        p0 = (1 + math.log(AbsUnigram[abs_w, abs_p])) / (1.0 + math.log(AbsFrmSUnigram[abs_w]))
    prob = 0.8 * p3 + 0.16 * p2 + 0.03 * p1 + 1e-05 * p0 + 1e-11
    return prob

def th2ipa(txt):
    out = ''
    NORMALIZE_IPA = [('O', 'ᴐ'), ('x', 'ɛ'), ('@', 'ɤ'), ('N', 'ŋ'), ('?', 'ʔ'), ('U', 'ɯ'), ('|', ' '), ('~', '.'), ('^', '.'), ("'", '.'), ('4', '5'), ('3', '4'), ('2', '3'), ('1', '2'), ('0', '1')]
    inx = g2p(txt)
    for seg in inx.split('<s/>'):
        if seg == '':
            continue
        th, tran = seg.split('<tr/>')
        tran = re.sub('([aeiouUxO@])\\1', '\\1ː', tran)
        tran = re.sub('([ptkc])h', '\\1ʰ', tran)
        for k, v in NORMALIZE_IPA:
            tran = tran.replace(k, v)
        out += tran + '<s/>'
    return out

def compute_colloc(stat, w1, w2):
    global TriCount
    global BiCount
    global Count
    global BiType
    global Type
    global TotalWord
    global TotalLex
    if BiCount[w1, w2] < 1 or Count[w1] < 1 or Count[w2] < 1:
        BiCount[w1, w2] += 1
        Count[w1] += 1
        Count[w2] += 1
        TotalWord += 2
    if stat == 'mi':
        mi = float(BiCount[w1, w2] * TotalWord) / float(Count[w1] * Count[w2])
        value = abs(math.log(mi, 2))
    if stat == 'chi2':
        value = 0
        O11 = BiCount[w1, w2]
        O21 = Count[w2] - BiCount[w1, w2]
        O12 = Count[w1] - BiCount[w1, w2]
        O22 = TotalWord - Count[w1] - Count[w2] + BiCount[w1, w2]
        value = float(TotalWord * (O11 * O22 - O12 * O21) ** 2) / float((O11 + O12) * (O11 + O21) * (O12 + O22) * (O21 + O22))
    return value

def chart_parse():
    global chart
    global CollocSt
    for j in range(EndOfSent):
        chartx = deepcopy(chart)
        if j in chart[0]:
            s1 = chart[0][j]
            for k in chart[j]:
                s2 = chart[j][k]
                if k not in chart[0]:
                    chartx[0][k] = s1 + s2
                    CollocSt[0, k] = CollocSt[0, j] + CollocSt[j, k]
                elif CollocSt[0, j] + CollocSt[j, k] > CollocSt[0, k]:
                    CollocSt[0, k] = CollocSt[0, j] + CollocSt[j, k]
                    chartx[0][k] = s1 + s2
        chart = deepcopy(chartx)
    if EndOfSent in chart[0]:
        return 1
    else:
        return 0

def mergekaran1(Lst):
    rs = []
    global MKaran
    MKaran.clear()
    Found = 'n'
    Lst.reverse()
    for s in Lst:
        if re.search('(.+)[ิุ]์', s):
            if len(s) < 4:
                Found = 'y'
                x = s
                continue
        elif re.search('(.+)์', s):
            if len(s) < 4:
                Found = 'y'
                x = s
                continue
        if Found == 'y':
            for ph in PRONUN[s]:
                if (s + x, ph) not in MKaran:
                    PRONUN[s + x].append(ph)
                    MKaran[s + x, ph] = 1
            s += x
            rs.append(s)
            Found = 'n'
        else:
            rs.append(s)
    rs.reverse()
    return rs

def prob_trisyl(SylLst):
    global TriCount
    global BiCount
    global Count
    global BiType
    global Type
    global TotalWord
    global TotalLex
    global SegSep
    Prob = defaultdict(float)
    pw2 = SegSep
    pw1 = SegSep
    Probx = 1.0
    for w in SylLst:
        if (w, pw1, pw2) in Prob:
            Proba = Prob[w, pw1, pw2]
        else:
            Prob[w, pw1, pw2] = prob_wb(w, pw1, pw2)
            Proba = Prob[w, pw1, pw2]
        Probx += Proba
        pw2 = pw1
        pw1 = w
    return Probx

def prob_wb(w, pw1, pw2):
    global TriCount
    global BiCount
    global Count
    global BiType
    global Type
    global TotalWord
    global TotalLex
    p3 = 0.0
    p2 = 0.0
    p1 = 0.0
    p = 0.0
    px1 = 0.0
    if TriCount[pw2, pw1, w] > 0:
        p3 = float(TriCount[pw2, pw1, w]) / float(BiCount[pw2, pw1] + BiType[pw2, pw1])
    if BiCount[pw1, w] > 0:
        p2 = float(BiCount[pw1, w]) / float(Count[pw1] + Type[pw1])
    if Count[w] > 0:
        p1 = float(Count[w]) / float(TotalWord + TotalLex)
    p = 0.8 * p3 + 0.15 * p2 + 0.1 * p1 + 1.0 / float(TotalWord + TotalLex)
    p = math.log(p)
    return p

def read_sylpattern(Filename):
    global PRON
    global stable
    global AK
    global MKaran
    global EngAbbr
    stable = defaultdict(defaultdict)
    AK = defaultdict(str)
    MKaran = defaultdict(int)
    tmp = []
    file1 = open(Filename, 'r', encoding='cp874')
    for line in file1:
        if re.match('#', line):
            continue
        line = line.rstrip()
        tmp = line.split(',')
        tmp[0] = re.sub('X', u'([ก-ฮ])', tmp[0])
        tmp[0] = re.sub('C', u'([กขคจดตทบปผพฟสศซ])', tmp[0])
        tmp[0] = re.sub('Y', u'([ก-ฬฮ])', tmp[0])
        tmp[0] = re.sub('R', u'([รลว])', tmp[0])
        tmp[0] = re.sub('K', u'([ก-ฮ])', tmp[0])
        tmp[0] = re.sub('A', u'([กจฆดตบปอขฉฐถผฝศษสหคชพภทธมยรลวนณซญฑฏฌ])', tmp[0])
        tmp[0] = re.sub('Z', u'([กงดนมบรลฎฏจตณถพศทสชคภปญ])', tmp[0])
        tmp[0] = re.sub('D', u'([กงดนมบวยต])', tmp[0])
        tmp[0] = re.sub('W', u'[ก-ฮ]', tmp[0])
        tmp[0] = re.sub('\\.', u'[\\.]', tmp[0])
        if tmp[2] == 'T':
            tmp[0] = re.sub('T', u'[่้๊๋]', tmp[0])
        else:
            tmp[0] = re.sub('T', u'[่้๊๋]*', tmp[0])
        PRON[tmp[0]].append(tmp[1])
    stable['X'] = {'ก': 'k', 'ข': 'kh', 'ฃ': 'kh', 'ค': 'kh', 'ฅ': 'kh', 'ฆ': 'kh', 'ง': 'N', 'จ': 'c', 'ฉ': 'ch', 'ช': 'ch', 'ซ': 's', 'ฌ': 'ch', 'ญ': 'j', 'ฎ': 'd', 'ฏ': 't', 'ฐ': 'th', 'ฑ': 'th', 'ฒ': 'th', 'ณ': 'n', 'ด': 'd', 'ต': 't', 'ถ': 'th', 'ท': 'th', 'ธ': 'th', 'น': 'n', 'บ': 'b', 'ป': 'p', 'ผ': 'ph', 'ฝ': 'f', 'พ': 'ph', 'ฟ': 'f', 'ภ': 'ph', 'ม': 'm', 'ย': 'j', 'ร': 'r', 'ฤ': 'r', 'ล': 'l', 'ฦ': 'l', 'ว': 'w', 'ศ': 's', 'ษ': 's', 'ส': 's', 'ห': 'h', 'ฬ': 'l', 'อ': '?', 'ฮ': 'h'}
    stable['Y'] = {'ก': 'k', 'ข': 'k', 'ค': 'k', 'ฆ': 'k', 'ง': 'N', 'จ': 't', 'ฉ': '-', 'ช': 't', 'ซ': 't', 'ฌ': '-', 'ญ': 'n', 'ฎ': 't', 'ฏ': 't', 'ฐ': 't', 'ฑ': 't', 'ฒ': 't', 'ณ': 'n', 'ด': 't', 'ต': 't', 'ถ': 't', 'ท': 't', 'ธ': 't', 'น': 'n', 'บ': 'p', 'ป': 'p', 'ผ': '-', 'ฝ': '-', 'พ': 'p', 'ฟ': 'p', 'ภ': 'p', 'ม': 'm', 'ย': 'j', 'ร': 'n', 'ฤ': '-', 'ล': 'n', 'ฦ': '-', 'ว': 'w', 'ศ': 't', 'ษ': 't', 'ส': 't', 'ห': '-', 'ฬ': 'n', 'อ': '-', 'ฮ': '-'}
    stable['A'] = stable['X']
    stable['K'] = stable['X']
    stable['C'] = stable['X']
    stable['R'] = stable['X']
    stable['G'] = stable['X']
    stable['E'] = stable['X']
    stable['D'] = stable['Y']
    stable['Z'] = stable['Y']
    stable['H'] = stable['Y']
    stable['F'] = stable['Y']
    AK['ก'] = 'นฎฐณตถบปมรลวษสพหฬ'
    AK['ข'] = 'จนณบมยรลฬดตทษภส'
    AK['ค'] = 'กชดตนณปมทฑหบ'
    AK['ฆ'] = 'กบรสช'
    AK['จ'] = 'ณตนมรลทยกด'
    AK['ฉ'] = 'กงนบพรลวทม'
    AK['ช'] = 'กญนยรลวฎคทบมอ'
    AK['ซ'] = 'ล'
    AK['ญ'] = 'กภลญ'
    AK['ณ'] = 'กร'
    AK['ด'] = 'นรมวบ'
    AK['ต'] = 'กตนภยรลฆงถบมวฤท'
    AK['ถ'] = 'กนลวศพงมร'
    AK['ท'] = 'กชนบมยรลวสหงศ'
    AK['ธ'] = 'นภมยรวกพช'
    AK['น'] = 'กทธฎภมยรวคขปลวห'
    AK['บ'] = 'ดรทพม'
    AK['ป'] = 'กฐฏณทนภรวศถฎตปยสหด'
    AK['ผ'] = 'งจชดนลสวกคณทยรอ'
    AK['ฝ'] = 'ร'
    AK['พ'] = 'กญนมยลวสหณจธ'
    AK['ภ'] = 'ยรคณมฤวน'
    AK['ม'] = 'กณตนยรลหศดธมสฆว'
    AK['ย'] = 'กดธภวสบศตมนถช'
    AK['ร'] = 'กจณดพภมยวสหชตถนบ'
    AK['ล'] = 'กคฆดตอบปพมลวห'
    AK['ว'] = 'ชณดนพภรลสมยกจฏตทธปฤศหคธ'
    AK['ศ'] = 'จณนบรลวศพดธกตมยส'
    AK['ษ'] = 'ณฎบภรนคธม'
    AK['ส'] = 'กคงดตถนบปพภมยรลวหอจฟสขทธฤ'
    AK['ห'] = 'กงพทนรภญนมยรลวบต'
    AK['อ'] = 'กงชณดตธนพภมยรลวสศคบฆจทปห'
    AK['ฑ'] = 'มสรนค'
    AK['ฐ'] = 'กจ'
    AK['ฏ'] = 'ก'
    AK['ฌ'] = 'ก'
    EngAbbr = ['เอ', 'บี', 'ซี', 'ดี', 'อี', 'เอฟ', 'จี', 'เจ', 'เอช', 'ไอ', 'เค', 'แอล', 'เอ็ม', 'เอ็น', 'โอ', 'พี', 'คิว', 'อาร์', 'เอส', 'ที', 'ยู', 'วี', 'เอ็กซ์', 'เอ็ก', 'วาย', 'แซด']
    return 1

def read_syldict(Filename):
    global PRON
    file1 = open(Filename, 'r', encoding='cp874')
    for line in file1:
        if re.match('#', line):
            continue
        line = line.rstrip()
        tmp = line.split('\t')
        PRON[tmp[0]].append(tmp[1])
    return 1

def read_PhSTrigram(File):
    global PhSTrigram
    global FrmSTrigram
    global PhSBigram
    global FrmSBigram
    global PhSUnigram
    global FrmSUnigram
    global AbsUnigram
    global AbsFrmSUnigram
    PhSTrigram = defaultdict(float)
    FrmSTrigram = defaultdict(float)
    PhSBigram = defaultdict(float)
    FrmSBigram = defaultdict(float)
    PhSUnigram = defaultdict(float)
    FrmSUnigram = defaultdict(float)
    AbsUnigram = defaultdict(float)
    AbsFrmSUnigram = defaultdict(float)
    IFile = open(File, 'r', encoding='cp874')
    for line in IFile.readlines():
        line = line.rstrip()
        line = re.sub('<w>', '|', line)
        x, ct = line.split('\t')
        fs, p = x.split('/')
        x1, x2, x3 = fs.split('-')
        PhSTrigram[x1, x2, x3, p] += float(ct)
        FrmSTrigram[x1, x2, x3] += float(ct)
        PhSBigram[x1, x2, p] += float(ct)
        FrmSBigram[x1, x2] += float(ct)
        PhSBigram[x2, x3, p] += float(ct)
        FrmSBigram[x2, x3] += float(ct)
        PhSUnigram[x2, p] += float(ct)
        FrmSUnigram[x2] += float(ct)
        abs_x2 = re.sub('[่้๊๋]', '', x2)
        abs_x2 = re.sub('[ก-ฮ]', 'C', abs_x2)
        abs_p = re.sub('[0-9]', '', p)
        abs_p = re.sub('[^aeio@OuxU]', 'C', abs_p)
        AbsUnigram[abs_x2, abs_p] += float(ct)
        AbsFrmSUnigram[abs_x2] += float(ct)
    IFile.close()

def read_sylvar(Filename):
    global SYLVAR
    f = bz2.BZ2File(Filename, 'rb')
    SYLVAR = pickle.load(f)
    f.close()
    return 1

def read_wordtier(File):
    global WRD
    WRD = defaultdict(dict)
    f = bz2.BZ2File(File, 'rb')
    WRD = pickle.load(f)
    f.close()
    return 1

def read_stat(Filename):
    global TriCount
    global BiCount
    global Count
    global BiType
    global Type
    global TotalWord
    global TotalLex
    global TotalWord
    global TotalLex
    TriCount = defaultdict(int)
    BiCount = defaultdict(int)
    BiType = defaultdict(int)
    Count = defaultdict(int)
    Type = defaultdict(int)
    TotalWord = 0
    TotalLex = 0
    TriCount.clear()
    BiCount.clear()
    Count.clear()
    BiType.clear()
    Type.clear()
    fileObject = open(Filename, 'rb')
    TriCount = pickle.load(fileObject)
    for X, Y, Z in TriCount:
        BiType[X, Y] += 1
        BiCount[X, Y] += TriCount[X, Y, Z]
        Count[Y] += TriCount[X, Y, Z]
    for X, Y in BiCount:
        Type[X] += 1
    for X in Count:
        TotalLex += 1
        TotalWord += Count[X]
    return 1

def preprocess(input):
    global SegSep
    global SSegSep
    input = re.sub(' +ๆ', 'ๆ', input)
    input = re.sub('ๆ([^ ])', 'ๆ' + SegSep + '\\1', input)
    NORMALIZE_DICT = [('เเ', 'แ'), ('ํา', 'ำ'), ('ฤา', 'ฤๅ'), ('ฦา', 'ฦๅ')]
    for k, v in NORMALIZE_DICT:
        input = input.replace(k, v)
    pattern = re.compile('([ก-ฮเแาำะไใโฯๆ][\\ุ\\ู\\ึ\\ั\\ี\\๊\\้\\็\\่\\๋\\ิ\\ื\\์]*) +([ก-ฮเแาำะไใโฯๆ][\\ุ\\ู\\ึ\\ั\\ี\\๊\\้\\็\\่\\๋\\ิ\\ื\\์]*) +|([ก-ฮเแาำะไใโฯๆ][\\ุ\\ู\\ึ\\ั\\ี\\๊\\้\\็\\่\\๋\\ิ\\ื\\์]*) +([ก-ฮเแาำะไใโฯๆ][\\ุ\\ู\\ึ\\ั\\ี\\๊\\้\\็\\่\\๋\\ิ\\ื\\์]*)$')
    input = re.sub(pattern, '\\1\\2', input)
    input = re.sub('([^\\s\\t\\u00A0]{3,})[\\s\\t\\u00A0]+([^\\s\\t\\u00A0]+?)', '\\1' + SegSep + '\\2', input)
    input = re.sub('([^\\s\\t\\u00A0]+)[\\s\\t\\u00A0]+([0-9]+)', '\\1' + SegSep + '\\2', input)
    input = re.sub('([^\\s\\t\\u00A0]+?)[\\s\\t\\u00A0]+([^\\s\\t\\u00A0]{3,})', '\\1' + SegSep + '\\2', input)
    input = re.sub('([ก-์][ฯๆ])', '\\1' + SSegSep, input)
    input = re.sub('([\\u0E01-\\u0E5B]+\\.?)([^\\.\\u0E01-\\u0E5B\\u001F]+)', '\\1' + SSegSep + '\\2', input)
    input = re.sub('([^\\.\\u0E01-\\u0E5B\\u001F]+)([\\u0E01-\\u0E5B]+)', '\\1' + SSegSep + '\\2', input)
    input = re.sub('(<.+?>)', SSegSep + '\\1', input)
    input = re.sub('([0-9a-zA-Z\\.\\-]{2,})([\\u0E01-\\u0E5B]+)', '\\1' + SSegSep + '\\2', input)
    input = re.sub('(\\.\\.\\.+)', '' + SSegSep + '\\1' + SSegSep, input)
    return input

def initial(data_dir):
    global SylSep
    global WordSep
    global SegSep
    global SSegSep
    global TDICT
    global PRON
    global CProb
    global SYLVAR
    PRON = defaultdict(list)
    SYLVAR = defaultdict(list)
    TDICT = {}
    CProb = defaultdict(float)
    SylSep = chr(126)
    WordSep = chr(124)
    SSegSep = chr(30)
    SegSep = chr(31)
    path = os.path.abspath(__file__)
    ATA_PATH = str(data_dir)
    read_sylpattern(ATA_PATH + '/sylrule.lts')
    read_syldict(ATA_PATH + '/thaisyl.dict')
    read_stat(ATA_PATH + '/sylseg.3g')
    read_thdict(ATA_PATH + '/thdict')
    read_sylvar(ATA_PATH + '/sylform_var.pklz')
    read_PhSTrigram(ATA_PATH + '/PhSTrigram.sts')
    read_wordtier(ATA_PATH + '/word.pklz')
    return 1
