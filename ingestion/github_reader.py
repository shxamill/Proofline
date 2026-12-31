"""Read the text files of a public GitHub repository at one exact commit.

The whole repository is fetched as a single archive and read in memory. Nothing is
written to disk and nothing in it is ever run.
"""

import io
import re
import tarfile
from collections import Counter
from pathlib import PurePosixPath
from urllib.parse import quote

import httpx

from ingestion.document import Document, Section, SourceError, clean_text

MAX_DOWNLOAD_BYTES = 50 * 1024 * 1024
MAX_UNPACKED_BYTES = 300 * 1024 * 1024
MAX_FILE_BYTES = 300 * 1024
MAX_FILES = 3000
MAX_LINE_CHARS = 2000  # longer lines mean generated or minified code

_REPOSITORY_URL = re.compile(
    r"https://github\.com/(?P<owner>[A-Za-z0-9-]{1,39})/(?P<repo>[A-Za-z0-9._-]{1,100}?)"
    r"(?:\.git)?(?:/tree/(?P<ref>[^?#\s]{1,200}?))?/?"
)
_SKIPPED_FOLDERS = {"node_modules", "vendor", "dist", "build", ".venv", "venv", "__pycache__"}
_SKIPPED_FILES = {
    "package-lock.json",
    "yarn.lock",
    "pnpm-lock.yaml",
    "poetry.lock",
    "uv.lock",
    "Cargo.lock",
    "composer.lock",
    "go.sum",
    ".env",  # should never be published, so do not spread it further
}


def read_github(url: str, client: httpx.Client | None = None) -> Document:
    """Fetch a repository, or one branch, tag or commit of it (".../tree/<name>")."""
    match = _REPOSITORY_URL.fullmatch(url.strip())
    if not match or match["repo"] in {".", ".."}:
        raise SourceError("Enter a repository address like https://github.com/owner/repository.")
    owner, repo = match["owner"], match["repo"]
    archive = _download(owner, repo, match["ref"] or "HEAD", client or httpx.Client(timeout=30))
    commit, sections, skipped = _read_archive(archive)
    if not sections:
        raise SourceError("The repository has no readable text files.")
    return Document(
        kind="github",
        name=f"{owner}/{repo}",
        origin=f"https://github.com/{owner}/{repo}",
        version=commit,
        sections=sections,
        warning=_describe(skipped),
    )


def _download(owner: str, repo: str, ref: str, client: httpx.Client) -> bytes:
    url = f"https://codeload.github.com/{owner}/{repo}/tar.gz/{quote(ref, safe='')}"
    data = bytearray()
    try:
        with client, client.stream("GET", url) as response:
            if response.status_code == 404:
                raise SourceError("Repository or branch not found. Private ones are not supported.")
            if response.status_code != 200:
                raise SourceError(f"GitHub answered with an error ({response.status_code}).")
            for part in response.iter_bytes():
                data += part
                if len(data) > MAX_DOWNLOAD_BYTES:
                    raise SourceError("The repository is too large.")
    except httpx.HTTPError as error:
        raise SourceError("GitHub could not be reached.") from error
    return bytes(data)


def _read_archive(data: bytes) -> tuple[str, list[Section], Counter]:
    sections = []
    skipped = Counter()
    unpacked = 0
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r|gz") as archive:
            for member in archive:
                unpacked += member.size
                if unpacked > MAX_UNPACKED_BYTES:
                    raise SourceError("The repository is too large.")
                if not member.isfile():
                    continue
                # Every path starts with a folder that GitHub adds, such as "repo-1a2b3c/".
                path = member.name.partition("/")[2]
                reason = _reason_to_skip(path, member.size)
                text = None if reason else _decode(archive.extractfile(member).read())
                if reason or text is None:
                    skipped[reason or "not readable text"] += 1
                elif text.strip():
                    if len(sections) == MAX_FILES:
                        raise SourceError(f"The repository has more than {MAX_FILES} text files.")
                    sections.append(Section(path, text))
            # Git records the commit in the archive itself, so it is always the
            # commit of the files we actually received.
            commit = archive.pax_headers.get("comment", "")
    except (tarfile.TarError, EOFError, OSError) as error:
        raise SourceError("The repository archive could not be read.") from error
    if not re.fullmatch(r"[0-9a-f]{40,64}", commit):
        raise SourceError("The repository archive does not say which commit it is.")
    return commit, sections, skipped


def _reason_to_skip(path: str, size: int) -> str:
    parts = PurePosixPath(path)
    if _SKIPPED_FOLDERS & set(parts.parts[:-1]):
        return "in dependency or build folders"
    if parts.name in _SKIPPED_FILES:
        return "lock or secret files"
    if size > MAX_FILE_BYTES:
        return "too large"
    return ""


def _decode(data: bytes) -> str | None:
    if b"\x00" in data:
        return None
    try:
        text = clean_text(data.decode("utf-8-sig"))
    except UnicodeDecodeError:
        return None
    if any(len(line) > MAX_LINE_CHARS for line in text.split("\n")):
        return None
    return text


def _describe(skipped: Counter) -> str:
    if not skipped:
        return ""
    reasons = ", ".join(f"{count} {reason}" for reason, count in skipped.most_common())
    return f"{skipped.total()} files were not read: {reasons}."
