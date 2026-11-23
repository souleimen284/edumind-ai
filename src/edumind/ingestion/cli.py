"""Command-line interface for PDF ingestion and semantic search."""

import argparse
import json
import sys
from pathlib import Path

from edumind.config import Settings

from .chunker import DocumentChunker
from .embeddings import SentenceTransformerEmbeddings
from .pdf_loader import PDFLoader
from .vector_store import ChromaKnowledgeBase
from edumind.rag.providers import create_llm_provider
from edumind.rag.rag_chain import RAGService
from edumind.retrieval.bm25_retriever import BM25Retriever
from edumind.retrieval.dense_retriever import DenseRetriever
from edumind.retrieval.hybrid_retriever import HybridRetriever
from edumind.retrieval.reranker import CrossEncoderReranker


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="EduMind AI PDF knowledge base")
    subparsers = parser.add_subparsers(dest="command", required=True)
    ingest = subparsers.add_parser("ingest", help="Extract, chunk and index a PDF")
    ingest.add_argument("course_id")
    ingest.add_argument("pdf_path", type=Path)
    ingest.add_argument(
        "--chunking-profile",
        choices=["default", "math"],
        default="default",
        help="'math' = Milestone 6 block-aware chunks measured in embedder word pieces (default unchanged)",
    )
    search = subparsers.add_parser("search", help="Search a course index")
    search.add_argument("course_id")
    search.add_argument("question")
    search.add_argument("--top-k", type=int, default=None)
    ask = subparsers.add_parser("ask", help="Ask a grounded question about a course")
    ask.add_argument("--course-id", required=True)
    ask.add_argument("--question", required=True)
    ask.add_argument("--top-k", type=int, default=None)
    subparsers.add_parser("delete-course", help="Delete all indexed data for a course").add_argument(
        "course_id"
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    raw_args = sys.argv[1:] if argv is None else argv
    if raw_args and raw_args[0] == "math-extract":  # Milestone 6; avoids loading embeddings/Chroma
        from edumind.math.cli import main as math_main

        return math_main(raw_args[1:])
    if raw_args and raw_args[0] == "math-chunk":  # Milestone 6 Phase 4; tokenizer only, no embeddings
        from edumind.math.chunk_cli import main as chunk_main

        return chunk_main(raw_args[1:])
    if raw_args and raw_args[0] == "math-structure":  # Milestone 6 Phase 3; native only, no embeddings
        from edumind.math.structure_cli import main as structure_main

        return structure_main(raw_args[1:])
    settings = Settings.from_environment()
    args = build_parser().parse_args(argv)
    embeddings = SentenceTransformerEmbeddings(settings.embedding_model)
    knowledge_base = ChromaKnowledgeBase(settings.chroma_persist_directory, embeddings)

    if args.command == "ingest":
        if args.chunking_profile == "math":
            from edumind.math.chunking import load_piece_counter, math_chunks_for_pdf

            chunks = math_chunks_for_pdf(args.pdf_path, args.course_id, load_piece_counter(settings.embedding_model))
        else:
            pages = PDFLoader().load(args.pdf_path)
            chunks = DocumentChunker(settings.chunk_size, settings.chunk_overlap).split_documents(
                pages, args.course_id
            )
        count = knowledge_base.add_documents(chunks, args.course_id)
        print(f"Indexed {count} new chunks from {args.pdf_path.name} for course '{args.course_id}'.")
    elif args.command == "search":
        results = knowledge_base.search(args.question, args.course_id, args.top_k or settings.default_top_k)
        for index, result in enumerate(results, start=1):
            print(
                f"\n[{index}] {result.source_filename}, page {result.page_number}, "
                f"score={result.relevance_score:.4f}\n{result.text}"
            )
    elif args.command == "delete-course":
        knowledge_base.delete_course(args.course_id)
        print(f"Deleted course '{args.course_id}'.")
    elif args.command == "ask":
        from edumind.math.textutils import bm25_options

        retriever = HybridRetriever(
            DenseRetriever(knowledge_base),
            BM25Retriever(knowledge_base, **bm25_options(settings)),
            settings.rrf_constant,
        )
        reranker = None
        if settings.reranker_enabled:
            model_reranker = CrossEncoderReranker(settings.reranker_model)
            reranker = model_reranker.rerank
        response = RAGService(
            retriever,
            create_llm_provider(settings.llm_provider, settings.llm_model),
            reranker=reranker,
            top_k=args.top_k or settings.default_top_k,
        ).ask(args.question, args.course_id)
        print(json.dumps(response.model_dump(), ensure_ascii=True, indent=2))
    return 0
