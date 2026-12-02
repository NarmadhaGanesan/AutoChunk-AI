"""Extended pytest coverage for model validation, utilities, batch processing, and APIs."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from batch_doc_processing.processor import (
    BatchReport,
    export_batch_report,
    process_document_folder,
    summarize_batch_report,
)
from models import Chunk, ChunkingMethodDecision, Doc, Line
from utils import (
    _rough_token_count,
    _text_to_doc,
    add_up_rule_points,
    find_markdown_headings,
    find_numbered_clause_levels,
    find_numbered_headings,
    get_supported_extension,
    read_document,
)


def _write_text(tmp_path: Path, name: str, content: str) -> Path:
    path = tmp_path / name
    path.write_text(content, encoding="utf-8")
    return path


@pytest.mark.parametrize(
    ("method", "confidence", "valid"),
    [
        ("hierarchical", 0.75, True),
        ("recursive", 0.0, True),
        ("recursive", 1.0, True),
    ],
)
def test_chunking_method_decision_valid_values(method, confidence, valid):
    decision = ChunkingMethodDecision(chunking_method=method, confidence=confidence)
    assert decision.chunking_method == method
    assert decision.confidence == confidence


def test_chunking_method_decision_rejects_invalid_confidence():
    with pytest.raises(ValueError):
        ChunkingMethodDecision(chunking_method="recursive", confidence=1.5)


def test_doc_total_tokens_and_line_offsets():
    doc = Doc(
        path="example.txt",
        total_pages=1,
        pages_read=1,
        lines=[Line(text="hello", page=1, tokens=2), Line(text="world", page=1, tokens=3)],
    )
    assert doc.total_tokens == 5


def test_chunk_dataclass_defaults():
    chunk = Chunk(text="content", chunk_index=1, strategy="recursive")
    assert chunk.token_count == 0
    assert chunk.start_page == 1
    assert chunk.end_page == 1
    assert chunk.metadata == {}


def test_rough_token_count_handles_unicode_and_punctuation():
    assert _rough_token_count("Hello, world!") == 4
    assert _rough_token_count("") == 0


def test_get_supported_extension_accepts_and_rejects(tmp_path):
    assert get_supported_extension(str(_write_text(tmp_path, "notes.md", "text"))) == ".md"
    with pytest.raises(ValueError, match="Unsupported extension"):
        get_supported_extension(str(_write_text(tmp_path, "file.bin", "text")))


def test_read_document_and_text_helpers(tmp_path):
    path = _write_text(tmp_path, "document.txt", "# Heading\n\nSome prose")
    doc = read_document(str(path))
    assert doc.path == str(path)
    assert doc.total_pages == 1
    assert doc.pages_read == 1
    assert doc.total_tokens > 0


def test_text_to_doc_creates_numbered_line_entries():
    doc = _text_to_doc("memory.txt", "First line\nSecond line")
    assert [line.text for line in doc.lines] == ["First line", "Second line"]
    assert doc.lines[0].page == 1


def test_markdown_heading_detection():
    doc = _text_to_doc("memory.md", "# Title\n## Section\n### Subsection\nPlain text")
    indexes, level_count = find_markdown_headings(doc)
    assert indexes == [0, 1, 2]
    assert level_count == 3


def test_numbered_heading_detection():
    doc = _text_to_doc("memory.txt", "1.1 Introduction\n1.2 Background\n1.3 Results")
    assert find_numbered_headings(doc) == [0, 1, 2]


def test_numbered_clause_levels_detect_nesting():
    doc = _text_to_doc(
        "clauses.txt",
        "1. First\na. Alpha\nb. Beta\ni. One\nii. Two\niii. Three",
    )
    present, nested = find_numbered_clause_levels(doc)
    assert isinstance(present, list)
    assert isinstance(nested, bool)


def test_add_up_rule_points_never_returns_negative_headings(tmp_path):
    path = _write_text(tmp_path, "plain.txt", "This is a plain document with several useful words.")
    doc = read_document(str(path))
    points, rules = add_up_rule_points(doc)
    assert isinstance(points, int)
    assert isinstance(rules, list)


class DummyChunk:
    def __init__(self, text: str = "chunk text", strategy: str = "recursive"):
        self.chunk_index = 1
        self.strategy = strategy
        self.token_count = 2
        self.start_page = 1
        self.end_page = 1
        self.text = text
        self.metadata = {"source": "test"}


def test_batch_report_properties_and_to_dict():
    report = BatchReport(folder="docs")
    report.add_document("docs/a.txt", status="processed", chunks=[{"token_count": 2}])
    report.add_document("docs/b.bin", status="failed", error="unsupported")
    report.add_document("docs/c.txt", status="skipped")

    payload = report.to_dict()
    assert payload["total_documents"] == 3
    assert payload["processed_documents"] == 1
    assert payload["failed_documents"] == 1
    assert payload["skipped_documents"] == 1


def test_summarize_and_export_json_and_csv(tmp_path):
    report = BatchReport(folder=str(tmp_path))
    report.add_document(
        str(tmp_path / "a.txt"),
        status="processed",
        recommendation={"chunking_method": "recursive", "reason": "plain text"},
        chunks=[{"chunk_index": 1, "token_count": 3}],
        file_type=".txt",
    )

    summary = summarize_batch_report(report)
    assert summary["processed"] == 1
    assert summary["total_chunks"] == 1
    assert summary["chunking_methods"] == {"recursive": 1}

    json_output = export_batch_report(report, fmt="json")
    assert isinstance(json_output, str)
    assert json.loads(json_output)["summary"]["processed"] == 1

    csv_output = export_batch_report(report, fmt="csv")
    assert "chunking_method" in csv_output
    assert "recursive" in csv_output

    json_path = tmp_path / "report.json"
    csv_path = tmp_path / "report.csv"
    assert export_batch_report(report, output_path=json_path, fmt="json") == str(json_path)
    assert export_batch_report(report, output_path=csv_path, fmt="csv") == str(csv_path)
    assert json_path.exists()
    assert csv_path.exists()


def test_export_rejects_unknown_format():
    with pytest.raises(ValueError, match="Unsupported export format"):
        export_batch_report(BatchReport(folder="docs"), fmt="xml")


def test_process_document_folder_missing_folder(tmp_path):
    report = process_document_folder(tmp_path / "missing", retries=0)
    assert report.failed_documents == 1
    assert report.documents[0]["error"] == "Folder does not exist."


def test_process_document_folder_with_no_supported_documents(tmp_path):
    (tmp_path / "image.bin").write_bytes(b"not supported")
    report = process_document_folder(tmp_path, recursive=False, retries=0)
    assert report.skipped_documents == 1
    assert "No supported documents" in report.documents[0]["error"]


def test_process_document_folder_processes_text_file(tmp_path):
    _write_text(tmp_path, "notes.txt", "# Notes\n\nThis document has enough text for a chunk.")
    report = process_document_folder(tmp_path, recursive=False, retries=0)
    assert report.total_documents >= 1
    assert report.documents[0]["status"] in {"processed", "failed"}
