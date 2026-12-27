"""Take a photo with the P1S's own chamber camera, over the local network.

The P1 series serves JPEGs on port 6000 over TLS: we send one 80-byte login, then every
photo arrives as a 16-byte header (its first 4 bytes are the size) followed by the JPEG.
The printer serves only two viewers at a time, so we connect for each photo and leave.
"""
import socket
import ssl
import struct

BIGGEST = 4 << 20  # bytes; far more than any real photo


def take_photo(host: str, access_code: str, port: int = 6000, timeout: float = 15) -> bytes:
    """One fresh JPEG. Raises OSError with a plain reason if there is none."""
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    # The printer's certificate is not signed by a public authority, so it is not checked.
    tls.check_hostname = False
    tls.verify_mode = ssl.CERT_NONE
    tls.maximum_version = ssl.TLSVersion.TLSv1_2  # some printer firmware hangs on 1.3
    with socket.create_connection((host, port), timeout) as raw, tls.wrap_socket(raw) as sock:
        sock.sendall(struct.pack("<IIII32s32s", 0x40, 0x3000, 0, 0, b"bblp", access_code.encode()))
        with sock.makefile("rb") as stream:
            _read(stream)  # may have been waiting in the printer; the next one is new
            return _read(stream)


def _read(stream) -> bytes:
    head = stream.read(16)
    if len(head) < 16:
        raise OSError("the printer closed the camera connection; check the access code")
    size = struct.unpack("<I", head[:4])[0]
    if size > BIGGEST:
        raise OSError("the printer sent something that is not a photo")
    jpeg = stream.read(size)
    if len(jpeg) < size or not jpeg.startswith(b"\xff\xd8"):
        raise OSError("the printer sent a broken photo")
    return jpeg
