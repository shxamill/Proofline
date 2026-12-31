import pymupdf
import pytest

from database.database import connect, create_workspace


@pytest.fixture
def make_pdf():
    """Build a real PDF in memory. Each argument is one page; blank lines split paragraphs."""

    def build(*pages: str, **save_options) -> bytes:
        document = pymupdf.open()
        for text in pages:
            page = document.new_page()
            top = 50
            for paragraph in filter(None, text.split("\n\n")):
                page.insert_text((50, top), paragraph, fontsize=10)
                top += 14 * (paragraph.count("\n") + 1) + 20
        return document.tobytes(**save_options)

    return build


@pytest.fixture
def connection(tmp_path):
    with connect(tmp_path / "test.db") as connection:
        yield connection


@pytest.fixture
def workspace(connection):
    return create_workspace(connection, "Test workspace")
