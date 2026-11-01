"""Model-local small matrix operations for the upstream Apache-2.0 G2P.

Adaptation of SupraLabs' NumPy OOV runtime; original bundle notices still apply.
Avoids changing process-wide BLAS threads, environment, NumPy or other engines.
Greedy decoding and weights are unchanged. Token parity is tested separately.
"""
from collections import OrderedDict

import numpy as np


def fallback_model(module, check, path):
    def mm(a, b):
        check()
        # optimize=False is intentional: do not dispatch these tiny operations
        # back to the multithreaded BLAS path which caused the original stall.
        if a.ndim == 1:
            return np.einsum('i,ij->j', a, b, optimize=False)
        return np.einsum('ij,jk->ik', a, b, optimize=False)

    class Attention:
        def __init__(self, original):
            self.__dict__.update(original.__dict__)

        def __call__(self, query, memory, causal=False):
            q = (mm(query, self.q_w) + self.q_b) * self.scaling
            k = mm(memory, self.k_w) + self.k_b
            v = mm(memory, self.v_w) + self.v_b
            scores = mm(q, k.T)
            if causal:
                mask = np.triu(np.ones(scores.shape, dtype=bool), k=1)
                scores = np.where(mask, np.float32(-np.inf), scores)
            return mm(mm(module._softmax(scores), v), self.o_w) + self.o_b

    class Layer:
        def __init__(self, original):
            self.__dict__.update(original.__dict__)
            self.self_attn = Attention(original.self_attn)
            self.cross_attn = Attention(original.cross_attn) if original.cross_attn else None

        def __call__(self, hidden, memory, causal):
            check()
            hidden = module._layer_norm(hidden + self.self_attn(hidden, hidden, causal), *self.self_ln, self.eps)
            if self.cross_attn is not None:
                if memory is None:
                    raise module.OOVModelError('Missing encoder memory')
                hidden = module._layer_norm(hidden + self.cross_attn(hidden, memory), *self.cross_ln, self.eps)
            ffn = mm(module._gelu_exact(mm(hidden, self.fc1_w) + self.fc1_b), self.fc2_w) + self.fc2_b
            return module._layer_norm(hidden + ffn, *self.final_ln, self.eps)

    class Fallback(module.OOVPhonemizer):
        def __init__(self):
            super().__init__(path)
            self.encoder = Layer(self.encoder)
            self.decoder = Layer(self.decoder)
            self.cache = OrderedDict()

        def _encode(self, ids):
            check()
            return super()._encode(ids)

        def _decode_step(self, ids, memory):
            check()
            hidden = self.embed[ids] + self.dec_pos[self.offset:self.offset + len(ids)]
            hidden = module._layer_norm(hidden, *self.dec_ln, self.eps)
            hidden = self.decoder(hidden, memory, causal=True)
            return mm(hidden[-1], self.embed.T) + self.logit_bias

        def __call__(self, word):
            check()
            if word in self.cache:
                self.cache.move_to_end(word)
                return self.cache[word]
            result = super().__call__(word)
            check()
            self.cache[word] = result
            if len(self.cache) > 512:
                self.cache.popitem(last=False)
            return result

    return Fallback()
