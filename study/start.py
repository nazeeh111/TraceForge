"""Extract just the public starter weights, discarding optimizer state."""

import argparse
from pathlib import Path

import torch
from safetensors.torch import load_file, save

from .common import atomic, sha
from .decoder import Decoder

SOURCE = "c7ab36168ffa3b27c54458ac94aacae4600be6c074aa4927c42af26f6e06ceba"
START = "study/start/decoder.safetensors"


def model():
    m = Decoder({"activation": "silu"})
    m.load_state_dict(load_file(START), strict=True)
    return m


def extract(p):
    if sha(p) != SOURCE:
        raise ValueError("wrong base checkpoint")
    original = load_file(p)
    data = {k[2:]: v for k, v in original.items() if k.startswith("w.")}
    atomic(START, save(data))
    m = model()
    assert all(torch.equal(v, original["w." + k]) for k, v in m.state_dict().items())
    print(sum(v.numel() for v in data.values()), sha(START))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("arx", type=Path)
    extract(ap.parse_args().arx / "evidence/rtl/checkpoints" / (SOURCE + ".safetensors"))
