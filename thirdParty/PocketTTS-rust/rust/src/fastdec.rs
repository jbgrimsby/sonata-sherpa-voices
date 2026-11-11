//! CPU port of fdemelo's MIT FastDec, pinned fbe07c04.
//! Uses the existing xn backend; streaming state belongs to one utterance.
//! Upstream notice is ../FASTDEC-LICENSE.txt. Model conditions accompany assets.
use anyhow::{Result, ensure};
use std::collections::HashMap;
use std::path::Path;
use xn::nn::{LayerNorm, Linear, Path as VarPath, VB};
use xn::{CpuDevice, Tensor};

type T = Tensor<f32, CpuDevice>;
pub type State = HashMap<String, T>;

struct Conv {
    weight: T,
    bias: T,
    pad: usize,
    groups: usize,
}
impl Conv {
    fn load(v: &VarPath<CpuDevice>, pad: usize, groups: usize) -> Result<Self> {
        let shape = v
            .shape("weight")
            .ok_or_else(|| anyhow::anyhow!("Missing conv weight"))?
            .clone();
        let weight = v.tensor("weight", shape)?;
        let bias = v.tensor("bias", (weight.dims()[0],))?;
        Ok(Self {
            weight,
            bias,
            pad,
            groups,
        })
    }
    fn run(&self, x: &T, s: &mut State, key: &str) -> Result<T> {
        let x = context(x, s, key, self.pad)?;
        Ok(x.conv1d(&self.weight, Some(&self.bias), 1, 0, 1, self.groups)?)
    }
}
fn context(x: &T, s: &mut State, key: &str, pad: usize) -> Result<T> {
    if pad == 0 {
        return Ok(x.clone());
    }
    let (b, c, _) = x.dims3()?;
    let previous = match s.get(key) {
        Some(t) => t.clone(),
        None => T::zeros((b, c, pad), x.device())?,
    };
    let joined = T::cat(&[&previous, x], 2)?;
    let end = joined.dims()[2];
    s.insert(key.into(), joined.narrow(2, end - pad..end)?.contiguous()?);
    Ok(joined)
}
struct Up {
    weight: T,
    bias: T,
    ratio: usize,
}
impl Up {
    fn load(v: &VarPath<CpuDevice>, ratio: usize) -> Result<Self> {
        let shape = v
            .shape("weight")
            .ok_or_else(|| anyhow::anyhow!("Missing transpose weight"))?
            .clone();
        let weight = v.tensor("weight", shape)?;
        let bias = v.tensor("bias", (weight.dims()[1],))?;
        Ok(Self {
            weight,
            bias,
            ratio,
        })
    }
    fn run(&self, x: &T, s: &mut State, key: &str) -> Result<T> {
        let size = x.dims()[2] * self.ratio;
        let y = x.conv_transpose1d(&self.weight, Some(&self.bias), self.ratio, 0, 0, 1)?;
        let mut head = y.narrow(2, 0..size)?.contiguous()?;
        if let Some(carry) = s.get(key) {
            let n = carry.dims()[2];
            let first = head.narrow(2, 0..n)?.contiguous()?.broadcast_add(carry)?;
            let rest = head.narrow(2, n..size)?.contiguous()?;
            head = T::cat(&[&first, &rest], 2)?;
        }
        let end = y.dims()[2];
        let tail = y
            .narrow(2, size..end)?
            .contiguous()?
            .broadcast_sub(&self.bias.reshape((1, self.bias.dims()[0], 1))?)?;
        s.insert(key.into(), tail);
        Ok(head)
    }
}
struct Layer {
    n: LayerNorm<f32, CpuDevice>,
    dw: Conv,
    n2: LayerNorm<f32, CpuDevice>,
    a: Linear<f32, CpuDevice>,
    b: Linear<f32, CpuDevice>,
}
impl Layer {
    fn load(v: &VarPath<CpuDevice>) -> Result<Self> {
        Ok(Self {
            n: LayerNorm::load(v.pp("n"), 256, 1e-5)?,
            dw: Conv::load(&v.pp("dw.conv"), 3, 256)?,
            n2: LayerNorm::load(v.pp("n2"), 256, 1e-5)?,
            a: Linear::load_b(v.pp("mlp.a"), 256, 512)?,
            b: Linear::load_b(v.pp("mlp.b"), 512, 256)?,
        })
    }
    fn run(&self, x: &T, s: &mut State, key: &str) -> Result<T> {
        let norm = self.n.forward(x)?.transpose(1, 2)?.contiguous()?;
        let dw = self.dw.run(&norm, s, key)?.transpose(1, 2)?.contiguous()?;
        let x = x.broadcast_add(&dw)?;
        let z = self
            .b
            .forward(&self.a.forward(&self.n2.forward(&x)?)?.gelu_erf()?)?;
        Ok(x.broadcast_add(&z)?)
    }
}
pub struct FastDecoder {
    input: Linear<f32, CpuDevice>,
    layers: Vec<Layer>,
    norm: LayerNorm<f32, CpuDevice>,
    head: Linear<f32, CpuDevice>,
    smooth: Conv,
    mu: T,
    sigma: T,
    conv0: Conv,
    ups: Vec<Up>,
    res: Vec<(Conv, Conv)>,
    last: Conv,
}
impl FastDecoder {
    pub fn load(path: &Path) -> Result<Self> {
        let vb = VB::load(&[path], CpuDevice)?.root();
        let mut layers = vec![];
        for i in 0..5 {
            layers.push(Layer::load(&vb.pp(format!("core.core.{i}")))?)
        }
        let mut ups = vec![];
        let mut res = vec![];
        for (i, ratio) in [6, 5, 4].into_iter().enumerate() {
            ups.push(Up::load(&vb.pp(format!("dec.up.{i}.convtr")), ratio)?);
            res.push((
                Conv::load(&vb.pp(format!("dec.res.{i}.a.conv")), 2, 1)?,
                Conv::load(&vb.pp(format!("dec.res.{i}.b.conv")), 0, 1)?,
            ));
        }
        let decoder = Self {
            input: Linear::load_b(vb.pp("core.inp"), 32, 256)?,
            layers,
            norm: LayerNorm::load(vb.pp("core.nf"), 256, 1e-5)?,
            head: Linear::load_b(vb.pp("core.head"), 256, 2048)?,
            smooth: Conv::load(&vb.pp("core.smooth"), 4, 128)?,
            mu: vb
                .tensor::<f32>("core.mu", (16, 128))?
                .transpose(0, 1)?
                .contiguous()?
                .reshape((1, 128, 1, 16))?,
            sigma: vb
                .tensor::<f32>("core.sig", (16, 128))?
                .transpose(0, 1)?
                .contiguous()?
                .reshape((1, 128, 1, 16))?,
            conv0: Conv::load(&vb.pp("dec.conv0.conv"), 2, 1)?,
            ups,
            res,
            last: Conv::load(&vb.pp("dec.last.conv"), 2, 1)?,
        };
        vb.check_all_used()?;
        Ok(decoder)
    }
    pub fn decode(&self, latent: &T, state: &mut State) -> Result<T> {
        let (b, t, c) = latent.dims3()?;
        ensure!(
            b == 1 && c == 32 && t <= 2,
            "Unexpected native latent batch"
        );
        let mut x = self.input.forward(latent)?;
        for (i, layer) in self.layers.iter().enumerate() {
            x = layer.run(&x, state, &format!("core{i}"))?;
        }
        let x = self
            .head
            .forward(&self.norm.forward(&x)?)?
            .reshape((b, t * 16, 128))?
            .transpose(1, 2)?
            .contiguous()?;
        let x = x.broadcast_add(&self.smooth.run(&x, state, "smooth")?)?;
        let x = x
            .reshape((b, 128, t, 16))?
            .broadcast_mul(&self.sigma)?
            .broadcast_add(&self.mu)?
            .reshape((b, 128, t * 16))?;
        let mut x = self.conv0.run(&x, state, "conv0")?;
        for i in 0..3 {
            x = self.ups[i].run(&x.elu(1.)?, state, &format!("up{i}"))?;
            let (a, b) = &self.res[i];
            let residual = b.run(
                &a.run(&x.elu(1.)?, state, &format!("res{i}.a"))?.elu(1.)?,
                state,
                &format!("res{i}.b"),
            )?;
            x = x.broadcast_add(&residual)?;
        }
        Ok(self.last.run(&x.elu(1.)?, state, "last")?)
    }
}

/// File-only parity test; inputs and outputs are raw little-endian float32.
#[cfg(test)]
pub fn parity(directory: &Path) -> Result<()> {
    let bytes = std::fs::read(directory.join("latent.f32"))?;
    ensure!(bytes.len() % 128 == 0, "Invalid latent fixture");
    let values = bytes
        .chunks_exact(4)
        .map(|v| f32::from_le_bytes(v.try_into().unwrap()))
        .collect::<Vec<_>>();
    let frames = values.len() / 32;
    let latent = T::from_vec(values, (1, frames, 32), &CpuDevice)?;
    let decoder = FastDecoder::load(&directory.join("decoder.safetensors"))?;
    let mut state = State::new();
    let mut output = vec![];
    let mut start = 0;
    while start < frames {
        let end = (start + if start % 3 == 0 { 1 } else { 2 }).min(frames);
        output.extend(
            decoder
                .decode(&latent.narrow(1, start..end)?.contiguous()?, &mut state)?
                .to_vec()?,
        );
        start = end;
    }
    let data = output
        .iter()
        .flat_map(|v| v.to_le_bytes())
        .collect::<Vec<_>>();
    std::fs::write(directory.join("native.f32"), data)?;
    Ok(())
}
