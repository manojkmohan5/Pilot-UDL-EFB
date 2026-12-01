from core import pdfmap


def test_outline_that_mirrors_the_xml_maps_one_to_one():
    labels = [("c1", "01 Intro"), ("s1", "01.10 General"), ("t1", "01.10.1 Topic")]
    outline = [{"level": 1, "title": "01 Intro", "page": 2}, {"level": 2, "title": "01.10 General", "page": 2}, {"level": 3, "title": "01.10.1 Topic", "page": 3}]
    assert pdfmap.page_map(labels, outline) == ({"c1": 2, "s1": 2, "t1": 3}, [])


def test_mismatched_outline_falls_back_to_label_lookup_and_reports_gaps():
    labels = [("t1", "01.10.1 Topic"), ("t2", "01.10.2 Missing")]
    outline = [{"level": 1, "title": "Cover", "page": 1}, {"level": 3, "title": "01.10.1 Topic", "page": 3}]
    assert pdfmap.page_map(labels, outline) == ({"t1": 3}, ["t2"])


def test_inspect_reads_a_client_pdf(data_dir):
    info = pdfmap.inspect((data_dir / "pdf-only" / "Bulletin_26-01.pdf").read_bytes())
    assert info.page_count == 5
    assert [o["title"] for o in info.outline][:2] == ["Section 1", "Section 2"]
    assert "Bulletin 26-01" in info.title
    assert "Effective 2026-09-01" in info.first_page_text
