"""Tests for the content fetcher module."""

from __future__ import annotations

import socket
from collections.abc import Iterator
from contextlib import contextmanager
from unittest.mock import MagicMock

import httpx
import pytest

from secondbrain.ingestion import fetcher
from secondbrain.ingestion.fetcher import (
    MAX_REDIRECTS,
    BlockedURLError,
    ContentType,
    FetchedContent,
    check_public_url,
    detect_content_type,
    fetch_content,
)


class TestDetectContentType:
    def test_youtube_url(self) -> None:
        assert detect_content_type("https://www.youtube.com/watch?v=abc123") == ContentType.YOUTUBE

    def test_youtube_short_url(self) -> None:
        assert detect_content_type("https://youtu.be/abc123") == ContentType.YOUTUBE

    def test_youtube_shorts_url(self) -> None:
        assert detect_content_type("https://www.youtube.com/shorts/abc123") == ContentType.YOUTUBE

    def test_youtube_embed_url(self) -> None:
        assert detect_content_type("https://www.youtube.com/embed/abc123") == ContentType.YOUTUBE

    def test_pdf_url(self) -> None:
        assert detect_content_type("https://arxiv.org/pdf/2301.00001.pdf") == ContentType.PDF

    def test_web_article_url(self) -> None:
        assert detect_content_type("https://example.com/blog/post") == ContentType.WEB_ARTICLE

    def test_web_article_no_extension(self) -> None:
        assert (
            detect_content_type("https://news.ycombinator.com/item?id=12345")
            == ContentType.WEB_ARTICLE
        )

    def test_invalid_url_raises(self) -> None:
        with pytest.raises(ValueError, match="Invalid URL"):
            detect_content_type("not-a-url")

    def test_non_http_url_raises(self) -> None:
        with pytest.raises(ValueError, match="Only HTTP"):
            detect_content_type("ftp://example.com/file")

    def test_http_scheme_accepted(self) -> None:
        assert detect_content_type("http://example.com/article") == ContentType.WEB_ARTICLE

    def test_pdf_query_param_not_matched(self) -> None:
        # PDF detection is based on path, not query params
        assert (
            detect_content_type("https://example.com/download?file=report.pdf")
            == ContentType.WEB_ARTICLE
        )


class TestFetchedContent:
    def test_creation(self) -> None:
        content = FetchedContent(
            source_url="https://example.com",
            title="Test Article",
            content_type=ContentType.WEB_ARTICLE,
            raw_text="Hello world",
            metadata={"author": "Test"},
        )
        assert content.source_url == "https://example.com"
        assert content.title == "Test Article"
        assert content.content_type == ContentType.WEB_ARTICLE
        assert content.raw_text == "Hello world"
        assert content.metadata == {"author": "Test"}

    def test_char_count(self) -> None:
        text = "Hello world"
        content = FetchedContent(
            source_url="https://example.com",
            title="Test",
            content_type=ContentType.WEB_ARTICLE,
            raw_text=text,
            metadata={},
        )
        assert content.char_count == len(text)

    def test_char_count_empty(self) -> None:
        content = FetchedContent(
            source_url="https://example.com",
            title="Test",
            content_type=ContentType.WEB_ARTICLE,
            raw_text="",
            metadata={},
        )
        assert content.char_count == 0

    def test_default_metadata(self) -> None:
        content = FetchedContent(
            source_url="https://example.com",
            title="Test",
            content_type=ContentType.PDF,
            raw_text="content",
            metadata={},
        )
        assert content.metadata == {}


# ---------------------------------------------------------------------------
# SSRF guard (spec 009)
# ---------------------------------------------------------------------------

_PUBLIC = "93.184.215.14"
_HTML = b"<html><head><title>Post</title></head><body><article><p>Hello world.</p></article></body></html>"


def _addrinfo(address: str) -> tuple:
    family = socket.AF_INET6 if ":" in address else socket.AF_INET
    sockaddr = (address, 443, 0, 0) if family == socket.AF_INET6 else (address, 443)
    return (family, socket.SOCK_STREAM, 6, "", sockaddr)


class FakeNet:
    """A fake resolver plus a fake httpx.get that records every request."""

    def __init__(self, dns: dict[str, list[str]], routes: dict[str, httpx.Response]) -> None:
        self.dns = dns
        self.routes = routes
        self.requests: list[tuple[str, bool]] = []
        # url -> (headers, wire bytes): served undecoded, e.g. a gzip body.
        self.raw: dict[str, tuple[dict[str, str], bytes]] = {}
        self.sent_headers: list[dict[str, str]] = []

    def getaddrinfo(self, host: str, _port: int, *_args: object, **_kwargs: object) -> list[tuple]:
        if host not in self.dns:
            raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")
        return [_addrinfo(a) for a in self.dns[host]]

    @contextmanager
    def stream(
        self,
        method: str,
        url: str,
        *,
        follow_redirects: bool = False,
        headers: dict[str, str] | None = None,
        **_kwargs: object,
    ) -> Iterator[httpx.Response]:
        assert method == "GET"
        self.requests.append((url, follow_redirects))
        self.sent_headers.append(headers or {})
        if url in self.raw:
            headers, wire = self.raw[url]
            yield httpx.Response(
                200,
                headers=headers,
                stream=httpx.ByteStream(wire),
                request=httpx.Request("GET", url),
            )
            return
        template = self.routes[url]
        yield httpx.Response(
            template.status_code,
            headers=template.headers,
            content=template.content,
            request=httpx.Request("GET", url),
        )


@pytest.fixture
def net(monkeypatch: pytest.MonkeyPatch) -> FakeNet:
    fake = FakeNet({"example.com": [_PUBLIC]}, {})
    monkeypatch.setattr(fetcher.socket, "getaddrinfo", fake.getaddrinfo)
    monkeypatch.setattr(fetcher.httpx, "stream", fake.stream)
    return fake


def _redirect(status: int, location: str) -> httpx.Response:
    return httpx.Response(status, headers={"location": location})


class TestSSRFGuard:
    def test_public_url_fetched_once_without_auto_redirects(self, net: FakeNet) -> None:
        net.routes["https://example.com/post"] = httpx.Response(200, content=_HTML)
        result = fetch_content("https://example.com/post")
        assert "Hello world." in result.raw_text
        assert net.requests == [("https://example.com/post", False)]

    @pytest.mark.parametrize(
        "address",
        [
            "127.0.0.1",
            "10.0.0.5",
            "192.168.1.10",
            "169.254.169.254",
            "100.100.100.100",
            "::1",
            "fe80::1",
            "::ffff:127.0.0.1",
            "64:ff9b::7f00:1",
            "::7f00:1",
            "2002:7f00:1::1",
            "64:ff9b:1::a00:5",
            "2001::1",
            "fec0::1",
        ],
    )
    def test_non_public_host_refused_before_any_request(self, net: FakeNet, address: str) -> None:
        net.dns["internal.test"] = [address]
        with pytest.raises(BlockedURLError, match=r"^blocked: non-public address"):
            fetch_content("https://internal.test/page")
        assert net.requests == []

    def test_one_private_address_among_several_is_enough(self, net: FakeNet) -> None:
        net.dns["mixed.test"] = [_PUBLIC, "10.0.0.5"]
        with pytest.raises(BlockedURLError):
            fetch_content("https://mixed.test/page")
        assert net.requests == []

    def test_literal_ip_url_checked(self, net: FakeNet) -> None:
        net.dns["127.0.0.1"] = ["127.0.0.1"]
        with pytest.raises(BlockedURLError):
            check_public_url("http://127.0.0.1:8000/api/v1/health")

    def test_unicode_host_resolved_as_the_idna_name_httpx_connects_to(self, net: FakeNet) -> None:
        idna_host = httpx.URL("https://faß.test/").raw_host.decode("ascii")
        assert idna_host.startswith("xn--")  # IDNA 2008; IDNA 2003 would give "fass.test"
        net.dns[idna_host] = ["127.0.0.1"]
        net.dns["fass.test"] = [_PUBLIC]
        with pytest.raises(BlockedURLError):
            fetch_content("https://faß.test/page")
        assert net.requests == []

    def test_redirect_to_non_public_host_refused(self, net: FakeNet) -> None:
        net.dns["127.0.0.1"] = ["127.0.0.1"]
        net.routes["https://example.com/go"] = _redirect(302, "http://127.0.0.1:8000/api/v1/health")
        with pytest.raises(BlockedURLError):
            fetch_content("https://example.com/go")
        assert net.requests == [("https://example.com/go", False)]

    def test_public_relative_redirect_followed_by_hand(self, net: FakeNet) -> None:
        net.routes["https://example.com/start"] = _redirect(301, "/final")
        net.routes["https://example.com/final"] = httpx.Response(200, content=_HTML)
        result = fetch_content("https://example.com/start")
        assert result.metadata["final_url"] == "https://example.com/final"
        assert [u for u, _ in net.requests] == [
            "https://example.com/start",
            "https://example.com/final",
        ]

    def test_redirect_loop_stops(self, net: FakeNet) -> None:
        net.routes["https://example.com/loop"] = _redirect(302, "https://example.com/loop")
        with pytest.raises(ValueError, match="too many redirects"):
            fetch_content("https://example.com/loop")
        assert len(net.requests) == MAX_REDIRECTS + 1

    def test_redirect_to_file_scheme_refused(self, net: FakeNet) -> None:
        net.routes["https://example.com/f"] = _redirect(302, "file:///etc/passwd")
        with pytest.raises(ValueError, match="Only HTTP/HTTPS"):
            fetch_content("https://example.com/f")
        assert len(net.requests) == 1

    def test_unresolvable_host(self, net: FakeNet) -> None:
        with pytest.raises(ValueError, match="cannot resolve"):
            fetch_content("https://nowhere.invalid/x")
        assert net.requests == []

    def test_pdf_goes_through_guard(self, net: FakeNet) -> None:
        net.dns["files.test"] = ["127.0.0.1"]
        with pytest.raises(BlockedURLError):
            fetch_content("https://files.test/paper.pdf")
        assert net.requests == []

    def test_youtube_subtitle_goes_through_guard(
        self, net: FakeNet, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import yt_dlp  # type: ignore[import-untyped]

        info = {
            "title": "Video",
            "description": "fallback description",
            "subtitles": {"en": [{"ext": "vtt", "url": "http://subs.test/s.vtt"}]},
        }

        class FakeYDL:
            def __init__(self, _opts: object) -> None:
                pass

            def __enter__(self) -> FakeYDL:
                return self

            def __exit__(self, *_exc: object) -> None:
                return None

            def extract_info(self, _url: str, download: bool = False) -> dict:  # noqa: ARG002 - yt-dlp's keyword
                return info

        monkeypatch.setattr(yt_dlp, "YoutubeDL", FakeYDL)
        net.dns["subs.test"] = ["127.0.0.1"]
        result = fetch_content("https://www.youtube.com/watch?v=abc")
        assert net.requests == []
        assert result.raw_text == "fallback description"


class TestSSRFGuardReviewFixes:
    @pytest.mark.parametrize("address", ["64:ff9b::808:808", "2606:4700::1111"])
    def test_public_ipv6_forms_pass(self, net: FakeNet, address: str) -> None:
        net.dns["v6.test"] = [address]
        check_public_url("https://v6.test/")

    def test_malformed_redirect_location_is_a_value_error(self, net: FakeNet) -> None:
        net.routes["https://example.com/bad"] = _redirect(302, "http://[::1")
        with pytest.raises(ValueError, match="invalid redirect location"):
            fetch_content("https://example.com/bad")

    def test_blocked_subtitle_is_logged(
        self, net: FakeNet, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        import yt_dlp  # type: ignore[import-untyped]

        info = {
            "title": "Video",
            "description": "fallback",
            "subtitles": {"en": [{"ext": "vtt", "url": "http://subs.test/s.vtt"}]},
        }
        fake_ydl = MagicMock()
        fake_ydl.return_value.__enter__.return_value.extract_info.return_value = info
        monkeypatch.setattr(yt_dlp, "YoutubeDL", fake_ydl)
        net.dns["subs.test"] = ["127.0.0.1"]
        with caplog.at_level("WARNING", logger="secondbrain.ingestion.fetcher"):
            result = fetch_content("https://www.youtube.com/watch?v=abc")
        assert result.raw_text == "fallback"
        assert any(
            "Subtitle fetch skipped" in r.getMessage() and "blocked" in r.getMessage()
            for r in caplog.records
        )


def test_an_empty_page_gets_a_readable_error(net: FakeNet) -> None:
    net.routes["https://example.com/wall"] = httpx.Response(202, content=b"")
    with pytest.raises(ValueError, match=r"empty page \(HTTP 202\); it probably blocks"):
        fetch_content("https://example.com/wall")


class TestFetchLimits:
    """Code review fixes (spec 009): size cap, whole-fetch deadline, yt-dlp extractor pin."""

    def test_a_declared_oversize_body_is_refused_before_reading(self, net: FakeNet) -> None:
        net.routes["https://example.com/big"] = httpx.Response(
            200, headers={"content-length": str(fetcher.MAX_HTML_BYTES + 1)}, content=b"x"
        )
        with pytest.raises(ValueError, match="Response too large"):
            fetch_content("https://example.com/big")

    def test_an_undeclared_oversize_body_is_cut_off(
        self, net: FakeNet, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(fetcher, "MAX_HTML_BYTES", 10)
        net.raw["https://example.com/big"] = ({}, b"y" * 11)  # no Content-Length
        with pytest.raises(ValueError, match="over 10 bytes"):
            fetch_content("https://example.com/big")

    def test_the_pdf_cap_applies_while_streaming(
        self, net: FakeNet, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(fetcher, "MAX_PDF_BYTES", 10)
        net.routes["https://example.com/a.pdf"] = httpx.Response(200, content=b"%PDF" * 5)
        with pytest.raises(ValueError, match="Response too large"):
            fetch_content("https://example.com/a.pdf")

    @staticmethod
    def _clock(monkeypatch: pytest.MonkeyPatch, *readings: float) -> None:
        """Drive fetcher._monotonic: the given readings, then the last one forever."""
        values = list(readings)
        monkeypatch.setattr(
            fetcher, "_monotonic", lambda: values.pop(0) if len(values) > 1 else values[0]
        )

    def test_a_fetch_past_the_deadline_is_abandoned(
        self, net: FakeNet, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # start, hop check, then the first body chunk lands past the deadline
        self._clock(monkeypatch, 0.0, 0.0, fetcher.FETCH_DEADLINE + 1)
        net.routes["https://example.com/slow"] = httpx.Response(200, content=_HTML)
        with pytest.raises(ValueError, match="longer than"):
            fetch_content("https://example.com/slow")

    def test_slow_redirect_hops_hit_the_deadline(
        self, net: FakeNet, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # start, first hop in time, second hop past the deadline
        self._clock(monkeypatch, 0.0, 0.0, fetcher.FETCH_DEADLINE + 1)
        net.routes["https://example.com/a"] = _redirect(302, "https://example.com/b")
        net.routes["https://example.com/b"] = httpx.Response(200, content=_HTML)
        with pytest.raises(ValueError, match="longer than"):
            fetch_content("https://example.com/a")
        assert [u for u, _ in net.requests] == ["https://example.com/a"]

    def test_only_bounded_encodings_are_requested(self, net: FakeNet) -> None:
        net.routes["https://example.com/post"] = httpx.Response(200, content=_HTML)
        fetch_content("https://example.com/post")
        assert net.sent_headers[0]["Accept-Encoding"] == "gzip, deflate"

    @pytest.mark.parametrize("encoding", ["br", "zstd", "gzip, br", "gzip, gzip", "deflate, gzip"])
    def test_an_unbounded_encoding_is_refused_unread(self, net: FakeNet, encoding: str) -> None:
        net.raw["https://example.com/bomb"] = ({"content-encoding": encoding}, b"\x00" * 64)
        with pytest.raises(ValueError, match="Refused Content-Encoding"):
            fetch_content("https://example.com/bomb")

    def test_a_gzip_body_is_decoded_once(self, net: FakeNet) -> None:
        import gzip

        net.raw["https://example.com/gz"] = ({"content-encoding": "gzip"}, gzip.compress(_HTML))
        assert "Hello world." in fetch_content("https://example.com/gz").raw_text

    def test_yt_dlp_may_only_use_its_youtube_extractor(
        self, net: FakeNet, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import yt_dlp  # type: ignore[import-untyped]

        fake_ydl = MagicMock()
        fake_ydl.return_value.__enter__.return_value.extract_info.return_value = {"title": "V"}
        monkeypatch.setattr(yt_dlp, "YoutubeDL", fake_ydl)
        fetch_content("https://youtu.be/abc")
        assert fake_ydl.call_args.args[0]["allowed_extractors"] == ["youtube"]
        assert net.requests == []
