"""Standart kütüphaneyle PNG kodlama."""

from __future__ import annotations

import struct
import zlib


def encode_png(width: int, height: int, filtered_rows: bytes, *, alpha: bool = False, level: int = 1) -> bytes:
    """8 bit RGB (``alpha`` ile RGBA) PNG. Her satır bir filtre baytıyla başlar."""

    def chunk(tag: bytes, payload: bytes) -> bytes:
        return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", zlib.crc32(tag + payload))

    header = struct.pack(">IIBBBBB", width, height, 8, 6 if alpha else 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(filtered_rows, level=level))
        + chunk(b"IEND", b"")
    )
