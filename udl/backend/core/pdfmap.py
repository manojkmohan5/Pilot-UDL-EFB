"""Map nodes to PDF pages through the rendition's bookmark outline.

The client's PDFs carry one bookmark per chapter, section and topic, titled "number title",
in document order. Bookmarks carry no node ids, so the match is by label within one revision.
"""
from __future__ import annotations

from dataclasses import dataclass

import pymupdf


@dataclass
class PdfInfo:
    page_count: int
    outline: list[dict]  # [{"level", "title", "page"}]
    title: str
    first_page_text: str


def inspect(data: bytes) -> PdfInfo:
    """Raises pymupdf.FileDataError unless the bytes are a PDF that can be read: MuPDF also opens
    images and SVG as documents, and a password-protected PDF has nothing to read."""
    try:
        with pymupdf.open(stream=data, filetype="pdf") as doc:
            if not doc.is_pdf or doc.needs_pass:
                raise pymupdf.FileDataError("not a readable PDF")
            return PdfInfo(
                page_count=doc.page_count,
                # a bookmark with no target page (-1) leads nowhere, so it matches no node
                outline=[{"level": level, "title": title, "page": page} for level, title, page in doc.get_toc() if page >= 1],
                title=(doc.metadata or {}).get("title") or "",
                first_page_text=doc[0].get_text() if doc.page_count else "",
            )
    except pymupdf.FileDataError:
        raise
    except Exception as error:  # MuPDF reports a damaged file in several ways
        raise pymupdf.FileDataError(f"damaged PDF: {error}") from error


def page_text(data: bytes) -> list[str]:
    """Plain text of each page (for PDF-only documents)."""
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        return [page.get_text() for page in doc]


def page_map(labels: list[tuple[str, str]], outline: list[dict]) -> tuple[dict[str, int], list[str]]:
    """labels: [(node_id, "number title")] in document order.
    Returns ({node_id: page}, [unmatched node ids])."""
    titles = [o["title"] for o in outline]
    if titles == [label for _, label in labels]:
        return {node_id: o["page"] for (node_id, _), o in zip(labels, outline)}, []
    by_title: dict[str, int] = {}
    for o in outline:
        by_title.setdefault(o["title"], o["page"])
    pages, unmatched = {}, []
    for node_id, label in labels:
        if label in by_title:
            pages[node_id] = by_title[label]
        else:
            unmatched.append(node_id)
    return pages, unmatched
