"""AutoResearch-X arx/training.py Decoder, MIT. See notices/AutoResearch-X.txt.

The selected checkpoint uses SiLU. Only the torch model definition is extracted.
"""

import torch
from torch import nn
from torch.nn import functional as F


def norm(tensor):
    return F.rms_norm(tensor, (tensor.size(-1),), eps=1e-5)


class Block(nn.Module):
    def __init__(self, width, activation):
        super().__init__()
        self.qkv = nn.Linear(width, width * 3, bias=False)
        self.projection = nn.Linear(width, width, bias=False)
        self.up = nn.Linear(width, width * 3, bias=False)
        self.down = nn.Linear(width * 3, width, bias=False)
        self.activation = activation

    def forward(self, x, cos, sin):
        b, t, d = x.shape
        q, k, v = self.qkv(norm(x)).view(b, t, 3, d // 16, 16).unbind(2)

        def rotary(y):
            left, right = norm(y).chunk(2, -1)
            return torch.cat([left * cos - right * sin, right * cos + left * sin], -1).transpose(
                1, 2
            )

        y = F.scaled_dot_product_attention(rotary(q), rotary(k), v.transpose(1, 2), is_causal=True)
        x = x + self.projection(y.transpose(1, 2).reshape(b, t, d))
        h = self.up(norm(x))
        h = F.relu(h).square() if self.activation == "relu2" else F.silu(h)
        return x + self.down(h)


class Decoder(nn.Module):
    def __init__(self, recipe, width=48, depth=2):
        super().__init__()
        self.embedding = nn.Embedding(256, width)
        self.layers = nn.ModuleList(Block(width, recipe["activation"]) for _ in range(depth))
        self.head = nn.Linear(width, 256, bias=False)
        theta = torch.outer(torch.arange(128), 10000 ** (-torch.arange(8).float() / 8))
        self.register_buffer("cos", theta.cos()[None, :, None, :], persistent=False)
        self.register_buffer("sin", theta.sin()[None, :, None, :], persistent=False)

    def forward(self, tokens):
        t = tokens.size(1)
        x = norm(self.embedding(tokens))
        for layer in self.layers:
            x = layer(x, self.cos[:, :t], self.sin[:, :t])
        return self.head(norm(x))
