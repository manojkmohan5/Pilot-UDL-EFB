"""PDFs built in code, so the tests need no PDF files (T2, T3 and T5 use these)."""
import struct
import zlib

import pymupdf

from core import fltpub


def pdf_with_outline(titles: list[str]) -> bytes:
    doc = pymupdf.open()
    doc.new_page()
    doc.set_toc([[1, title, 1] for title in titles])
    return doc.tobytes()


def bookmarks_for(xml: bytes) -> list[str]:
    """The bookmark titles a rendition of this manual carries: "number title" for every
    chapter, section and topic, in document order."""
    return [f"{n.number} {n.title}" for n in fltpub.parse(xml).nodes]


def pdf_with_bookmarks(bookmarks: list[tuple[str, int]]) -> bytes:
    """A PDF whose bookmarks are (title, page); page -1 is a bookmark that leads nowhere."""
    doc = pymupdf.open()
    doc.new_page()
    doc.set_toc([[1, title, page] for title, page in bookmarks])
    return doc.tobytes()


def png() -> bytes:
    """A 1x1 PNG image: MuPDF opens it as a one-page document, though it is no PDF."""
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    header = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(b"\x00\xff\x00\x00")) + chunk(b"IEND", b"")


def password_protected(data: bytes) -> bytes:
    """The PDF, encrypted so that it opens only with a password."""
    doc = pymupdf.open(stream=data, filetype="pdf")
    return doc.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="owner", user_pw="user")


def rendition_of(xml: bytes) -> bytes:
    """A PDF whose bookmarks match the manual exactly."""
    return pdf_with_outline(bookmarks_for(xml))
