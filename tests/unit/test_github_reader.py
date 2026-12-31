import io
import tarfile

import httpx
import pytest

from ingestion import github_reader
from ingestion.document import SourceError
from ingestion.github_reader import read_github

COMMIT = "a1b2c3d4" * 5


def archive(files: dict[str, bytes], commit: str | None = COMMIT, link: str = "") -> bytes:
    """Build an archive the way GitHub does."""
    buffer = io.BytesIO()
    headers = {"comment": commit} if commit else {}
    with tarfile.open(
        fileobj=buffer, mode="w:gz", format=tarfile.PAX_FORMAT, pax_headers=headers
    ) as tar:
        for name, content in files.items():
            member = tarfile.TarInfo(f"repo-main/{name}")
            member.size = len(content)
            tar.addfile(member, io.BytesIO(content))
        if link:
            member = tarfile.TarInfo("repo-main/link.txt")
            member.type = tarfile.SYMTYPE
            member.linkname = link
            tar.addfile(member)
    return buffer.getvalue()


def client(content: bytes = b"", status: int = 200, seen: list | None = None) -> httpx.Client:
    def respond(request):
        if seen is not None:
            seen.append(str(request.url))
        return httpx.Response(status, content=content)

    return httpx.Client(transport=httpx.MockTransport(respond))


def test_reads_text_files_at_an_exact_commit():
    files = {"src/app.py": b"print(1)\r\nprint(2)\r\n", "README.md": "Café".encode()}
    document = read_github("https://github.com/me/shop", client(archive(files)))
    assert (document.name, document.version) == ("me/shop", COMMIT)
    assert [(s.name, s.text) for s in document.sections] == [
        ("src/app.py", "print(1)\nprint(2)\n"),
        ("README.md", "Café"),
    ]
    assert document.warning == ""


def test_says_what_it_did_not_read():
    files = {
        "main.py": b"x = 1",
        "logo.png": b"\x89PNG\x00",
        "node_modules/a/index.js": b"a",
        "package-lock.json": b"{}",
        ".env": b"KEY=1",
        "app.min.js": b"a" * 5000,
        "data.csv": b"1\n" * 200_000,
        "empty.py": b"",
    }
    document = read_github("https://github.com/me/shop", client(archive(files)))
    assert [section.name for section in document.sections] == ["main.py"]
    assert document.warning.startswith("6 files were not read:")


def test_links_inside_the_archive_are_not_followed():
    data = archive({"main.py": b"x = 1"}, link="/etc/passwd")
    document = read_github("https://github.com/me/shop", client(data))
    assert [section.name for section in document.sections] == ["main.py"]


@pytest.mark.parametrize(
    ("url", "ref"),
    [
        ("https://github.com/me/shop", "HEAD"),
        ("https://github.com/me/shop/", "HEAD"),
        ("https://github.com/me/shop.git", "HEAD"),
        ("https://github.com/me/shop/tree/v1.0", "v1.0"),
        ("https://github.com/me/shop/tree/feature/login", "feature%2Flogin"),
    ],
)
def test_understands_repository_addresses(url, ref):
    seen = []
    read_github(url, client(archive({"a.py": b"a"}), seen=seen))
    assert seen == [f"https://codeload.github.com/me/shop/tar.gz/{ref}"]


@pytest.mark.parametrize(
    "url",
    [
        "",
        "github.com/me/shop",
        "http://github.com/me/shop",
        "https://github.com/me",
        "https://github.com/me/..",
        "https://github.com.evil.example/me/shop",
        "https://github.com@evil.example/me/shop",
        "https://evil.example/https://github.com/me/shop",
        "https://github.com/me/shop/../../other",
        "https://github.com/me/shop?x=1",
    ],
)
def test_rejects_other_addresses(url):
    seen = []
    with pytest.raises(SourceError):
        read_github(url, client(seen=seen))
    assert seen == []


@pytest.mark.parametrize(
    ("content", "status", "message"),
    [
        (b"", 404, "not found"),
        (b"", 500, "500"),
        (b"not an archive", 200, "could not be read"),
        (archive({"a.py": b"a"})[:60], 200, "could not be read"),
        (archive({"a.py": b"a"}, commit=None), 200, "which commit"),
        (archive({"a.png": b"\x00"}), 200, "no readable"),
    ],
)
def test_explains_failures(content, status, message):
    with pytest.raises(SourceError, match=message):
        read_github("https://github.com/me/shop", client(content, status))


@pytest.mark.parametrize("limit", ["MAX_DOWNLOAD_BYTES", "MAX_UNPACKED_BYTES", "MAX_FILES"])
def test_enforces_limits(monkeypatch, limit):
    monkeypatch.setattr(github_reader, limit, 1)
    with pytest.raises(SourceError, match="too large|more than"):
        read_github("https://github.com/me/shop", client(archive({"a": b"abc", "b": b"abc"})))
