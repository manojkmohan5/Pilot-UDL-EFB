import pytest

from core.models import Revision
from core.tree import build_tree

pytestmark = pytest.mark.django_db


def test_tree_mirrors_the_revision_counts(sample_set):
    rev = Revision.objects.get(document__doc_id="FM-S100", number=2)
    chapters = build_tree(rev)
    sections = [s for c in chapters for s in c["sections"]]
    topics = [t for s in sections for t in s["topics"]]
    assert (len(chapters), len(sections), len(topics)) == (rev.counts["chapters"], rev.counts["sections"], rev.counts["topics"])
    assert sum(t["blocks"] for t in topics) == rev.counts["blocks"]
    assert chapters[0]["number"] == "01" and chapters[0]["sections"][0]["topics"][0]["node_id"] == "fm100-t1193"
    assert all(t["pdf_page"] for t in topics)
