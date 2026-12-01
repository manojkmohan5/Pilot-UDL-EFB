"""Install a verified release package into the existing document store.

XML packages go through the existing pipeline (``documents.ingestion.ingest_xml``:
XSD validation, permanent node IDs, anchors); PDF-only packages go through
``documents.pdf_only.ingest_pdf_only``. Both then appear in the library,
revision, reader, search, comparison and offline endpoints with no change to
those endpoints.

Installation is all-or-nothing: database writes run in one transaction and
files are written to a staging folder that is renamed into place only after
the transaction has committed; any failure removes the staging folder and
rolls the database back. Installing the same package again is a no-op.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
import hashlib
import json
from pathlib import Path
import shutil
import time
import uuid

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from documents.ingestion import ingest_xml
from documents.models import DocumentVersion
from documents.pdf_only import ingest_pdf_only
from documents.xml_validation import PROJECT_ROOT
from udl_integration.models import ReleasedPackage
from udl_integration.package import PackageError, ReleasePackage, compliance_and_ssi, open_package

STORE_KEY = "udl"


def _move(rename, attempts: int = 10, wait: float = 0.3):
    """Run ``rename`` (a rename into place). On Windows a virus scanner or the search indexer can
    hold a file that was just written for a moment, and the rename fails with PermissionError;
    wait and try again (about 3 seconds in all) before giving up."""
    for attempt in range(1, attempts + 1):
        try:
            return rename()
        except PermissionError:
            if attempt == attempts:
                raise
            time.sleep(wait)


class InstallError(Exception):
    """Installation failed; nothing was changed."""


@dataclass
class InstallResult:
    version: DocumentVersion
    package: ReleasedPackage
    already_installed: bool


@dataclass(frozen=True)
class Expected:
    """What the portal said the package is (from the package list or an event)."""

    doc_id: str | None = None
    revision_number: int | None = None
    revision_id: int | None = None


def store_root() -> Path:
    root = Path(settings.UDL_STORE_DIR).resolve()
    try:
        root.relative_to(PROJECT_ROOT)
    except ValueError:
        raise InstallError("UDL_STORE_DIR must be inside the project folder.") from None
    return root


def pdf_root() -> Path:
    """The single flat folder installed PDFs are kept in (the reader serves it)."""
    return store_root() / "pdf"


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _check_expected(package: ReleasePackage, expected: Expected | None) -> None:
    if expected is None:
        return
    if expected.doc_id is not None and expected.doc_id != package.doc_id:
        raise InstallError(f"Package is for {package.doc_id}, but the portal listed {expected.doc_id}.")
    if expected.revision_number is not None and expected.revision_number != package.number:
        raise InstallError(
            f"Package is revision {package.number}, but the portal listed revision {expected.revision_number}."
        )


def _udl_metadata(package: ReleasePackage, revision_id: int | None, source: str) -> dict:
    tags, ssi = compliance_and_ssi(package.nodes or {})
    revision = package.revision
    document = package.document
    return {
        "format": package.manifest["format"],
        "revisionId": revision_id,
        "label": revision["label"],
        "number": revision["number"],
        "effectiveDate": revision["effectiveDate"],
        "revisionDate": revision.get("revisionDate"),
        "publishedAt": revision.get("publishedAt"),
        "stateAtExport": revision.get("state"),
        "contentVersion": revision.get("contentVersion"),
        "changeSummary": revision.get("changeSummary"),
        "classification": revision.get("classification"),
        "compliance": revision.get("compliance") if isinstance(revision.get("compliance"), list) else tags,
        "complianceTagsUsed": tags,
        "ssiTopics": ssi,
        "applicability": document.get("applicability"),
        "ownerDepartment": document.get("ownerDepartment"),
        "docType": document.get("docType"),
        "contentFormat": document["contentFormat"],
        "download": document.get("download"),
        "previousRevision": package.manifest.get("previousRevision"),
        "counts": package.manifest.get("counts"),
        "source": package.manifest.get("source"),
        "outline": package.manifest.get("outline"),
        "packageSha256": package.sha256,
        "contentSha256": _sha(package.file("content")) if package.file("content") else None,
        "nodesSha256": _sha(package.file("nodes")) if package.file("nodes") else None,
        "renditionSha256": _sha(package.file("rendition")) if package.file("rendition") else None,
        "delivery": source,
        "installedAt": timezone.now().isoformat(),
    }


def _relative(path: Path) -> str:
    return path.resolve().relative_to(PROJECT_ROOT).as_posix()


def install_bytes(
    data: bytes,
    *,
    expected: Expected | None = None,
    source: str = ReleasedPackage.Source.API,
) -> InstallResult:
    try:
        package = open_package(
            data,
            max_bytes=settings.UDL_MAX_PACKAGE_BYTES,
            max_uncompressed=settings.UDL_MAX_UNCOMPRESSED_BYTES,
        )
    except PackageError as error:
        raise InstallError(str(error)) from None
    _check_expected(package, expected)
    return install_package(package, revision_id=expected.revision_id if expected else None, source=source)


def install_package(
    package: ReleasePackage,
    *,
    revision_id: int | None = None,
    source: str = ReleasedPackage.Source.API,
) -> InstallResult:
    root = store_root()
    final_dir = root / "packages" / package.doc_id / f"{package.number:04d}-{package.sha256[:12]}"
    staging = root / "staging" / uuid.uuid4().hex
    staged_pdf: Path | None = None
    moved_pdf: Path | None = None
    try:
        with transaction.atomic():
            existing = (
                DocumentVersion.objects.select_for_update()
                .filter(document_id=package.doc_id, revision=package.number)
                .first()
            )
            prior = (existing.metadata or {}).get(STORE_KEY) if existing else None
            if prior and prior.get("packageSha256") == package.sha256:
                record = _record(package, existing, revision_id, source, already=True)
                return InstallResult(existing, record, already_installed=True)
            if prior and package.file("content") and prior.get("contentSha256") not in (None, _sha(package.file("content"))):
                raise InstallError(
                    f"{package.doc_id} revision {package.number} is already installed with different content; "
                    "a revision's text never changes once released."
                )
            if prior and _same_content(prior, package, existing):
                return _install_markings_only(package, existing, prior, revision_id, source, root, final_dir, staging)
            _check_order(package, existing)

            staging.mkdir(parents=True)
            for name, content in package.files.items():
                (staging / name).write_bytes(content)

            pdf = package.file("rendition")
            pdf_name = f"{package.doc_id}_{package.number:04d}_{package.sha256[:12]}.pdf"
            if pdf is not None:
                pdf_root().mkdir(parents=True, exist_ok=True)
                staged_pdf = pdf_root() / f".{pdf_name}.{uuid.uuid4().hex}.part"
                staged_pdf.write_bytes(pdf)

            if package.content_format == "xml":
                version = _install_xml(package, staging, replace=existing is not None)
            else:
                version = _install_pdf_only(package, staged_pdf, replace=existing is not None)

            metadata = dict(version.metadata or {})
            metadata.pop("pdf", None)
            if pdf is not None:
                metadata["pdf"] = _relative(pdf_root() / pdf_name)
            metadata["label"] = package.revision["label"]
            metadata["applicability"] = package.document.get("applicability", metadata.get("applicability"))
            metadata[STORE_KEY] = {**_udl_metadata(package, revision_id, source), "files": _relative(final_dir)}
            version.metadata = metadata
            version.effective_date = package.effective_date
            if package.revision.get("revisionDate"):
                version.revision_date = date.fromisoformat(package.revision["revisionDate"])
            version.save(update_fields=("metadata", "effective_date", "revision_date"))
            record = _record(package, version, revision_id, source, already=False)

            # Files go into place last; a failure here still rolls back the database.
            final_dir.parent.mkdir(parents=True, exist_ok=True)
            if final_dir.exists():
                shutil.rmtree(final_dir)
            _move(lambda: staging.rename(final_dir))
            if staged_pdf is not None:
                moved_pdf = pdf_root() / pdf_name
                _move(lambda: staged_pdf.replace(moved_pdf))
                staged_pdf = None
    except InstallError:
        _cleanup(staging, staged_pdf, final_dir if final_dir.exists() and not _committed(package) else None, moved_pdf)
        raise
    except Exception as error:  # roll back files on any unexpected failure too
        _cleanup(staging, staged_pdf, final_dir if final_dir.exists() and not _committed(package) else None, moved_pdf)
        raise InstallError(f"Installation failed and was rolled back: {error}") from error
    return InstallResult(version, record, already_installed=False)


def _same_content(prior: dict, package: ReleasePackage, existing: DocumentVersion) -> bool:
    """True when only markings differ: same text, same PDF, same effective date."""
    content = package.file("content")
    rendition = package.file("rendition")
    if "renditionSha256" not in prior:
        return False  # installed before PDF checksums were kept: reinstall to be sure
    return (
        prior.get("contentSha256") == (_sha(content) if content else None)
        and prior.get("renditionSha256") == (_sha(rendition) if rendition else None)
        and existing.effective_date == package.effective_date
        and package.content_format == prior.get("contentFormat")
    )


def _install_markings_only(package, existing, prior, revision_id, source, root, final_dir, staging) -> "InstallResult":
    """A re-released revision whose text and PDF are unchanged: update metadata, keep content rows.

    Runs inside the caller's transaction; the new package folder is moved into
    place last and the old folder kept until the transaction commits.
    """
    staging.mkdir(parents=True)
    for name, content in package.files.items():
        (staging / name).write_bytes(content)
    metadata = dict(existing.metadata or {})
    udl = {**_udl_metadata(package, revision_id or prior.get("revisionId"), source), "files": _relative(final_dir)}
    udl["installedAt"] = prior.get("installedAt") or udl["installedAt"]
    udl["markingsRefreshedAt"] = timezone.now().isoformat()
    metadata[STORE_KEY] = udl
    metadata["label"] = package.revision["label"]
    existing.metadata = metadata
    existing.save(update_fields=("metadata",))
    record = _record(package, existing, revision_id, source, already=True)
    final_dir.parent.mkdir(parents=True, exist_ok=True)
    if final_dir.exists():
        shutil.rmtree(final_dir)
    _move(lambda: staging.rename(final_dir))
    old_folder = prior.get("files")
    if old_folder and old_folder != udl["files"]:
        old_path = (PROJECT_ROOT / old_folder).resolve()
        if root in old_path.parents:
            transaction.on_commit(lambda: shutil.rmtree(old_path, ignore_errors=True))
    return InstallResult(existing, record, already_installed=False)


def _committed(package: ReleasePackage) -> bool:
    version = DocumentVersion.objects.filter(document_id=package.doc_id, revision=package.number).first()
    return bool(version and (version.metadata or {}).get(STORE_KEY, {}).get("packageSha256") == package.sha256)


def _cleanup(staging: Path, staged_pdf: Path | None, final_dir: Path | None, moved_pdf: Path | None) -> None:
    shutil.rmtree(staging, ignore_errors=True)
    if staged_pdf is not None:
        staged_pdf.unlink(missing_ok=True)
    if final_dir is not None:
        shutil.rmtree(final_dir, ignore_errors=True)
    if moved_pdf is not None and final_dir is not None:
        moved_pdf.unlink(missing_ok=True)


def _check_order(package: ReleasePackage, existing: DocumentVersion | None) -> None:
    """Revisions are ordered by number; effective dates rise with them (spec 17)."""
    if existing is not None:
        return
    later = (
        DocumentVersion.objects.filter(document_id=package.doc_id, revision__gt=package.number)
        .order_by("revision")
        .first()
    )
    if later is not None and later.effective_date < package.effective_date:
        raise InstallError(
            f"{package.doc_id} revision {package.number} takes effect after the installed "
            f"revision {later.revision}; effective dates must rise with revision numbers."
        )


def _install_xml(package: ReleasePackage, staging: Path, *, replace: bool) -> DocumentVersion:
    content_path = staging / package.manifest["files"]["content"]
    result = ingest_xml(content_path, replace=replace)
    if not result.success:
        details = "; ".join(issue.get("message", "") for issue in (result.errors or [])[:3])
        raise InstallError(f"content.xml was refused: {result.message}{' ' + details if details else ''}")
    if result.document_id != package.doc_id or result.revision != package.number:
        raise InstallError(
            f"content.xml is {result.document_id} revision {result.revision}, "
            f"but the manifest says {package.doc_id} revision {package.number}."
        )
    version = DocumentVersion.objects.get(document_id=package.doc_id, revision=package.number)
    if version.effective_date != package.effective_date:
        # Spec 3 and 9: the approver chooses the effective date when publishing, and
        # content.xml is stored unchanged, so its <effectiveDate> can differ. The
        # manifest's date is authoritative; the caller saves it on the version. The
        # file's own date is kept for reference.
        metadata = dict(version.metadata or {})
        metadata["xmlEffectiveDate"] = version.effective_date.isoformat()
        metadata["effectiveDate"] = package.effective_date.isoformat()
        version.metadata = metadata
    return version


def _install_pdf_only(package: ReleasePackage, staged_pdf: Path | None, *, replace: bool) -> DocumentVersion:
    if staged_pdf is None:
        raise InstallError("A PDF-only package must contain rendition.pdf.")
    result = ingest_pdf_only(
        staged_pdf,
        document_id=package.doc_id,
        revision=package.number,
        revision_date=package.revision.get("revisionDate") or package.revision["effectiveDate"],
        change_summary=package.revision.get("changeSummary"),
        replace=replace,
    )
    if not result.success:
        raise InstallError(f"rendition.pdf could not be read: {result.message}")
    version = DocumentVersion.objects.select_related("document").get(document_id=package.doc_id, revision=package.number)
    document = version.document
    document.title = package.document["title"]
    document.save(update_fields=("title",))
    version.metadata = {**version.metadata, "title": package.document["title"], "effectiveDate": package.revision["effectiveDate"]}
    return version


def _record(
    package: ReleasePackage,
    version: DocumentVersion,
    revision_id: int | None,
    source: str,
    *,
    already: bool,
) -> ReleasedPackage:
    record = None
    if revision_id is not None:
        record = ReleasedPackage.objects.filter(revision_id=revision_id).first()
    if record is None:
        record = ReleasedPackage.objects.filter(doc_id=package.doc_id, revision_number=package.number).first()
    if record is None:
        record = ReleasedPackage(doc_id=package.doc_id, revision_number=package.number, source=source)
    if revision_id is not None and record.revision_id is None:
        record.revision_id = revision_id
    record.title = package.document["title"]
    record.label = package.revision["label"]
    record.effective_date = package.effective_date
    record.download = package.document.get("download") or record.download
    record.status = ReleasedPackage.Status.INSTALLED
    record.package_sha256 = package.sha256
    record.version = version
    record.last_error = ""
    if not already or record.installed_at is None:
        record.installed_at = timezone.now()
    record.updated_at = timezone.now()
    record.save()
    return record


def read_installed_json(version: DocumentVersion, name: str) -> dict | None:
    """nodes.json or changes.json of an installed revision, or None."""
    info = (version.metadata or {}).get(STORE_KEY) or {}
    folder = info.get("files")
    if not folder or name not in {"nodes.json", "changes.json", "manifest.json"}:
        return None
    path = (PROJECT_ROOT / folder / name).resolve()
    if store_root() not in path.parents or not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))
