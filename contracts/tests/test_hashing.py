import pytest

from thoondil_contracts.hashing import (
    GENESIS_HASH,
    canonical_sha256,
    chain_link,
    sha256_file,
    sha256_hex,
)


def test_known_vectors():
    assert sha256_hex(b"") == "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    assert sha256_hex("abc") == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"


def test_str_is_utf8():
    assert sha256_hex("வணக்கம்") == sha256_hex("வணக்கம்".encode("utf-8"))


def test_file_matches_bytes(tmp_path):
    p = tmp_path / "f.bin"
    p.write_bytes(b"x" * 3_000_000)
    assert sha256_file(p, chunk_size=1024) == sha256_hex(b"x" * 3_000_000)


def test_canonical_is_key_order_independent():
    assert canonical_sha256({"b": 1, "a": "த"}) == canonical_sha256({"a": "த", "b": 1})


def test_chain_link():
    r = sha256_hex("record")
    assert chain_link(GENESIS_HASH, r) == sha256_hex(GENESIS_HASH + r)
    with pytest.raises(ValueError):
        chain_link("abc", r)
    with pytest.raises(ValueError):
        chain_link(GENESIS_HASH, r.upper())
