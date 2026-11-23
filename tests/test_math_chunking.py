"""Phase 4: math chunking profile (token-measured, block-aware, formula-atomic)."""

import json
import sys
import types
from pathlib import Path

import pytest

from edumind.ingestion import cli as ingestion_cli
from edumind.math import chunk_cli
from edumind.math.chunking import (
    MAX_PIECES,
    MathChunker,
    chunk_report,
    load_piece_counter,
    math_chunks_for_pdf,
)
from edumind.math.structure import Line, MathBlock
from edumind.math.textutils import bm25_options, math_tokenize, plain_language

PDF = Path(__file__).resolve().parents[1] / "data" / "sample_courses" / "math_bac technique_book.pdf"
needs_pdf = pytest.mark.skipif(not PDF.exists(), reason="sample PDF not available")


def words_counter(text):
    """Stand-in tokenizer: 1.6 pieces per word plus 2 special tokens (the measured ratio on the math book)."""
    return round(len(text.split()) * 1.6) + 2


def chars_counter(text):
    """A much harsher stand-in: one piece per 3 characters."""
    return len(text) // 3 + 2


def make_line(text, page=1, y=100.0, bold=False):
    return Line(page, text, (60.0, y, 400.0, y + 12), bold, 12.0, 0)


def make_block(lines, items=(), block_type="definition", label="Définition", status="no_math", **kw):
    """items: [(line_index, status)]"""
    entries = [make_line(t, y=100.0 + 15 * i) if isinstance(t, str) else t for i, t in enumerate(lines)]
    block = MathBlock(
        block_id=kw.pop("block_id", "p0001-b0001"),
        block_type=block_type,
        label=label,
        number=None,
        chapter_number=kw.pop("chapter_number", 2),
        chapter_title=kw.pop("chapter_title", "Dérivabilité"),
        section=kw.pop("section", "cours"),
        pages=kw.pop("pages", [1]),
        printed_pages=[44],
        text="\n".join(l.text for l in entries),
        status=status,
        **kw,
    )
    block.line_entries = entries
    for index, st in items:
        block.items.append({"status": st, "reasons": [], "text": entries[index].text})
        block.item_lines.append(entries[index])
    return block


def sentence(n, word="mot"):
    return " ".join(f"{word}{i}" for i in range(n))


@pytest.mark.parametrize("counter", [words_counter, chars_counter])
def test_no_chunk_exceeds_the_limit_whatever_the_tokenizer(counter):
    lines = [label for label in ("Définition",)] + [sentence(14, f"a{i}") for i in range(80)]
    block = make_block(lines)
    docs = MathChunker(counter).chunk_blocks([block], "math", "b.pdf")
    assert len(docs) > 3
    assert all(counter(d.page_content) <= MAX_PIECES for d in docs)
    assert chunk_report(docs, counter)["over_limit"] == 0


def test_chunks_stop_near_the_word_target_and_never_cross_blocks():
    first = make_block(["Définition"] + [sentence(10, f"p{i}") for i in range(30)], block_id="b1")
    second = make_block(["Théorème"] + [sentence(10, f"q{i}") for i in range(5)], block_type="theorem", label="Théorème", block_id="b2")
    docs = MathChunker(words_counter, target_words=60).chunk_blocks([first, second], "math", "b.pdf")
    by_block = {}
    for d in docs:
        by_block.setdefault(d.metadata["block_id"], []).append(d)
    assert set(by_block) == {"b1", "b2"}
    assert all("q0" not in d.page_content for d in by_block["b1"]) and all("p0" not in d.page_content for d in by_block["b2"])
    body_words = [len(d.page_content.split("\n", 1)[1].split()) for d in by_block["b1"][:-1]]
    assert all(60 <= w < 60 + 10 for w in body_words)  # flush at the first line that reaches the target


def test_header_carries_chapter_section_heading_label_and_page_and_counts_in_the_budget():
    heading = make_block(["Théorème d'intégration par parties", sentence(6)], block_type="heading", label="Théorème d'intégration par parties", block_id="h", pages=[177], chapter_title="Calcul intégral", chapter_number=8)
    activity = make_block(["Activité 1", sentence(8)], block_type="activity", label="Activité 1", block_id="a", pages=[177], chapter_title="Calcul intégral", chapter_number=8)
    docs = MathChunker(words_counter).chunk_blocks([heading, activity], "math", "b.pdf")
    header = docs[-1].page_content.split("\n", 1)[0]
    assert header == "Calcul intégral — Cours — Théorème d'intégration par parties — Activité 1 (p. 177)"
    assert docs[-1].metadata["pieces"] == words_counter(docs[-1].page_content)  # header included in the measurement
    assert docs[0].page_content.split("\n", 1)[0] == "Calcul intégral — Cours — Théorème d'intégration par parties (p. 177)"


def test_heading_context_is_reset_when_the_chapter_changes():
    heading = make_block(["Dérivée seconde", "texte"], block_type="heading", label="Dérivée seconde", block_id="h")
    other = make_block(["Définition", "texte"], block_id="d", chapter_number=3, chapter_title="Primitives")
    docs = MathChunker(words_counter).chunk_blocks([heading, other], "math", "b.pdf")
    assert "Dérivée seconde" not in docs[-1].page_content.split("\n", 1)[0]


def test_marker_line_and_structural_glyph_lines_are_not_indexed_but_formula_lines_are():
    block = make_block(["Définition", "⎡⎣", "f(x) = x2 + 1", "⎤⎦", "μ"])
    doc = MathChunker(words_counter).chunk_blocks([block], "math", "b.pdf")[0]
    body = doc.page_content.split("\n", 1)[1]
    assert body == "f(x) = x2 + 1 μ"


def test_a_line_that_fits_is_never_split_formula_atomic():
    long_formula = "f(x) = " + " + ".join(f"a{i}x^{{{i}}}" for i in range(30))
    block = make_block(["Définition", sentence(60), long_formula, sentence(60)], items=[(2, "reliable")])
    docs = MathChunker(words_counter).chunk_blocks([block], "math", "b.pdf")
    holders = [d for d in docs if "a29x^{29}" in d.page_content]
    assert len(holders) == 1 and holders[0].metadata["split_unit"] is False
    assert long_formula in holders[0].page_content
    assert "puissance" not in holders[0].page_content  # the optional spoken rendering was dropped to keep the line whole


def test_an_oversized_line_is_split_flagged_and_still_within_the_limit():
    block = make_block(["Définition", sentence(400)])
    docs = MathChunker(words_counter).chunk_blocks([block], "math", "b.pdf")
    assert len(docs) >= 3 and all(d.metadata["split_unit"] for d in docs)
    assert all(words_counter(d.page_content) <= MAX_PIECES for d in docs)
    rebuilt = " ".join(d.page_content.split("\n", 1)[1] for d in docs).split()
    assert rebuilt == sentence(400).split()  # nothing lost or reordered


def test_a_single_word_longer_than_the_budget_is_cut_by_characters():
    block = make_block(["Définition", "x" * 3000])
    docs = MathChunker(chars_counter).chunk_blocks([block], "math", "b.pdf")
    assert all(chars_counter(d.page_content) <= MAX_PIECES for d in docs)
    assert "".join(d.page_content.split("\n", 1)[1] for d in docs) == "x" * 3000


def test_plain_language_is_added_only_to_reliable_formula_lines():
    block = make_block(["Définition", "∫ f(x)dx = F(b) - F(a)", "∫ g(x)dx = ?", "x_{0} ≤ 2"], items=[(1, "reliable"), (2, "uncertain"), (3, "reliable")])
    body = MathChunker(words_counter).chunk_blocks([block], "math", "b.pdf")[0].page_content
    assert "[ intégrale" not in body and "[intégrale f(x)dx = F(b) - F(a)]" in body
    assert "∫ g(x)dx = ?" in body and "∫ g(x)dx = ? [" not in body  # uncertain line kept as read, never rendered
    assert "[x indice 0 inférieur ou égal 2]" in body


def test_chunk_status_is_the_weakest_formula_on_the_chunks_own_lines():
    lines = ["Définition"] + [sentence(20, f"r{i}") for i in range(6)] + [sentence(20, f"s{i}") for i in range(6)]
    block = make_block(lines, items=[(1, "reliable"), (2, "reliable"), (12, "requires_vision")], status="requires_vision")
    docs = MathChunker(words_counter, target_words=100).chunk_blocks([block], "math", "b.pdf")
    assert len(docs) >= 2
    assert docs[0].metadata["chunk_status"] == "reliable" and docs[0].metadata["n_reliable"] == 2
    assert docs[-1].metadata["chunk_status"] == "requires_vision" and docs[-1].metadata["block_status"] == "requires_vision"
    plain = MathChunker(words_counter).chunk_blocks([make_block(["Définition", "texte"])], "math", "b.pdf")
    assert [d.metadata["chunk_status"] for d in plain] == ["no_math"]


def test_one_weak_formula_makes_its_whole_chunk_weak_even_next_to_reliable_ones():
    block = make_block(["Définition", "f(x) = 1", "g(x) = ?", "h(x) = 2"], items=[(1, "reliable"), (2, "uncertain"), (3, "reliable")])
    doc = MathChunker(words_counter).chunk_blocks([block], "math", "b.pdf")[0]
    assert doc.metadata["chunk_status"] == "uncertain"
    assert (doc.metadata["n_reliable"], doc.metadata["n_uncertain"]) == (2, 1)
    worst = make_block(["Définition", "f(x) = 1", "g(x) = ?"], items=[(1, "uncertain"), (2, "requires_vision")])
    assert MathChunker(words_counter).chunk_blocks([worst], "math", "b.pdf")[0].metadata["chunk_status"] == "requires_vision"


def test_vision_unvalidated_blocks_never_yield_reliable_chunks():
    block = make_block(["Définition", "x2"], items=[(1, "reliable")], status="uncertain", reasons=["vision_unvalidated"])
    doc = MathChunker(words_counter).chunk_blocks([block], "math", "b.pdf")[0]
    assert doc.metadata["chunk_status"] == "uncertain"


def test_metadata_is_chroma_safe_and_chunk_index_counts_per_page():
    first = make_block(["Définition", sentence(5)], block_id="b1", chapter_number=None, chapter_title=None, section=None, related_block_ids=["x", "y"])
    second = make_block(["Théorème", sentence(5)], block_type="theorem", label="Théorème", block_id="b2")
    docs = MathChunker(words_counter).chunk_blocks([first, second], "math", "b.pdf", "/p/b.pdf")
    for d in docs:
        assert all(isinstance(v, (str, int, float, bool)) for v in d.metadata.values())  # no None: Chroma rejects it
    assert [d.metadata["chunk_index"] for d in docs] == [0, 1] and docs[0].metadata["related_block_ids"] == "x,y"
    assert docs[0].metadata["chapter_number"] == -1 and docs[0].metadata["chunk_profile"] == "math"
    assert docs[0].metadata["source_filename"] == "b.pdf" and docs[0].metadata["course_id"] == "math"


def test_deterministic_and_input_validation():
    block = make_block(["Définition"] + [sentence(12, f"w{i}") for i in range(20)])
    a = [(d.page_content, d.metadata) for d in MathChunker(words_counter).chunk_blocks([block], "math", "b.pdf")]
    b = [(d.page_content, d.metadata) for d in MathChunker(words_counter).chunk_blocks([block], "math", "b.pdf")]
    assert a == b
    with pytest.raises(ValueError):
        MathChunker(words_counter, max_pieces=8)
    with pytest.raises(ValueError):
        MathChunker(words_counter, target_words=0)
    with pytest.raises(ValueError):
        MathChunker(words_counter).chunk_blocks([block], " ", "b.pdf")


def test_report_remeasures_the_embedded_text_independently():
    block = make_block(["Définition"] + [sentence(12, f"w{i}") for i in range(20)])
    docs = MathChunker(words_counter).chunk_blocks([block], "math", "b.pdf")
    lying = chunk_report(docs, lambda text: 999, MAX_PIECES)
    assert lying["over_limit"] == len(docs) and lying["over_limit_share"] == 1.0


def test_load_piece_counter_uses_special_tokens_and_fails_loudly_without_a_tokenizer(monkeypatch):
    seen = {}

    class FakeTok:
        def __call__(self, text, add_special_tokens, truncation, verbose):
            seen.update(add_special_tokens=add_special_tokens, truncation=truncation)
            return {"input_ids": list(range(len(text.split()) + 2))}

    fake = types.SimpleNamespace(AutoTokenizer=types.SimpleNamespace(from_pretrained=lambda name: FakeTok()))
    monkeypatch.setitem(sys.modules, "transformers", fake)
    assert load_piece_counter("m")("a b c") == 5 and seen == {"add_special_tokens": True, "truncation": False}

    def boom(name):
        raise OSError("offline")

    monkeypatch.setitem(sys.modules, "transformers", types.SimpleNamespace(AutoTokenizer=types.SimpleNamespace(from_pretrained=boom)))
    with pytest.raises(RuntimeError, match="no approximate fallback"):
        load_piece_counter("m")


# --------------------------------------------------------------------------- text utilities / BM25


def test_plain_language_and_math_tokens():
    assert plain_language("∫ x^{2}dx") == "intégrale x puissance 2 dx"
    assert plain_language("u_{n} ≥ 0") == "u indice n supérieur ou égal 0"
    assert plain_language("lim f(x) = +∞") == "limite f(x) = + infini"
    assert plain_language("simple texte") == "simple texte"
    assert "intégrale" in math_tokenize("∫ f") and "puissance" in math_tokenize("x^{2}") and "x" in math_tokenize("x^{2}")


def test_math_tokenizer_lets_a_word_query_find_a_symbol_formula_while_the_default_cannot():
    from rank_bm25 import BM25Okapi

    from edumind.retrieval.bm25_retriever import tokenize

    docs = ["∫ f(x)dx = F(b) - F(a)", "la fonction f est dérivable sur I", "on note u_{n} la suite"]
    for tok, expected_hit in ((math_tokenize, 0), (tokenize, None)):
        scores = BM25Okapi([tok(d) for d in docs]).get_scores(tok("intégrale"))
        if expected_hit is None:
            assert max(scores) == 0  # default tokenizer: the symbol is invisible to a word query
        else:
            assert int(scores.argmax()) == expected_hit and scores[0] > 0


def test_bm25_tokenizer_is_opt_in():
    assert bm25_options(types.SimpleNamespace(bm25_tokenizer="default")) == {}
    assert bm25_options(types.SimpleNamespace()) == {}
    assert bm25_options(types.SimpleNamespace(bm25_tokenizer="math")) == {"tokenizer": math_tokenize}
    from edumind.config import Settings

    assert Settings().bm25_tokenizer == "default"


# --------------------------------------------------------------------------- CLI and default profile


def test_default_chunking_profile_is_unchanged():
    args = ingestion_cli.build_parser().parse_args(["ingest", "c", "x.pdf"])
    assert args.chunking_profile == "default"
    assert ingestion_cli.build_parser().parse_args(["ingest", "c", "x.pdf", "--chunking-profile", "math"]).chunking_profile == "math"


def test_math_chunk_cli_reports_and_signals_over_limit(monkeypatch, tmp_path, capsys):
    import pymupdf as fitz

    pdf = tmp_path / "b.pdf"
    doc = fitz.open()
    page = doc.new_page(width=567, height=769)
    page.insert_text((60, 45), "2", fontsize=12, fontname="hebo")
    page.insert_text((80, 45), "Dérivabilité", fontsize=12, fontname="helv")
    page.insert_text((360, 45), "Cours", fontsize=12, fontname="helv")
    page.insert_text((95, 100), "Définition", fontsize=12, fontname="hebo")
    for i in range(10):
        page.insert_text((95, 120 + 15 * i), f"Soit f une fonction numero {i} dérivable sur I.", fontsize=12, fontname="helv")
    doc.save(pdf)
    doc.close()
    monkeypatch.setenv("EDUMIND_MATH_OUTPUT_DIR", str(tmp_path / "out"))
    monkeypatch.setattr(chunk_cli, "load_piece_counter", lambda model: words_counter)
    assert chunk_cli.main([str(pdf)]) == 0
    out = (tmp_path / "out" / "b.chunks.jsonl").read_text(encoding="utf-8").splitlines()
    first = json.loads(out[0])
    assert first["metadata"]["chunk_profile"] == "math" and first["text"].startswith("Dérivabilité — Cours — Définition (p. 1)")
    printed = capsys.readouterr().out
    assert "Chunks over the limit: 0 (0%)" in printed
    # a counter that disagrees with the chunker's own measurement makes the independent check fail loudly
    calls = {"n": 0}

    def drifting(text):
        calls["n"] += 1
        return words_counter(text)

    monkeypatch.setattr(chunk_cli, "chunk_report", lambda docs, count, limit: {**chunk_report(docs, lambda t: 999, limit)})
    monkeypatch.setattr(chunk_cli, "load_piece_counter", lambda model: drifting)
    assert chunk_cli.main([str(pdf)]) == 3
    assert chunk_cli.main([str(tmp_path / "missing.pdf")]) == 2


def test_math_chunk_cli_fails_cleanly_without_a_tokenizer(monkeypatch, tmp_path, capsys):
    def no_tokenizer(model):
        raise RuntimeError("Cannot load the tokenizer")

    monkeypatch.setattr(chunk_cli, "load_piece_counter", no_tokenizer)
    import pymupdf as fitz

    pdf = tmp_path / "b.pdf"
    d = fitz.open()
    d.new_page()
    d.save(pdf)
    d.close()
    assert chunk_cli.main([str(pdf)]) == 2
    assert "Cannot load the tokenizer" in capsys.readouterr().err


# --------------------------------------------------------------------------- real pages


@needs_pdf
def test_real_pages_with_stand_in_tokenizer_respect_the_limit_and_keep_metadata():
    docs = math_chunks_for_pdf(PDF, "math", words_counter, [31, 44, 177])
    assert docs and chunk_report(docs, words_counter)["over_limit"] == 0
    p44 = [d for d in docs if d.metadata["page_number"] == 44 and d.metadata["block_type"] == "definition"]
    assert p44 and p44[0].page_content.startswith("Dérivabilité — Cours — Définitions (p. 44)")
    assert p44[0].metadata["chunk_status"] == "reliable" and p44[0].metadata["chapter_number"] == 2
    p177 = [d for d in docs if d.metadata["page_number"] == 177]
    assert p177 and all(d.metadata["chunk_status"] != "reliable" for d in p177 if d.metadata["block_type"] == "activity")
    ex = [d for d in docs if d.metadata["page_number"] == 31 and d.metadata["block_type"] == "exercise"]
    assert {d.metadata["block_label"] for d in ex} >= {"8", "9", "10", "13"}
    assert all(d.page_content.split("\n", 1)[0].startswith("Limite et continuité — Exercices et problèmes — Exercice") for d in ex)


@needs_pdf
def test_real_pages_with_the_real_tokenizer_have_zero_chunks_over_256():
    try:
        count = load_piece_counter("sentence-transformers/all-MiniLM-L6-v2")
    except RuntimeError:
        pytest.skip("embedder tokenizer not available offline")
    docs = math_chunks_for_pdf(PDF, "math", count, [31, 44, 177, 235, 322])
    report = chunk_report(docs, count)
    assert report["chunks"] > 20 and report["over_limit"] == 0 and report["pieces_max"] <= 256
