from edumind.ingestion.text_cleaner import clean_text


def test_cleaner_normalizes_whitespace_without_damaging_content():
    assert clean_text("  E = mc^2  \r\n\r\n\r\n x + y = z  ") == "E = mc^2\n\nx + y = z"


def test_cleaner_handles_empty_input():
    assert clean_text("") == ""
