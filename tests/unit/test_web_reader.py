import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from ingestion import web_reader
from ingestion.document import SourceError
from ingestion.web_reader import _check_url, html_to_text, is_public, read_web

PAGE = """<!doctype html><html><head><title>Payment  guide</title><style>p{}</style></head><body>
<nav>Home About</nav><script>alert("x")</script>
<h1>Payments</h1><p>Orders are <b>verified</b> on
the server.</p><ul><li>One<li>Two</ul><pre>if paid:
    ship()</pre><footer>Copyright</footer></body></html>"""


def test_keeps_the_text_and_drops_the_decoration():
    title, text = html_to_text(PAGE)
    assert title == "Payment guide"
    assert text == (
        "Payments\n\nOrders are verified on the server.\n\nOne\n\nTwo\n\nif paid:\n    ship()"
    )


def test_long_paragraphs_get_lines_to_cite():
    _, text = html_to_text(f"<p>{'word ' * 100}</p>")
    assert text.count("\n") > 2


@pytest.mark.parametrize("html", ["", "<", "<p", "</nav></nav>text", "<nav><div>x</nav>y", "<pre>"])
def test_survives_broken_html(html):
    html_to_text(html)


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "10.0.0.1",
        "172.16.0.1",
        "192.168.1.1",
        "169.254.169.254",  # cloud metadata
        "100.64.0.1",
        "0.0.0.0",
        "224.0.0.1",
        "::1",
        "::",
        "fe80::1%eth0",
        "fc00::1",
        "::ffff:127.0.0.1",
        "64:ff9b::7f00:1",
        "2002:7f00:1::",
    ],
)
def test_private_addresses_are_not_public(address):
    assert not is_public(address)


def test_ordinary_addresses_are_public():
    assert is_public("93.184.216.34")
    assert is_public("2606:2800:220:1:248:1893:25c8:1946")


@pytest.mark.parametrize(
    "url",
    [
        "",
        "example.com",
        "file:///etc/passwd",
        "ftp://example.com",
        "https://",
        "https://user:pass@example.com",
        "https://example.com:22",
        "https://example.com:99999",
        "https://exa mple.com",
        "https://example.com/\r\nX: y",
        "https://[::1",
    ],
)
def test_rejects_unusual_addresses(url):
    with pytest.raises(SourceError):
        _check_url(url)


@pytest.mark.parametrize(
    "url", ["http://127.0.0.1/", "http://localhost/", "http://[::1]/", "http://2130706433/"]
)
def test_will_not_connect_to_this_computer(url):
    with pytest.raises(SourceError, match="not on the public internet|could not be found"):
        read_web(url)


@pytest.fixture
def website(monkeypatch):
    """A real local web server. Only the address and port rules are relaxed to reach it."""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            status, headers, body = pages[self.path]
            self.send_response(status)
            for name, value in headers.items():
                self.send_header(name, value)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    pages = {}
    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
    monkeypatch.setattr(web_reader, "is_public", lambda address: address == "127.0.0.1")
    monkeypatch.setattr(web_reader, "_check_url", lambda url: None)
    yield pages, f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


HTML = {"Content-Type": "text/html; charset=iso-8859-1"}


def test_reads_a_page_after_a_redirect(website):
    pages, address = website
    pages["/old"] = (302, {"Location": "/new"}, b"")
    pages["/new"] = (200, HTML, "<title>T</title><p>Café</p>".encode("latin-1"))
    document = read_web(f"{address}/old")
    assert (document.name, document.origin) == ("T", f"{address}/new")
    assert document.sections[0].text == "Café"


def test_a_redirect_cannot_lead_inside(website):
    pages, address = website
    pages["/"] = (302, {"Location": "http://127.0.0.2/admin"}, b"")
    with pytest.raises(SourceError, match="public internet"):
        read_web(address + "/")


@pytest.mark.parametrize(
    ("response", "message"),
    [
        ((302, {"Location": "/"}, b""), "too many times"),
        ((404, HTML, b""), "404"),
        ((200, {"Content-Type": "application/zip"}, b"x"), "Only web pages"),
        ((200, {**HTML, "Content-Encoding": "gzip"}, b"x"), "unsupported format"),
        ((200, HTML, b"<script>app()</script>"), "no readable text"),
        ((200, HTML, b"x" * 200), "too large"),
    ],
)
def test_explains_failures(website, monkeypatch, response, message):
    pages, address = website
    monkeypatch.setattr(web_reader, "MAX_BYTES", 100)
    pages["/"] = response
    with pytest.raises(SourceError, match=message):
        read_web(address + "/")
