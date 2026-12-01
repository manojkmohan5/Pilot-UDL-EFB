"""Find a node by its permanent id inside a revision, and classify how a block fared between
two revisions. Used by deep links (WS4), cross-references (WS2) and comments (WS3)."""
from __future__ import annotations

from dataclasses import dataclass

from .models import Block, Node, Revision


@dataclass
class Resolved:
    kind: str  # chapter | section | topic | para | ... | check
    node_id: str
    number: str  # of the node itself, or of the containing topic for a block
    title: str
    topic: Node | None
    node: Node | None = None
    block: Block | None = None

    @property
    def pdf_page(self) -> int | None:
        if self.node is not None and self.node.pdf_page:
            return self.node.pdf_page
        return self.topic.pdf_page if self.topic is not None else None


def resolve_node(revision: Revision, node_id: str) -> Resolved | None:
    node = Node.objects.filter(revision=revision, node_id=node_id).first()
    if node is not None:
        if node.kind == Node.Kind.TOPIC:
            topic = node
        else:  # the first topic after it in document order is its first descendant topic
            topic = Node.objects.filter(revision=revision, kind=Node.Kind.TOPIC, position__gt=node.position).order_by("position").first()
        return Resolved(node.kind, node.node_id, node.number, node.title, topic, node=node)
    block = Block.objects.filter(revision=revision, block_id=node_id).select_related("topic").first()
    kind = block.kind if block else None
    if block is None:  # a checklist item carries its own id inside the checklist block
        block = (
            Block.objects.filter(revision=revision, kind=Block.Kind.CHECKLIST, content__checks__contains=[{"id": node_id}])
            .select_related("topic")
            .first()
        )
        kind = "check" if block else None
    if block is None:
        return None
    return Resolved(kind, node_id, block.topic.number, block.topic.title, block.topic, block=block)


def _parent(node: Node) -> str | None:
    return node.parent.node_id if node.parent_id else None


def _place(topic: Node) -> tuple[str, str | None]:
    return topic.node_id, _parent(topic)


def _content(node: Node) -> tuple:
    """What makes a node modified: its title, its SSI marking, and its blocks in order (a topic)."""
    return node.title, node.ssi, list(node.blocks.order_by("position").values_list("block_id", "canon_hash"))


def _check(block: Block, check_id: str) -> tuple[str, str]:
    check = next(c for c in block.content["checks"] if c["id"] == check_id)
    return check.get("challenge", ""), check.get("response", "")


def classify_anchor(node_id: str, rev_a: Revision, rev_b: Revision) -> str:
    """What a pilot's annotation anchored on `node_id` (a block, a topic or other node, or a
    checklist item) should do when rev_a is replaced by rev_b: 'unchanged' carries forward
    silently, 'changed' is flagged for review, 'moved' follows its node, 'removed' goes to an
    orphan list, 'not found' means the id is not in rev_a. The rules are the change record's:
    content counts before place, and a node moves when its parent changes."""
    a = Block.objects.filter(revision=rev_a, block_id=node_id).select_related("topic__parent").first()
    if a is not None:
        b = Block.objects.filter(revision=rev_b, block_id=node_id).select_related("topic__parent").first()
        if b is None:
            return "removed"
        if a.canon_hash != b.canon_hash:
            return "changed"
        return "moved" if _place(a.topic) != _place(b.topic) else "unchanged"
    found_a = resolve_node(rev_a, node_id)
    if found_a is None:
        return "not found"
    found_b = resolve_node(rev_b, node_id)
    if found_b is None or found_b.kind != found_a.kind:
        return "removed"
    if found_a.kind == "check":
        if _check(found_a.block, node_id) != _check(found_b.block, node_id):
            return "changed"
        return "moved" if _place(found_a.topic) != _place(found_b.topic) else "unchanged"
    if _content(found_a.node) != _content(found_b.node):
        return "changed"
    return "moved" if _parent(found_a.node) != _parent(found_b.node) else "unchanged"
