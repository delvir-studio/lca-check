"""Small, well-formed picture files of any stated size, built by hand (the picture data itself is a stub)."""
import struct
import zlib


def chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def png(w: int, h: int, before: bytes = b"", after: bytes = b"") -> bytes:
    head = chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 0, 0, 0, 0))
    return b"\x89PNG\r\n\x1a\n" + before + head + after + chunk(b"IDAT", zlib.compress(b"\0")) + chunk(b"IEND", b"")


def segment(kind: int, data: bytes) -> bytes:
    return bytes((0xFF, kind)) + struct.pack(">H", len(data) + 2) + data


def frame(w: int, h: int, kind: int = 0xC0) -> bytes:
    return segment(kind, struct.pack(">BHHB", 8, h, w, 1) + b"\x01\x11\0")


def jpeg(w: int, h: int, before: bytes = b"", after: bytes = b"") -> bytes:
    return b"\xff\xd8" + before + frame(w, h) + after + segment(0xDA, b"\x01\x01\0\0\x3f\0") + b"\x12\x34\xff\0\x56\xff\xd9"
