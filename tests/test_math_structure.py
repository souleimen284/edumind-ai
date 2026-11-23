"""Phase 3: structured math blocks (banner, markers, reading order, weakest status, linkage)."""

import json
from pathlib import Path

import pymupdf as fitz
import pytest

from edumind.math import structure_cli
from edumind.math.models import ExtractionError, ItemStatus, MathItem, PageExtraction, PageStatus
from edumind.math.native_extractor import NativeExtractor
from edumind.math.structure import (
    Banner,
    Line,
    build_structure,
    _resolve_banners,
    is_two_column,
    parse_banner,
    read_lines,
    write_jsonl,
)

PDF = Path(__file__).resolve().parents[1] / "data" / "sample_courses" / "math_bac technique_book.pdf"
needs_pdf = pytest.mark.skipif(not PDF.exists(), reason="sample PDF not available")


def make_book(path: Path, pages: list[dict]) -> Path:
    """Each page: banner=(number, title, section), printed=int, body=[(x, y, text, bold)]."""
    doc = fitz.open()
    for spec in pages:
        page = doc.new_page(width=567, height=769)
        if spec.get("banner"):
            number, title, section = spec["banner"]
            page.insert_text((60, 45), str(number), fontsize=12, fontname="hebo")
            page.insert_text((80, 45), title, fontsize=12, fontname="helv")
            page.insert_text((360, 45), section, fontsize=12, fontname="helv")
        page.insert_text((278, 720), str(spec["printed"]), fontsize=10, fontname="helv")
        for x, y, text, bold in spec["body"]:
            page.insert_text((x, y), text, fontsize=12, fontname="hebo" if bold else "helv")
    doc.save(path)
    doc.close()
    return path


def extraction(number, items=(), status=PageStatus.NEEDS_VISION):
    return PageExtraction(number, "b.pdf", "native", status, "", "", list(items))


def item(status, bbox, reasons=(), text="x"):
    return MathItem(1, "formula", text, None, "native", status, tuple(reasons), bbox)


@pytest.fixture
def book(tmp_path):
    return make_book(
        tmp_path / "b.pdf",
        [
            {
                "banner": (2, "Dérivabilité", "Cours"),
                "printed": 44,
                "body": [
                    (95, 100, "Définition", True),
                    (95, 120, "Soit f une fonction dérivable sur I.", False),
                    (95, 140, "f(x) = x2 + 1", False),
                    (95, 200, "Théorème", True),
                    (95, 220, "Si f est dérivable alors f est continue.", False),
                    (67, 300, "Activité 2", True),
                    (95, 320, "Calculer f'(x).", False),
                ],
            },
            {
                "banner": (2, "Dérivabilité", "Cours"),
                "printed": 45,
                "body": [(95, 100, "suite de la question.", False), (95, 150, "Exemple", True), (95, 170, "f(x) = 3x.", False)],
            },
            {
                "banner": (3, "Intégrales", "Exercices et Problèmes"),
                "printed": 46,
                "body": [(60, 100, "1", True), (95, 100, "Calculer l'aire.", False), (60, 200, "2", True), (95, 200, "Montrer que.", False)],
            },
        ],
    )


def test_banner_is_read_from_geometry(book):
    with fitz.open(book) as doc:
        banner = parse_banner(read_lines(doc[0], 1))
        last = parse_banner(read_lines(doc[2], 3))
    assert banner == Banner(2, "Dérivabilité", "cours", 44)
    assert last == Banner(3, "Intégrales", "exercices", 46)


def test_markers_split_blocks_and_carry_chapter_metadata(book):
    blocks = build_structure(book, [extraction(1), extraction(2), extraction(3)])
    kinds = [(b.block_type, b.label) for b in blocks]
    assert kinds == [
        ("definition", "Définition"),
        ("theorem", "Théorème"),
        ("activity", "Activité 2"),
        ("example", "Exemple"),
        ("exercise", "1"),
        ("exercise", "2"),
    ]
    first = blocks[0]
    assert (first.chapter_number, first.chapter_title, first.section, first.pages) == (2, "Dérivabilité", "cours", [1])
    assert first.printed_pages == [44]
    assert "Soit f une fonction dérivable sur I." in first.text and "Si f est dérivable" not in first.text
    assert blocks[4].number == 1 and blocks[4].section == "exercices" and blocks[4].chapter_number == 3


def test_block_continues_across_pages_in_the_same_chapter_and_section(book):
    blocks = build_structure(book, [extraction(1), extraction(2), extraction(3)])
    activity = next(b for b in blocks if b.block_type == "activity")
    assert activity.pages == [1, 2] and activity.printed_pages == [44, 45]
    assert "suite de la question." in activity.text and "Calculer f'(x)." in activity.text


def test_exercise_numbers_only_count_in_exercise_sections(tmp_path):
    pdf = make_book(
        tmp_path / "c.pdf",
        [{"banner": (1, "Limites", "Cours"), "printed": 5, "body": [(60, 100, "1", True), (95, 100, "texte", False)]}],
    )
    blocks = build_structure(pdf, [extraction(1)])
    assert [b.block_type for b in blocks] == ["text"]


def test_status_is_the_weakest_item_and_no_math_when_empty(book):
    # block 0 "Définition" sits at y 100-140; block 1 "Théorème" at y 200-220
    items = [
        item(ItemStatus.RELIABLE, (95, 132, 160, 144)),
        item(ItemStatus.REQUIRES_VISION, (95, 134, 120, 146), ["private_math_font:MT-Extra"]),
        item(ItemStatus.RELIABLE, (95, 212, 300, 224)),
    ]
    blocks = build_structure(book, [extraction(1, items), extraction(2), extraction(3)])
    definition, theorem, activity = blocks[0], blocks[1], blocks[2]
    assert definition.status == "requires_vision"
    assert definition.status_counts == {"reliable": 1, "uncertain": 0, "requires_vision": 1}
    assert "private_math_font:MT-Extra" in definition.reasons
    assert theorem.status == "reliable" and theorem.reasons == []
    assert activity.status == "no_math"


def test_one_bad_item_makes_the_block_not_reliable_even_if_others_are_fine(book):
    items = [item(ItemStatus.RELIABLE, (95, 112, 300, 124), text="ok")] * 5 + [
        item(ItemStatus.UNCERTAIN, (95, 132, 200, 144), ["adjacent_uncertain"])
    ]
    block = build_structure(book, [extraction(1, items), extraction(2), extraction(3)])[0]
    assert block.status == "uncertain" and block.status_counts["reliable"] == 5


def test_vision_pages_are_never_reported_reliable(book):
    items = [item(ItemStatus.RELIABLE, (95, 132, 160, 144))]
    block = build_structure(book, [extraction(1, items, PageStatus.VISION_OK), extraction(2), extraction(3)])[0]
    assert block.status == "uncertain" and "vision_unvalidated" in block.reasons


def test_items_without_a_position_never_make_a_block_reliable_by_accident(book):
    unlocated = MathItem(1, "formula", "x", None, "vision", ItemStatus.REQUIRES_VISION, ("a",), None)
    blocks = build_structure(book, [extraction(1, [unlocated]), extraction(2), extraction(3)])
    assert all(not b.items for b in blocks)  # nothing is silently attached to the wrong block


def test_practice_blocks_link_to_nearby_concepts_of_the_same_chapter_only(book):
    blocks = build_structure(book, [extraction(1), extraction(2), extraction(3)])
    by_type = {b.block_type: b for b in blocks if b.block_type in ("definition", "theorem", "activity", "example")}
    related = by_type["activity"].related_block_ids
    assert by_type["definition"].block_id in related and by_type["theorem"].block_id in related
    exercises = [b for b in blocks if b.block_type == "exercise"]
    assert all(b.related_block_ids == [] for b in exercises)  # chapter 3 has no concept block
    assert by_type["definition"].related_block_ids == []  # concepts are not linked to themselves


def test_context_windows_are_bounded_and_stay_in_the_chapter(book):
    blocks = build_structure(book, [extraction(1), extraction(2), extraction(3)])
    theorem = blocks[1]
    assert "Soit f une fonction" in theorem.context_before and "Calculer" in theorem.context_after
    assert len(theorem.context_before) <= 300 and len(theorem.context_after) <= 300
    assert blocks[3].context_after == ""  # next block is in another chapter


def test_two_column_detection_ignores_short_math_fragments():
    def ln(x0, x1, y, text):
        return Line(1, text, (x0, y, x1, y + 12), False, 12.0, 0)

    single = [ln(120, 450, 100 + 15 * i, "x" * 40) for i in range(20)] + [ln(300, 320, 100 + 15 * i, "x2") for i in range(20)]
    assert not is_two_column(single)
    two = [ln(60, 270, 100 + 15 * i, "x" * 40) for i in range(10)] + [ln(300, 510, 100 + 15 * i, "y" * 40) for i in range(10)]
    assert is_two_column(two)


def test_build_is_deterministic_and_jsonl_round_trips(book, tmp_path):
    first = [b.to_dict() for b in build_structure(book, [extraction(1), extraction(2), extraction(3)])]
    second = [b.to_dict() for b in build_structure(book, [extraction(1), extraction(2), extraction(3)])]
    assert first == second
    out = tmp_path / "s.jsonl"
    assert write_jsonl(build_structure(book, [extraction(1), extraction(2), extraction(3)]), out) == len(first)
    assert [json.loads(l) for l in out.read_text(encoding="utf-8").splitlines()] == first


def test_page_out_of_range_and_unreadable_pdf_raise_extraction_error(book, tmp_path):
    with pytest.raises(ExtractionError, match="out of range"):
        build_structure(book, [extraction(9)])
    bad = tmp_path / "bad.pdf"
    bad.write_text("not a pdf")
    with pytest.raises(ExtractionError, match="Cannot open"):
        build_structure(bad, [extraction(1)])


def test_cli_writes_blocks_and_reports_errors(book, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("EDUMIND_MATH_OUTPUT_DIR", str(tmp_path / "out"))
    assert structure_cli.main([str(book)]) == 0
    out = tmp_path / "out" / "b.structure.jsonl"
    assert len(out.read_text(encoding="utf-8").splitlines()) == 6
    assert "Block types" in capsys.readouterr().out
    assert structure_cli.main([str(tmp_path / "missing.pdf")]) == 2


def test_single_column_page_keeps_right_half_fragments_with_their_own_block(tmp_path):
    pdf = make_book(
        tmp_path / "d.pdf",
        [
            {
                "banner": (1, "Limites", "Cours"),
                "printed": 5,
                "body": [
                    (95, 100, "Définition", True),
                    (95, 120, "Soit f une fonction.", False),
                    (400, 112, "x2", False),  # short fragment in the right half, belongs to the definition
                    (95, 200, "Théorème", True),
                    (95, 220, "Alors f est continue.", False),
                ],
            }
        ],
    )
    definition, theorem = build_structure(pdf, [extraction(1)])
    assert "x2" in definition.text and "x2" not in theorem.text


# ----------------------------------------------------------------------- real pages

_blocks: dict = {}


def real(pages):
    key = tuple(pages)
    if key not in _blocks:
        ex = list(NativeExtractor().extract_pages(PDF, pages))
        _blocks[key] = build_structure(PDF, ex)
    return _blocks[key]


@needs_pdf
def test_real_p44_definitions_and_theorem_with_chapter_metadata():
    blocks = real([44])
    kinds = [b.block_type for b in blocks]
    assert kinds[:2] == ["definition", "theorem"] and "activity" in kinds
    first = blocks[0]
    assert (first.chapter_number, first.chapter_title, first.section) == (2, "Dérivabilité", "cours")
    assert first.printed_pages == [44] and first.status == "reliable"  # all three items are reliable


@needs_pdf
def test_real_p177_activities_are_separated_and_not_reliable():
    blocks = real([177])
    labels = [(b.block_type, b.label) for b in blocks]
    assert ("activity", "Activité 3") in labels and ("activity", "Activité 4") in labels and ("activity", "Activité 1") in labels
    assert any(b.block_type == "heading" and "intégration par parties" in b.label for b in blocks)
    activities = [b for b in blocks if b.block_type == "activity"]
    assert all(b.status == "requires_vision" for b in activities)  # formulas of this page need Vision
    by_label = {b.label: b for b in activities}
    assert "Calculer la valeur moyenne" in by_label["Activité 3"].text
    assert "vitesse instantanée" in by_label["Activité 4"].text and "Calculer la valeur moyenne" not in by_label["Activité 4"].text
    assert "Soient u et v deux fonctions" in by_label["Activité 1"].text  # single-column page: plain top-to-bottom order
    assert all(b.chapter_title == "Calcul intégral" and b.chapter_number == 8 for b in blocks)


@needs_pdf
def test_real_two_column_exercise_page_numbers_exercises_in_order_and_both_columns():
    blocks = [b for b in real([31]) if b.block_type == "exercise"]
    assert [b.number for b in blocks] == list(range(8, 18))
    left_edge = {b.number: b.bboxes[0][1][0] for b in blocks}
    assert left_edge[8] < 100 and left_edge[14] > 280  # 14 starts in the right column
    ex13 = next(b for b in blocks if b.number == 13)
    assert "Soit la fonction f définie par" in ex13.text  # body line 3 pt above the number box stays with 13
    assert all(b.section == "exercices" and b.chapter_number == 1 for b in blocks)


@needs_pdf
def test_real_chapter_opening_page_belongs_to_the_chapter_it_opens():
    blocks = real([35, 36])
    opening = [b for b in blocks if 35 in b.pages]
    assert opening and all(b.section == "chapter_opening" and b.chapter_title == "Dérivabilité" for b in opening)


@needs_pdf
def test_real_front_matter_has_no_chapter():
    blocks = real([1, 2])
    assert blocks and all(b.chapter_number is None for b in blocks)


@needs_pdf
def test_real_multiline_chapter_opening_pages_are_resolved_and_noisy_banner_is_smoothed():
    # p59: three-line title, p241/p331: two-line titles; p363: the book prints 'Probabilités' in the banner
    blocks = real([59, 241, 331, 363])
    openers = {b.pages[0]: b for b in blocks if b.section == "chapter_opening"}
    assert openers[59].chapter_title == "Fonction continue et strictement monotone" and openers[59].chapter_number == 3
    assert openers[241].chapter_title == "Equations à coefficients complexes"
    assert openers[331].chapter_title == "Variables aléatoires réelles" and openers[331].chapter_number == 6
    p363 = [b for b in blocks if 363 in b.pages and b.section == "exercices"]
    assert p363 and all(b.chapter_title_printed == "Probabilités" for b in p363)


@needs_pdf
def test_real_book_has_16_chapters_and_only_front_matter_without_chapter():
    with fitz.open(PDF) as doc:
        lines = {n: read_lines(doc[n - 1], n) for n in range(1, len(doc) + 1)}
    banners, printed = _resolve_banners(lines, {n: parse_banner(l) for n, l in lines.items()})
    chapters = {(b.chapter_number, b.chapter_title) for b in banners.values() if b.chapter_number is not None}
    assert len(chapters) == 16
    assert [n for n, b in banners.items() if b.chapter_number is None] == [1, 2, 3, 4, 5, 6]
    assert printed == {363: "Probabilités"}
