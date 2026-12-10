"""The gzip members the generator writes, byte for byte the same on every Python."""
import gzip


def compress(raw: bytes) -> bytes:
    """gzip.compress(raw, mtime=0) with the OS byte that Python 3.13 writes (255). Python 3.11 and 3.12 let zlib write
    the header for mtime=0, with OS byte 3, so every compressed fixture differed in that byte (the <second build host> host's 3.12.3)."""
    member = gzip.compress(raw, mtime=0)
    return member[:9] + b"\xff" + member[10:]
