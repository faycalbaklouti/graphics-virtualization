"""XWD files as `xwd -root -silent` writes them on a dom0 X screen.

Layout (X11 XWDFile.h): XWDFileHeader with 25 big-endian 32-bit fields and file_version 7, the
window name with its NUL byte, one 12-byte XWDColor per colormap entry of the TrueColor depth-24
visual (pixel, red, green, blue, flags, pad; big-endian), then bytes_per_line * height bytes of
ZPixmap data, 32 bits per pixel in LSBFirst byte order. This writer was compared byte for byte
with a real `xwd -root -silent` of Xvfb (evidence/fixtures-desktop/08-xwd-crosscheck.txt): all
bytes are equal except the pad byte of the colour entries, which xwd never initialises (Fedora's
xwd wrote 0xbf in one run and 0x1d in the next). This writer puts 0 there; readers must ignore it.
"""
import struct

XWD_FILE_VERSION = 7
Z_PIXMAP = 2
LSB_FIRST = 0
TRUE_COLOR = 4
#: xwd names a window without WM_NAME, such as the root window, "xwdump"
ROOT_NAME = b"xwdump"


def xwd(width: int, height: int, rgb: bytes, name: bytes = ROOT_NAME) -> bytes:
    """The XWD file of a width x height root whose pixels are RGB bytes, rows from the top"""
    if len(rgb) != width * height * 3:
        raise ValueError("pixel data does not match the size")
    name = name + b"\0"
    header = struct.pack(
        ">25I", 100 + len(name), XWD_FILE_VERSION, Z_PIXMAP, 24, width, height, 0, LSB_FIRST,
        32, LSB_FIRST, 32, 32, width * 4, TRUE_COLOR, 0xFF0000, 0x00FF00, 0x0000FF, 8, 256, 256,
        width, height, 0, 0, 0)
    colours = b"".join(struct.pack(">IHHHBB", i * 0x010101, i * 0x0101, i * 0x0101, i * 0x0101, 7, 0)
                       for i in range(256))
    pixels = bytearray(width * height * 4)
    pixels[0::4] = rgb[2::3]
    pixels[1::4] = rgb[1::3]
    pixels[2::4] = rgb[0::3]
    return header + name + colours + bytes(pixels)
