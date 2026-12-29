"""Pinned Qwen BPE. The compressed tokenizer is distributed under Apache-2.0."""

import gzip
from functools import lru_cache
from hashlib import sha256
from pathlib import Path

from tokenizers import Tokenizer

TOKENIZER_SHA256 = "c0382117ea329cdf097041132f6d735924b697924d6f6fc3945713e96ce87539"


@lru_cache(maxsize=1)
def tokenizer() -> Tokenizer:
    raw = gzip.decompress(Path(__file__).with_name("qwen-tokenizer.json.gz").read_bytes())
    if sha256(raw).hexdigest() != TOKENIZER_SHA256:
        raise ValueError("Qwen tokenizer digest mismatch")
    return Tokenizer.from_str(raw.decode("utf-8"))


@lru_cache(maxsize=8192)
def count(text: str) -> int:
    return len(tokenizer().encode(text, add_special_tokens=False).ids)


def clip(text: str, budget: int, tail: bool = False) -> str:
    """Truncate at a character boundary without decoding partial UTF-8 tokens."""
    if budget <= 0:
        return ""
    encoded = tokenizer().encode(text, add_special_tokens=False)
    if len(encoded.ids) <= budget:
        return text
    offsets = encoded.offsets
    while budget:
        part = text[offsets[-budget][0] :] if tail else text[: offsets[budget - 1][1]]
        if count(part) <= budget:
            return part
        budget -= 1
    return ""
