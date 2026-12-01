"""Read and verify one ``udl-release/1`` release package (spec section 8).

Nothing here touches the database or the file system: ``open_package`` takes
the ZIP's bytes and returns its verified files in memory, or raises
``PackageError`` naming what is wrong. The ZIP is never extracted with
``extractall``; each entry is read by name, with sizes capped.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
import hashlib
import io
import json
import re
import stat
import zipfile

FORMAT = "udl-release/1"
MANIFEST = "manifest.json"
# Files the format defines, keyed by their ``manifest.files`` role.
KNOWN_FILES = {
    "nodes": "nodes.json",
    "changes": "changes.json",
    "content": "content.xml",
    "rendition": "rendition.pdf",
}
_SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_DOC_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_MAX_ENTRIES = 32


class PackageError(ValueError):
    """The package is unsafe, incomplete or inconsistent; nothing is installed."""


@dataclass
class ReleasePackage:
    manifest: dict
    files: dict[str, bytes]
    sha256: str  # of the whole ZIP
    nodes: dict | None = None
    changes: dict | None = None
    extras: list[str] = field(default_factory=list)

    @property
    def document(self) -> dict:
        return self.manifest["document"]

    @property
    def revision(self) -> dict:
        return self.manifest["revision"]

    @property
    def doc_id(self) -> str:
        return self.document["docId"]

    @property
    def number(self) -> int:
        return self.revision["number"]

    @property
    def content_format(self) -> str:
        return self.document["contentFormat"]

    @property
    def effective_date(self) -> date:
        return date.fromisoformat(self.revision["effectiveDate"])

    def file(self, role: str) -> bytes | None:
        name = (self.manifest.get("files") or {}).get(role)
        if name is None and role == "rendition" and self.content_format == "pdf":
            name = KNOWN_FILES["rendition"]
        return self.files.get(name) if name else None


def _check_entry_name(name: str) -> None:
    if not name or "/" in name or "\\" in name or name in {".", ".."} or "\x00" in name:
        raise PackageError(f"Unsafe file path in package: {name!r}.")
    if not _SAFE_NAME.match(name):
        raise PackageError(f"Unsafe file name in package: {name!r}.")


def _read_entries(data: bytes, max_uncompressed: int) -> dict[str, bytes]:
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, zipfile.LargeZipFile, ValueError) as error:
        raise PackageError(f"Not a readable ZIP file: {error}.") from None
    with archive:
        infos = archive.infolist()
        if len(infos) > _MAX_ENTRIES:
            raise PackageError(f"Package has {len(infos)} entries; at most {_MAX_ENTRIES} are allowed.")
        names = [info.filename for info in infos]
        duplicates = sorted({name for name in names if names.count(name) > 1})
        if duplicates:
            raise PackageError(f"Package repeats file names: {', '.join(duplicates)}.")
        lowered = [name.lower() for name in names]
        if len(set(lowered)) != len(lowered):
            raise PackageError("Package has file names that differ only by case.")
        declared = 0
        for info in infos:
            _check_entry_name(info.filename)
            if info.is_dir():
                raise PackageError(f"Package contains a folder: {info.filename!r}.")
            mode = info.external_attr >> 16
            if mode and stat.S_ISLNK(mode):
                raise PackageError(f"Package contains a symbolic link: {info.filename!r}.")
            if info.flag_bits & 0x1:
                raise PackageError(f"Package contains an encrypted file: {info.filename!r}.")
            declared += info.file_size
        if declared > max_uncompressed:
            raise PackageError(f"Package expands to {declared} bytes; the limit is {max_uncompressed}.")
        files: dict[str, bytes] = {}
        total = 0
        for info in infos:
            try:
                with archive.open(info) as handle:
                    content = handle.read(info.file_size + 1)
            except (zipfile.BadZipFile, RuntimeError, NotImplementedError, OSError, EOFError) as error:
                raise PackageError(f"Cannot read {info.filename!r}: {error}.") from None
            if len(content) != info.file_size:
                raise PackageError(f"{info.filename!r} is not the size the ZIP declares.")
            total += len(content)
            if total > max_uncompressed:
                raise PackageError(f"Package expands beyond the {max_uncompressed}-byte limit.")
            files[info.filename] = content
        return files


def _json_file(files: dict[str, bytes], name: str) -> dict:
    try:
        value = json.loads(files[name].decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise PackageError(f"{name} is not valid JSON: {error}.") from None
    if not isinstance(value, dict):
        raise PackageError(f"{name} must be a JSON object.")
    return value


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise PackageError(message)


def _iso_date(value, label: str, *, nullable: bool = False) -> None:
    if value is None and nullable:
        return
    try:
        date.fromisoformat(value)
    except (TypeError, ValueError):
        raise PackageError(f"{label} must be a YYYY-MM-DD date.") from None
    _require(len(value) == 10, f"{label} must be a YYYY-MM-DD date.")


def validate_manifest(manifest: dict) -> None:
    _require(manifest.get("format") == FORMAT, f"manifest.format must be {FORMAT!r}, not {manifest.get('format')!r}.")
    document, revision = manifest.get("document"), manifest.get("revision")
    _require(isinstance(document, dict), "manifest.document is missing.")
    _require(isinstance(revision, dict), "manifest.revision is missing.")
    doc_id = document.get("docId")
    _require(isinstance(doc_id, str) and bool(_DOC_ID.match(doc_id)), "manifest.document.docId is missing or not a safe ID.")
    _require(isinstance(document.get("title"), str) and document["title"].strip() != "", "manifest.document.title is missing.")
    _require(document.get("contentFormat") in {"xml", "pdf"}, "manifest.document.contentFormat must be 'xml' or 'pdf'.")
    if "download" in document:
        _require(document["download"] in {"automatic", "user"}, "manifest.document.download must be 'automatic' or 'user'.")
    number = revision.get("number")
    _require(isinstance(number, int) and not isinstance(number, bool) and number >= 0, "manifest.revision.number must be a whole number.")
    _require(isinstance(revision.get("label"), str) and revision["label"].strip() != "", "manifest.revision.label is missing.")
    _iso_date(revision.get("effectiveDate"), "manifest.revision.effectiveDate")
    _iso_date(revision.get("revisionDate"), "manifest.revision.revisionDate", nullable=document["contentFormat"] == "pdf")
    if "compliance" in revision:
        _require(isinstance(revision["compliance"], list), "manifest.revision.compliance must be a list.")
    previous = manifest.get("previousRevision")
    if previous is not None:
        _require(isinstance(previous, dict) and isinstance(previous.get("number"), int), "manifest.previousRevision.number must be a whole number.")
        _require(previous["number"] < number, "manifest.previousRevision must be earlier than the revision.")
    files = manifest.get("files", {})
    _require(isinstance(files, dict), "manifest.files must be an object.")
    for role, name in files.items():
        if name is not None:
            _require(isinstance(name, str), f"manifest.files.{role} must be a file name.")
            _check_entry_name(name)
            _require(name != MANIFEST, "manifest.files cannot name manifest.json.")
    sha = manifest.get("sha256")
    _require(isinstance(sha, dict) and bool(sha), "manifest.sha256 is missing.")
    for name, digest in sha.items():
        _check_entry_name(name)
        _require(isinstance(digest, str) and bool(_SHA256.match(digest.lower())), f"manifest.sha256[{name!r}] is not a SHA-256 hex digest.")


def open_package(data: bytes, *, max_bytes: int, max_uncompressed: int) -> ReleasePackage:
    """Verify a package completely, or raise ``PackageError``."""
    _require(len(data) <= max_bytes, f"Package is {len(data)} bytes; the limit is {max_bytes}.")
    files = _read_entries(data, max_uncompressed)
    _require(MANIFEST in files, "Package has no manifest.json.")
    manifest = _json_file(files, MANIFEST)
    validate_manifest(manifest)
    checksums = {name: digest.lower() for name, digest in manifest["sha256"].items()}

    # Every file other than the manifest must be listed and must match.
    for name, content in files.items():
        if name == MANIFEST:
            continue
        _require(name in checksums, f"{name} is in the package but has no checksum in manifest.sha256.")
    for name, digest in checksums.items():
        _require(name in files, f"{name} is listed in manifest.sha256 but missing from the package.")
        actual = hashlib.sha256(files[name]).hexdigest()
        _require(actual == digest, f"{name} does not match its checksum.")

    content_format = manifest["document"]["contentFormat"]
    declared = {role: name for role, name in manifest.get("files", {}).items() if name is not None}
    for role, name in declared.items():
        _require(name in files, f"manifest.files.{role} names {name}, which is not in the package.")
    package = ReleasePackage(
        manifest=manifest,
        files=files,
        sha256=hashlib.sha256(data).hexdigest(),
        extras=sorted(set(files) - {MANIFEST} - set(declared.values())),
    )

    if content_format == "xml":
        _require(package.file("content") is not None, "An XML package must contain content.xml.")
        _require(package.file("nodes") is not None, "An XML package must contain nodes.json.")
    else:
        _require(package.file("rendition") is not None, "A PDF-only package must contain rendition.pdf.")
        _require(package.file("content") is None and KNOWN_FILES["content"] not in files, "A PDF-only package cannot contain content.xml.")
    pdf = package.file("rendition")
    if pdf is not None:
        _require(pdf.startswith(b"%PDF-"), "rendition.pdf is not a PDF file.")

    if package.file("nodes") is not None:
        package.nodes = _json_file(files, declared["nodes"])
        _check_identity(package.nodes, "nodes.json", package.doc_id, "revision", package.number)
        _require(isinstance(package.nodes.get("chapters"), list), "nodes.json has no chapters list.")
    if package.file("changes") is not None:
        package.changes = _json_file(files, declared["changes"])
        _check_identity(package.changes, "changes.json", package.doc_id, "toRevision", package.number)
        previous = manifest.get("previousRevision")
        if previous is not None:
            _require(
                package.changes.get("fromRevision") == previous["number"],
                "changes.json fromRevision does not match manifest.previousRevision.",
            )
    return package


def _check_identity(value: dict, name: str, doc_id: str, revision_key: str, number: int) -> None:
    if "format" in value:
        _require(value["format"] == FORMAT, f"{name} format must be {FORMAT!r}.")
    _require(value.get("docId") == doc_id, f"{name} is for {value.get('docId')!r}, not {doc_id!r}.")
    _require(value.get(revision_key) == number, f"{name} {revision_key} {value.get(revision_key)!r} does not match revision {number}.")


def compliance_and_ssi(nodes: dict) -> tuple[list[str], list[str]]:
    """All compliance tags used in nodes.json, and the topic IDs marked SSI."""
    tags: set[str] = set()
    ssi: list[str] = []

    def visit(node: dict) -> None:
        for tag in node.get("compliance") or []:
            if isinstance(tag, str):
                tags.add(tag)
        if node.get("ssi") is True and isinstance(node.get("nodeId"), str):
            ssi.append(node["nodeId"])
        for key in ("chapters", "sections", "topics", "blocks"):
            for child in node.get(key) or []:
                if isinstance(child, dict):
                    visit(child)

    visit(nodes)
    return sorted(tags), ssi
