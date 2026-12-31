"""Kale KG2P v1 arithmetic, using the publisher's unchanged half weights.

Only the dense arithmetic moves out of interpreted JS. Lexicon, normalization,
British conversion, morphology and the bounded learned cache remain upstream.
Ordered sums preserve the reference's bias-first accumulation (no BLAS/FMA).
Adapted from KaleComputer/kale-tts-1-nano, python/kale_frontend.js,
revision 5421c973389b50a0100f91070157a3879e7a3889 (Apache-2.0).
Upstream licence and notices: FRONTEND-LICENSE.txt / FRONTEND-NOTICES.md.
"""
import struct
import time
import numpy as np


class FrontendCancelled(Exception):
    pass


def check(deadline, cancelled):
    if cancelled():raise FrontendCancelled()
    if time.monotonic() >= deadline:raise TimeoutError('Kale frontend execution budget exceeded')


def mv(matrix, vector, bias=None):
    rows=matrix.shape[0]
    products=np.empty((rows,len(vector)+1),np.float64)
    products[:,0]=0 if bias is None else bias
    np.multiply(matrix,vector,out=products[:,1:])
    np.cumsum(products,axis=1,out=products)
    return products[:,-1].copy()


def gru(weights, x, previous):
    wi,wh,bi,bh=weights
    a=mv(wi,x,bi).reshape(3,-1);b=mv(wh,previous,bh).reshape(3,-1)
    r=1/(1+np.exp(-(a[0]+b[0])))
    z=1/(1+np.exp(-(a[1]+b[1])))
    candidate=np.tanh(a[2]+r*b[2])
    return (1-z)*candidate+z*previous


class Model:
    def __init__(self, data):
        if len(data)<32:raise ValueError('Truncated Kale G2P')
        magic,version,e,h,d,ni,no,limit=struct.unpack_from('<4s7i',data)
        if (magic,version,e,h,d,ni,limit)!=(b'KG2P',1,64,128,256,28,40) or no not in (45,48):
            raise ValueError('Unsupported Kale G2P contract')
        if len(data)<32+4*(ni+no):raise ValueError('Truncated Kale G2P alphabet')
        offset=32
        inputs=struct.unpack_from('<'+str(ni)+'i',data,offset);offset+=4*ni
        self.outputs=struct.unpack_from('<'+str(no)+'i',data,offset);offset+=4*no
        if any(not 0<=x<=0x10ffff or 0xd800<=x<=0xdfff for x in (*inputs,*self.outputs)):
            raise ValueError('Invalid Kale G2P alphabet')
        self.index={chr(x):i for i,x in enumerate(inputs) if i}
        def take(rows,cols=None):
            nonlocal offset
            n=rows if cols is None else rows*cols
            if offset+2*n>len(data):raise ValueError('Truncated Kale G2P weights')
            a=np.frombuffer(data,dtype='<f2',count=n,offset=offset).astype(np.float64);offset+=2*n
            if not np.isfinite(a).all():raise ValueError('Nonfinite Kale G2P weights')
            return a if cols is None else a.reshape(rows,cols)
        def weights(cols,size):return take(3*size,cols),take(3*size,size),take(3*size),take(3*size)
        self.emb=take(ni,e);self.forward=weights(e,h);self.backward=weights(e,h)
        self.init=take(d,2*h);self.init_bias=take(d);self.out_emb=take(no,e)
        self.decoder=weights(e+2*h,d);self.att=take(2*h,d)
        self.combine=take(d,d+2*h);self.combine_bias=take(d)
        self.out=take(no,d);self.out_bias=take(no)
        if offset!=len(data):raise ValueError('Kale G2P model size mismatch')
        self.limit=limit

    def phonemes(self,word,deadline,cancelled):
        check(deadline,cancelled)
        if not word or len(word.encode('utf-16-le'))//2>24:return None
        if any(c not in self.index for c in word):return None
        ids=[self.index[c] for c in word];n=len(ids)
        forward=[];backward=[None]*n;hf=np.zeros(128);hb=np.zeros(128)
        for i in ids:
            check(deadline,cancelled);hf=gru(self.forward,self.emb[i],hf);forward.append(hf)
        for t in range(n-1,-1,-1):
            check(deadline,cancelled);hb=gru(self.backward,self.emb[ids[t]],hb);backward[t]=hb
        enc=np.stack([np.concatenate((f,b)) for f,b in zip(forward,backward)])
        state=np.tanh(mv(self.init,np.concatenate((hf,hb)),self.init_bias))
        context=np.zeros(256);previous=1;out=''
        for _ in range(min(self.limit,3*n+6)):
            check(deadline,cancelled)
            state=gru(self.decoder,np.concatenate((self.out_emb[previous],context)),state)
            q=mv(self.att,state);scores=mv(enc,q)
            scores=np.exp(scores-np.max(scores));total=np.cumsum(scores)[-1]
            context=np.cumsum(scores[:,None]*enc,axis=0)[-1]/total
            hidden=np.tanh(mv(self.combine,np.concatenate((state,context)),self.combine_bias))
            best=int(np.argmax(mv(self.out,hidden,self.out_bias)))
            if best==2:
                return out if any(c in 'aeiouɑɐɒæɔəɘɚɛɜɝɞɨɪʊʌɤøœɶɯɵʉʏᵻ' for c in out) else None
            if best<3:return None
            out+=chr(self.outputs[best]);previous=best
        return None
