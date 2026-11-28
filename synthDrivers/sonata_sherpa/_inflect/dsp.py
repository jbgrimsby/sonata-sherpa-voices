"""Inflect Micro/Mini waveform equations; see credits and third-party notices."""
import numpy as np
from .atom import rfft, irfft
from .control import checkpoint


def stft(signal,nfft,hop,mode='reflect'):
    signal = np.asarray(signal,dtype=np.float32)
    window = (.5-.5*np.cos(2*np.pi*np.arange(nfft)/nfft)).astype(np.float32)
    frames = np.lib.stride_tricks.sliding_window_view(np.pad(signal,(nfft//2,nfft//2),mode=mode),nfft)[::hop]
    return rfft(frames*window,axis=-1).T


def istft(spectrum,nfft,hop,length=None):
    spectrum = np.asarray(spectrum,dtype=np.complex64)
    if length is None:
        length = (spectrum.shape[-1]-1)*hop
    window = (.5-.5*np.cos(2*np.pi*np.arange(nfft)/nfft)).astype(np.float32)
    frames = irfft(spectrum.T,n=nfft,axis=-1)*window
    padded_length = (len(frames)-1)*hop+nfft
    out = np.zeros(padded_length,dtype=np.float32)
    norm = np.zeros_like(out)
    for i,frame in enumerate(frames):
        if i % 32 == 0: checkpoint()
        out[i*hop:i*hop+nfft] += frame
        norm[i*hop:i*hop+nfft] += window*window
    out,norm = out[nfft//2:nfft//2+length],norm[nfft//2:nfft//2+length]
    if len(out)!=length or np.min(norm)<=1e-10:
        raise ValueError('Invalid centered overlap-add extent')
    return out/norm


def sine_bank(f0):
    f0 = np.asarray(f0,dtype=np.float32).reshape(-1)
    cycles_per_frame = f0.astype(np.float64)*300/24000
    cumulative = np.remainder(np.cumsum(cycles_per_frame),1).astype(np.float32)
    advance = np.pad(cycles_per_frame[1:],(0,1)).astype(np.float32)
    position = (np.arange(len(f0)*300,dtype=np.float32)+np.float32(.5))/np.float32(300)-np.float32(.5)
    left = np.clip(np.floor(position).astype(np.int64),0,len(f0)-1)
    fraction = np.clip(position-left.astype(np.float32),0,1)
    phase = cumulative[left]+fraction*advance[left]
    repeated = np.repeat(f0,300)
    sine = np.zeros_like(repeated)
    orders = np.arange(1,65,dtype=np.float32)
    for start in range(0,len(sine),4096):
        checkpoint()
        end = min(start+4096,len(sine))
        amplitude = (repeated[start:end,None]*orders<11000)&(repeated[start:end,None]>10)
        sine[start:end] = np.sum(np.sin(np.float32(2*np.pi)*orders*phase[start:end,None])*amplitude,axis=1)*np.float32(.1)
    return sine,phase,(repeated>10).astype(np.float32)


def mini_source(f0,noise,weight,bias,coordinate_dtype=np.float32):
    f0=np.asarray(f0,dtype=np.float32).reshape(-1)
    noise=np.asarray(noise,dtype=np.float32).reshape(-1,9)
    orders=np.arange(1,10,dtype=np.float32)
    # The original downsample observes the middle of each300-sample nearest-
    # expanded F0 frame. Its first-sample random phase is therefore not sampled.
    down=np.remainder(f0[:,None]*orders/np.float32(24000),np.float32(1))
    phase=np.cumsum(down,dtype=np.float64,axis=0).astype(np.float32)*np.float32(2)*np.float32(np.pi)
    phase*=np.float32(300)
    position=np.asarray(1/300,dtype=coordinate_dtype)*(np.arange(len(f0)*300,dtype=coordinate_dtype)+coordinate_dtype(.5))-coordinate_dtype(.5)
    position=np.maximum(position,0)
    left=np.minimum(np.floor(position).astype(np.int64),len(f0)-1);right=np.minimum(left+1,len(f0)-1)
    fraction=np.clip(position-left,0,1).astype(np.float32)
    checkpoint()
    interpolated=phase[left]*(1-fraction[:,None])+phase[right]*fraction[:,None]
    uv=(np.repeat(f0,300)>10).astype(np.float32)[:,None]
    amplitudes=uv*np.float32(.003)+(1-uv)*np.float32(.1)/np.float32(3)
    waves=np.sin(interpolated)*np.float32(.1)*uv+amplitudes*noise
    return np.tanh(waves@weight.reshape(9)+bias.reshape(-1)[0]).astype(np.float32)


def micro_waveform(g,shift,burst_gain,f0,noise):
    g,shift,burst_gain = g[0],shift[0],burst_gain[0]
    sine,cycles,uv = sine_bank(f0)
    noise = np.asarray(noise,dtype=np.float32).reshape(-1)
    if noise.shape!=sine.shape:
        raise ValueError('Explicit noise must match source length')
    harmonic = stft(sine,600,150)
    nz = stft(noise,600,150)
    for m in (1,2):
        for index,fn in enumerate((np.cos,np.sin)):
            modulated = noise*uv*fn(np.float32(2*np.pi)*np.float32(m)*cycles)
            nz += g[4+(m-1)*2+index]*stft(modulated,600,150)
    gh,gn = np.exp(np.minimum(g[0],6)),np.exp(np.minimum(g[3],6))
    u = (g[1]+np.complex64(1j)*g[2]).astype(np.complex64)
    u /= np.maximum(np.abs(u),np.float32(1e-4))
    f0fft = np.concatenate((np.repeat(np.asarray(f0).reshape(-1),2),np.asarray(f0).reshape(-1)[-1:]))
    ratio = np.linspace(0,12000,301,dtype=np.float32)[:,None]/np.maximum(f0fft,60)
    phase = np.float32(2*np.pi)*ratio*shift
    hh = gh*u*(np.cos(phase)+np.complex64(1j)*np.sin(phase))
    output = istft(harmonic*hh+nz*gn,600,150,len(noise))
    output += istft(stft(noise[::-1],150,75)*burst_gain,150,75,len(noise))
    return output
