"""Read the main text of one public web page.

The danger here is that a user, or a redirect, could point Proofline at an address
only this computer can reach, such as a router page or a cloud metadata service. The
check is made at the moment of connecting, on the address actually being connected to.
Checking the host name earlier would not be enough, because a name can resolve to a
harmless address when checked and a private one a moment later.
"""

import hashlib
import ipaddress
import re
import socket
import ssl
import textwrap
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

import httpcore

from ingestion.document import Document, Section, SourceError, clean_text

MAX_BYTES = 5 * 1024 * 1024
MAX_REDIRECTS = 3
TIMEOUT_SECONDS = 15
LINE_WIDTH = 120

# IPv6 ranges that smuggle an IPv4 address inside them.
_TRANSLATED = [ipaddress.ip_network("64:ff9b::/96"), ipaddress.ip_network("2002::/16")]


def read_web(url: str) -> Document:
    url = url.strip()
    final_url, content_type, body = _fetch(url)
    text = body.decode(_charset(content_type), errors="replace")
    title = ""
    if "html" in content_type:
        title, text = html_to_text(text)
    text = clean_text(text).strip()
    if not text:
        raise SourceError("The page has no readable text. It may need JavaScript to load.")
    return Document(
        kind="web",
        name=(title or urlsplit(final_url).hostname)[:200],
        origin=final_url,
        version=hashlib.sha256(text.encode()).hexdigest(),
        sections=[Section("web page", text)],
    )


def _fetch(url: str) -> tuple[str, str, bytes]:
    timeout = dict.fromkeys(("connect", "read", "write", "pool"), TIMEOUT_SECONDS)
    headers = {"User-Agent": "Proofline", "Accept": "text/html, text/plain"}
    with httpcore.ConnectionPool(
        ssl_context=ssl.create_default_context(), network_backend=_PublicOnlyBackend()
    ) as pool:
        for _ in range(MAX_REDIRECTS + 1):
            _check_url(url)
            try:
                with pool.stream(
                    "GET", url, headers=headers, extensions={"timeout": timeout}
                ) as response:
                    fields = {
                        name.lower().decode(): value.decode("latin-1")
                        for name, value in response.headers
                    }
                    if response.status in {301, 302, 303, 307, 308} and "location" in fields:
                        url = urljoin(url, fields["location"])
                        continue
                    if response.status != 200:
                        raise SourceError(
                            f"The website answered with an error ({response.status})."
                        )
                    content_type = fields.get("content-type", "").lower()
                    if not content_type.startswith(
                        ("text/html", "text/plain", "application/xhtml+xml")
                    ):
                        raise SourceError("Only web pages and plain text can be read.")
                    if fields.get("content-encoding", "identity") != "identity":
                        raise SourceError("The website sent the page in an unsupported format.")
                    body = bytearray()
                    for part in response.iter_stream():
                        body += part
                        if len(body) > MAX_BYTES:
                            raise SourceError("The page is too large.")
                    return url, content_type, bytes(body)
            except (httpcore.NetworkError, httpcore.TimeoutException, httpcore.ProtocolError) as e:
                raise SourceError("The website could not be reached.") from e
    raise SourceError("The page redirects too many times.")


def _check_url(url: str) -> None:
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError as error:
        raise SourceError("This is not a valid web address.") from error
    if parts.scheme not in {"http", "https"} or not parts.hostname or not url.isascii():
        raise SourceError("Enter a full web address that starts with https://.")
    if parts.username is not None or port not in {None, 80, 443}:
        raise SourceError("Web addresses with a user name or an unusual port are not allowed.")
    if re.search(r"[\s\x00-\x1f\x7f]", url):
        raise SourceError("This is not a valid web address.")


class _PublicOnlyBackend(httpcore.SyncBackend):
    """Open network connections, but only to addresses on the public internet."""

    def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        try:
            found = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except OSError as error:
            raise SourceError("The website could not be found.") from error
        addresses = [entry[4][0] for entry in found]
        if not addresses or not all(is_public(address) for address in addresses):
            raise SourceError("This address is not on the public internet.")
        return super().connect_tcp(addresses[0], port, timeout, local_address, socket_options)


def is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address.partition("%")[0])
    ip = getattr(ip, "ipv4_mapped", None) or ip
    if ip.version == 6 and any(ip in network for network in _TRANSLATED):
        return False
    return ip.is_global and not ip.is_multicast


def _charset(content_type: str) -> str:
    match = re.search(r"charset=\"?([\w-]+)", content_type)
    try:
        "".encode(match[1])
    except (LookupError, TypeError):
        return "utf-8"
    return match[1]


def html_to_text(html: str) -> tuple[str, str]:
    """Return the page title and its readable text."""
    parser = _TextExtractor()
    parser.feed(html)
    parser.close()
    parser.end_block()
    return " ".join(parser.title.split()), "\n\n".join(parser.blocks)


class _TextExtractor(HTMLParser):
    IGNORED = {"script", "style", "noscript", "template", "svg", "nav", "footer", "aside", "form"}
    BLOCKS = set(
        "address article blockquote br dd div dl dt figcaption figure h1 h2 h3 h4 h5 h6 header hr"
        " li main ol p pre section table td th tr ul".split()
    )

    def __init__(self):
        super().__init__()
        self.title = ""
        self.blocks: list[str] = []
        self._current = ""
        self._ignored: list[str] = []  # the ignored tags we are inside
        self._in_title = False
        self._pre_depth = 0

    def handle_starttag(self, tag, attrs):
        if tag in self.IGNORED:
            self._ignored.append(tag)
        elif tag == "title":
            self._in_title = True
        elif tag in self.BLOCKS:
            if not (tag == "br" and self._pre_depth):
                self.end_block()
            self._pre_depth += tag == "pre"

    def handle_endtag(self, tag):
        if tag in self._ignored:
            # Also closes anything inside it that was left open.
            del self._ignored[self._ignored.index(tag) :]
        elif tag == "title":
            self._in_title = False
        elif tag in self.BLOCKS:
            self.end_block()
            if tag == "pre":
                self._pre_depth = max(0, self._pre_depth - 1)

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        elif not self._ignored:
            self._current += data

    def end_block(self):
        text = self._current
        self._current = ""
        if not text.strip():
            return
        if self._pre_depth:
            self.blocks.append(text.strip("\n"))
        else:
            # Pages have no lines of their own, so make some for citations to point to.
            lines = textwrap.wrap(
                " ".join(text.split()), LINE_WIDTH, break_long_words=False, break_on_hyphens=False
            )
            self.blocks.append("\n".join(lines))
