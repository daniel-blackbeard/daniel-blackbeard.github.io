#!/usr/bin/env python3
"""Strip metadata from JPEG files in place, without re-encoding the image.

Usage: strip_exif.py FILE.jpg [FILE.jpg ...]
"""
import os
import struct
import sys


def orientation(payload):
    """Return the EXIF rotation flag (1-8) of an APP1 payload, or None."""
    tiff = payload[6:]
    end = "<" if tiff[:2] == b"II" else ">"
    try:
        ifd = struct.unpack_from(end + "I", tiff, 4)[0]
        for i in range(struct.unpack_from(end + "H", tiff, ifd)[0]):
            entry = ifd + 2 + 12 * i
            if struct.unpack_from(end + "H", tiff, entry)[0] == 0x0112:
                return struct.unpack_from(end + "H", tiff, entry + 8)[0]
    except struct.error:
        pass
    return None


def orientation_segment(value):
    """Build an APP1 segment holding only the rotation flag."""
    tiff = struct.pack(">2sHIHHHIHHI", b"MM", 42, 8, 1, 0x0112, 3, 1, value, 0, 0)
    payload = b"Exif\0\0" + tiff
    return b"\xff\xe1" + struct.pack(">H", len(payload) + 2) + payload


def keep(marker, payload):
    """Keep image data, the JFIF header, the colour profile and Adobe colour info."""
    if marker == 0xFE:
        return False
    if not 0xE0 <= marker <= 0xEF:
        return True
    if marker == 0xE2:
        return payload.startswith(b"ICC_PROFILE\0")
    return marker in (0xE0, 0xEE)


def strip(data):
    if data[:2] != b"\xff\xd8":
        raise ValueError("not a JPEG")
    out, rotation, pos = [], None, 2
    while True:
        if data[pos] != 0xFF:
            raise ValueError("corrupt JPEG")
        marker = data[pos + 1]
        if marker == 0xFF:  # fill byte
            pos += 1
            continue
        if marker == 0xD9:  # end of image: anything after it is dropped
            break
        stop = pos + 2 + struct.unpack_from(">H", data, pos + 2)[0]
        payload = data[pos + 4:stop]
        if marker == 0xE1 and payload.startswith(b"Exif\0\0"):
            rotation = orientation(payload) or rotation
        if marker == 0xDA:  # scan data runs until the next real marker
            while not (data[stop] == 0xFF and data[stop + 1] != 0x00
                       and not 0xD0 <= data[stop + 1] <= 0xD7):
                stop += 1
        if keep(marker, payload):
            out.append(data[pos:stop])
        pos = stop
    if rotation and rotation != 1:
        # JFIF, when present, has to stay the first segment
        at = 1 if out and out[0][1] == 0xE0 else 0
        out.insert(at, orientation_segment(rotation))
    return b"\xff\xd8" + b"".join(out) + b"\xff\xd9"


def main(paths):
    if not paths:
        sys.exit(__doc__)
    failed = False
    for path in paths:
        try:
            with open(path, "rb") as f:
                data = f.read()
            clean = strip(data)
        except (OSError, ValueError, IndexError, struct.error) as err:
            print(f"{path}: skipped ({err})", file=sys.stderr)
            failed = True
            continue
        if clean == data:
            print(f"{path}: already clean")
            continue
        with open(path + ".tmp", "wb") as f:
            f.write(clean)
        os.replace(path + ".tmp", path)
        print(f"{path}: removed {len(data) - len(clean)} bytes")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main(sys.argv[1:])
