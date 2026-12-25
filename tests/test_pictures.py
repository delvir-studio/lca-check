"""The size measured from a picture file is the one a decoder uses, or none at all. Never smaller."""
import io
import random
import struct
import warnings

import pytest
from pictures import chunk, frame, jpeg, png, segment

from lcacheck import web

Image = pytest.importorskip("PIL.Image")
JPEG, PNG = "image/jpeg", "image/png"


def pillow(raw):
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return Image.open(io.BytesIO(raw)).size
    except Exception:  # not a picture to Pillow
        return None


def saved(kind, w, h, **options):
    out = io.BytesIO()
    Image.effect_noise((w, h), 60).save(out, kind, **options)
    return out.getvalue()


def test_the_reviewers_file_with_a_small_header_hidden_in_a_comment():
    big = jpeg(8000, 8000)
    seg = lambda n: b"\xff\xfe" + struct.pack(">H", n) + b"A" * (n - 2)  # noqa: E731
    raw = bytearray(b"\xff\xd8\xff\xd0" + seg(100) + seg(65533) + seg(200) + big[2:])
    at = 4 + struct.unpack(">H", raw[4:6])[0]
    fake = b"\xff\xc0" + struct.pack(">HBHHB", 11, 8, 100, 100, 1) + b"\x01\x11\x00\xff\xda"
    raw[at:at + len(fake)] = fake
    assert pillow(bytes(raw)) == (8000, 8000)
    assert web._pixels(bytes(raw), JPEG) is None


@pytest.mark.parametrize("raw", [
    *[jpeg(100, 100, before=bytes((0xFF, m))) for m in (0x01, *range(0xD0, 0xDA))],  # markers with no length
    *[jpeg(100, 100, after=bytes((0xFF, m))) for m in (0x01, *range(0xD0, 0xDA))],
    jpeg(100, 100, before=b"\xff\xfe\0\0"), jpeg(100, 100, before=b"\xff\xfe\0\1"),  # a length under 2
    jpeg(100, 100, before=b"\xff\xfe\xff\xff"), jpeg(100, 100, before=b"xx"), jpeg(100, 100, before=b"\xff\0"),
    jpeg(100, 100, before=frame(9000, 9000)), jpeg(9000, 9000, after=frame(100, 100)), jpeg(100, 100, after=frame(100, 100)),  # two frames
    jpeg(100, 100) + frame(9000, 9000), jpeg(100, 100)[:-2] + b"\xff\xff" + frame(9000, 9000)[1:],  # one after the picture starts
    jpeg(100, 100)[:12], b"\xff\xd8" + frame(100, 100), b"\xff\xd8", b"\xff\xd8" + frame(100, 100) + b"\xff\xd9",  # no picture data
    b"\xff\xd8" + segment(0xDA, b"\1\1\0\0\x3f\0"), jpeg(0, 100), jpeg(100, 0),
    b"\xff\xd8" + segment(0xC0, b"\x08\0\x64\0\x64\x03\x01\x11\0") + segment(0xDA, b"\1\1\0\0\x3f\0"),  # a header of the wrong length
    *[b"\xff\xd8" + frame(100, 100, m) + segment(0xDA, b"\1\1\0\0\x3f\0") for m in (0xC3, 0xC5, 0xC8, 0xC9, 0xCC, 0xCF)]])
def test_jpeg_files_that_are_not_plain_are_refused(raw):
    assert web._pixels(raw, JPEG) is None


def broken(raw, at, value):
    return raw[:at] + bytes([value]) + raw[at + 1:]


@pytest.mark.parametrize("raw", [
    png(100, 100, before=chunk(b"tEXt", b"a")), png(100, 100, after=chunk(b"IHDR", struct.pack(">IIBBBBB", 9000, 9000, 8, 0, 0, 0, 0))),
    broken(png(100, 100), 19, 9), broken(png(100, 100), 11, 14), broken(png(100, 100), 11, 12), png(100, 100) + b"x", png(100, 100)[:-1], png(100, 100)[:33],
    b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">II", 100, 100)) + chunk(b"IDAT", b"") + chunk(b"IEND", b""),
    b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 9, 9, 8, 0, 0, 0, 0)) + chunk(b"IEND", b""), png(0, 100), png(100, 0)])
def test_png_files_that_are_not_plain_are_refused(raw):
    assert web._pixels(raw, PNG) is None


def test_ordinary_files_are_measured():
    for size in ((1237, 1600), (2000, 1500), (31, 7)):
        for raw in (saved("JPEG", *size), saved("JPEG", *size, progressive=True, optimize=True), saved("JPEG", *size, exif=b"Exif\0\0" + b"x" * 40), saved("JPEG", *size, comment=b"hi", icc_profile=b"i" * 70_000)):
            assert web._pixels(raw, JPEG) == size
        assert web._pixels(saved("PNG", *size), PNG) == size
    assert web._pixels(jpeg(300, 200, before=b"\xff" * 5 + segment(0xFE, b"note")), JPEG) == (300, 200)


def test_hundreds_of_odd_files_never_measure_smaller_than_the_decoder_sees():
    rnd = random.Random(20261225)
    decoded = measured = 0
    for n in range(1200):
        w, h = rnd.choice((rnd.randint(1, 400), rnd.randint(2001, 9000))), rnd.randint(1, 400)
        kind = rnd.choice((JPEG, PNG))
        if kind == JPEG:
            def bit():
                small = frame(rnd.randint(1, 60), rnd.randint(1, 60))
                return rnd.choice((b"", b"\xff" * rnd.randint(1, 4), segment(0xFE, rnd.randbytes(rnd.randint(0, 90))), segment(0xFE, b"A" * rnd.randint(0, 30) + small),
                                   segment(0xE1, b"Exif\0\0" + jpeg(9, 9)), bytes((0xFF, rnd.randint(0xD0, 0xD7))), b"\xff\x01", small, segment(0xDD, b"\0\x08")))
            if n % 3:
                raw = jpeg(w, h, before=b"".join(bit() for _ in range(rnd.randint(0, 5))), after=b"".join(bit() for _ in range(rnd.randint(0, 3))))
            else:
                raw = saved("JPEG", min(w, 500), h, progressive=rnd.random() < .5, quality=rnd.randint(20, 95), **({"restart_marker_rows": 1} if rnd.random() < .5 else {}))
        elif n % 3:
            def extra():
                return b"".join(chunk(rnd.choice((b"tEXt", b"pHYs", b"IHDR", b"zzZz")), rnd.randbytes(rnd.choice((9, 13, 40)))) for _ in range(rnd.randint(0, 2)))
            raw = png(w, h, before=extra() if rnd.random() < .3 else b"", after=extra())
        else:
            raw = saved("PNG", min(w, 500), h)
        if rnd.random() < .35:  # and a few flipped bytes in the first part
            raw = bytearray(raw)
            for _ in range(rnd.randint(1, 3)):
                raw[rnd.randrange(8 if kind == PNG else 3, min(len(raw), 260))] = rnd.randrange(256)
            raw = bytes(raw)
        got, real = web._pixels(raw, kind), pillow(raw)
        decoded += real is not None
        if got is not None:
            measured += 1
            assert real is None or got == real, (n, kind, got, real)
    print("decoded", decoded, "measured", measured)
    assert decoded > 700 and measured > 350
