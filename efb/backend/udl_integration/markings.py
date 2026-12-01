"""Marking-only updates of installed revisions (spec 8: ``contentVersion``).

The admin portal changes ``contentVersion`` only for markings made there,
such as SSI, never for text, and a marking change does not release a new
package. ``GET /api/public/documents/`` reports ``contentVersion`` for each
document's in-force and upcoming revisions; when it differs from what was
installed, this module fetches the revision's manifest
(``GET /api/public/revisions/{id}/``) and tree (``.../tree/``), checks that
the tree names exactly the node IDs already installed, and updates the
stored markings in one transaction. Content rows, node IDs and annotations
are not touched.

If the refresh fails the old markings stay in place, flagged as stale with
the version the portal reported, and the next cycle tries again.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
from pathlib import Path
import tempfile

from django.db import transaction
from django.utils import timezone

from documents.models import ContentAnchor, DocumentNode, DocumentVersion
from documents.xml_validation import PROJECT_ROOT
from udl_integration.client import UdlClient, UdlError
from udl_integration.installer import STORE_KEY, store_root
from udl_integration.package import FORMAT, compliance_and_ssi

logger = logging.getLogger(__name__)


class MarkingError(Exception):
    pass


def _revisions_of(document: dict) -> list[dict]:
    revisions = []
    if isinstance(document.get("inForce"), dict):
        revisions.append(document["inForce"])
    for item in document.get("upcoming") or []:
        if isinstance(item, dict):
            revisions.append(item)
    return revisions


def stale_markings(version: DocumentVersion) -> dict | None:
    """The stale-marking flag of a revision, or None when its markings are current."""
    udl = (version.metadata or {}).get(STORE_KEY) or {}
    flag = udl.get("markingsStale")
    return flag if isinstance(flag, dict) else None


def _tree_ids(tree: dict) -> tuple[set[str], set[str]]:
    structure, blocks = set(), set()
    for chapter in tree.get("chapters") or []:
        structure.add(chapter.get("nodeId"))
        for section in chapter.get("sections") or []:
            structure.add(section.get("nodeId"))
            for topic in section.get("topics") or []:
                structure.add(topic.get("nodeId"))
                for block in topic.get("blocks") or []:
                    blocks.add(block.get("nodeId"))
    return structure, blocks


def _check_tree(version: DocumentVersion, tree: dict) -> None:
    if not isinstance(tree, dict):
        raise MarkingError("The tree is not a JSON object.")
    if tree.get("format", FORMAT) != FORMAT or tree.get("docId") != version.document_id or tree.get("revision") != version.revision:
        raise MarkingError(
            f"The tree is for {tree.get('docId')!r} revision {tree.get('revision')!r}, "
            f"not {version.document_id} revision {version.revision}."
        )
    if not isinstance(tree.get("chapters"), list):
        raise MarkingError("The tree has no chapters list.")
    structure, blocks = _tree_ids(tree)
    installed_structure = set(DocumentNode.objects.filter(version=version).values_list("node_id", flat=True))
    installed_blocks = set(
        ContentAnchor.objects.filter(version=version)
        .exclude(anchor_type=ContentAnchor.AnchorType.CHECK)
        .values_list("anchor_id", flat=True)
    )
    # Every installed block must be in the tree. The tree may list a block kind the
    # local ingestion skipped, so extra tree blocks are allowed; a missing one is not.
    if structure != installed_structure or not installed_blocks <= blocks:
        raise MarkingError(
            "The tree's node IDs differ from the installed revision; a marking update never changes "
            "content, so nothing was changed."
        )


def _check_manifest(version: DocumentVersion, manifest: dict) -> dict:
    if not isinstance(manifest, dict):
        raise MarkingError("The revision manifest is not a JSON object.")
    document, revision = manifest.get("document") or {}, manifest.get("revision") or {}
    if document.get("docId") != version.document_id or revision.get("number") != version.revision:
        raise MarkingError("The revision manifest names a different document or revision.")
    if not isinstance(revision.get("contentVersion"), int):
        raise MarkingError("The revision manifest has no contentVersion.")
    return revision


def _write_nodes_file(version: DocumentVersion, tree: dict) -> None:
    folder = ((version.metadata or {}).get(STORE_KEY) or {}).get("files")
    if not folder:
        return
    target = (PROJECT_ROOT / folder / "nodes.json").resolve()
    if store_root() not in target.parents or not target.parent.is_dir():
        return
    handle, temp = tempfile.mkstemp(dir=target.parent, prefix=".nodes.", suffix=".part")
    with os.fdopen(handle, "w", encoding="utf-8") as stream:
        json.dump(tree, stream)
    os.replace(temp, target)


def _mark_stale(version_pk: int, content_version, message: str) -> None:
    with transaction.atomic():
        version = DocumentVersion.objects.select_for_update().get(pk=version_pk)
        metadata = dict(version.metadata or {})
        udl = dict(metadata.get(STORE_KEY) or {})
        udl["markingsStale"] = {
            "portalContentVersion": content_version,
            "since": (udl.get("markingsStale") or {}).get("since") or timezone.now().isoformat(),
            "error": message[:500],
        }
        metadata[STORE_KEY] = udl
        version.metadata = metadata
        version.save(update_fields=("metadata",))


def refresh_version(client: UdlClient, version: DocumentVersion, revision_id: int) -> bool:
    """Fetch and apply the portal's current markings for one installed revision."""
    udl = (version.metadata or {}).get(STORE_KEY) or {}
    manifest_revision = _check_manifest(version, client.revision(revision_id))
    tree = None
    if udl.get("contentFormat", "xml") == "xml":
        tree = client.tree(revision_id)
        _check_tree(version, tree)
    with transaction.atomic():
        locked = DocumentVersion.objects.select_for_update().get(pk=version.pk)
        metadata = dict(locked.metadata or {})
        current = dict(metadata.get(STORE_KEY) or {})
        if current.get("contentVersion") == manifest_revision["contentVersion"] and not current.get("markingsStale"):
            return False
        current["contentVersion"] = manifest_revision["contentVersion"]
        if isinstance(manifest_revision.get("compliance"), list):
            current["compliance"] = manifest_revision["compliance"]
        if "classification" in manifest_revision:
            current["classification"] = manifest_revision.get("classification")
        if tree is not None:
            tags, ssi = compliance_and_ssi(tree)
            current["ssiTopics"] = ssi
            current["complianceTagsUsed"] = tags
            current["nodesSha256"] = hashlib.sha256(json.dumps(tree).encode("utf-8")).hexdigest()
        current["revisionId"] = current.get("revisionId") or revision_id
        current["markingsRefreshedAt"] = timezone.now().isoformat()
        current.pop("markingsStale", None)
        metadata[STORE_KEY] = current
        locked.metadata = metadata
        locked.save(update_fields=("metadata",))
        if tree is not None:
            transaction.on_commit(lambda: _write_nodes_file(locked, tree))
    return True


def refresh_markings(client: UdlClient, documents: list | None, report) -> None:
    """Refresh every installed revision whose contentVersion the portal reports as changed."""
    for document in documents or []:
        if not isinstance(document, dict) or not isinstance(document.get("docId"), str):
            continue
        for entry in _revisions_of(document):
            revision_id, number, portal_cv = entry.get("id"), entry.get("number"), entry.get("contentVersion")
            if not isinstance(revision_id, int) or not isinstance(number, int) or not isinstance(portal_cv, int):
                continue
            version = DocumentVersion.objects.filter(document_id=document["docId"], revision=number).first()
            udl = ((version.metadata or {}).get(STORE_KEY) if version else None) or {}
            if not udl:
                continue  # not installed from the portal (or not installed at all)
            if udl.get("revisionId") not in (None, revision_id):
                report.errors.append(
                    f"Markings for {document['docId']} revision {number}: the portal's id {revision_id} "
                    f"does not match the installed id {udl.get('revisionId')}."
                )
                continue
            if udl.get("contentVersion") == portal_cv and not udl.get("markingsStale"):
                continue
            try:
                if refresh_version(client, version, revision_id):
                    report.markings_refreshed.append(revision_id)
            except (UdlError, MarkingError) as error:
                _mark_stale(version.pk, portal_cv, str(error))
                report.errors.append(f"Markings for {document['docId']} revision {number}: {error}")
                logger.warning("UDL marking refresh failed for %s %s: %s", document["docId"], number, error)
