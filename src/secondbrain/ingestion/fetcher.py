"""Content fetcher: extract plain text from web articles, YouTube, and PDFs."""

from __future__ import annotations

import ipaddress
import logging
import re
import socket
import tempfile
import time
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from urllib.parse import urlparse

import httpx

MAX_HTML_BYTES = 5 * 1024 * 1024  # 5 MB
MAX_PDF_BYTES = 10 * 1024 * 1024  # 10 MB
MAX_SUBTITLE_BYTES = 5 * 1024 * 1024  # 5 MB
FETCH_TIMEOUT = 30.0  # per connect/read operation
FETCH_DEADLINE = 90.0  # whole fetch, all redirect hops included
YOUTUBE_TIMEOUT = 60.0
MAX_REDIRECTS = 5
# Only encodings whose expansion is bounded per chunk (zlib, ~1000:1). Brotli and zstd
# can turn a few hundred bytes into GBs inside a single decode, past any size cap.
_ACCEPT_ENCODING = "gzip, deflate"
_ALLOWED_ENCODINGS = frozenset({"", "identity", "gzip", "x-gzip", "deflate"})

logger = logging.getLogger(__name__)
_monotonic = time.monotonic  # module alias, so tests can drive the clock

_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/120.0.0.0 Safari/537.36"
)

_YOUTUBE_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com"}
_YOUTUBE_SHORT_HOST = "youtu.be"
_YOUTUBE_PATH_PREFIXES = ("/shorts/", "/embed/")


class ContentType(StrEnum):
    WEB_ARTICLE = "web_article"
    YOUTUBE = "youtube"
    PDF = "pdf"


@dataclass
class FetchedContent:
    source_url: str
    title: str
    content_type: ContentType
    raw_text: str
    metadata: dict[str, object] = field(default_factory=dict)

    @property
    def char_count(self) -> int:
        return len(self.raw_text)


class BlockedURLError(ValueError):
    """The URL's host resolves to a non-public address (SSRF guard, spec 009)."""


_NAT64 = ipaddress.IPv6Network("64:ff9b::/96")
_IPV4_COMPATIBLE = ipaddress.IPv6Network("::/96")
# Deprecated site-local IPv6; `ipaddress` still calls it global, but it is a LAN range.
_SITE_LOCAL = ipaddress.IPv6Network("fec0::/10")


def _embedded_ipv4(ip: ipaddress.IPv6Address) -> ipaddress.IPv4Address | None:
    """The IPv4 address an IPv6 form wraps (mapped, NAT64, IPv4-compatible), if any.

    6to4 (2002::/16) needs no unwrap: `ipaddress` already treats it as non-global.
    """
    if ip.ipv4_mapped is not None:
        return ip.ipv4_mapped
    if ip in _NAT64 or ip in _IPV4_COMPATIBLE:
        return ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
    return None


def _is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%", 1)[0])  # drop an IPv6 scope id
    if not ip.is_global:
        return False
    if isinstance(ip, ipaddress.IPv6Address):
        if ip in _SITE_LOCAL:
            return False
        embedded = _embedded_ipv4(ip)
        if embedded is not None:
            return embedded.is_global
    return True


def check_public_url(url: str) -> None:
    """Refuse a URL unless it is http(s) and every address its host resolves to is public.

    Loopback, private, link-local, CGNAT (including the tailnet), reserved and multicast
    addresses are all non-global. DNS rebinding between this check and the connect is an
    accepted gap (spec 009).

    Raises:
        BlockedURLError: If any resolved address is not public.
        ValueError: If the URL is not http(s) or the host cannot be resolved.
    """
    # Parse with httpx, not urlparse: the guard must resolve exactly the ASCII (IDNA 2008)
    # host httpx will connect to, or a Unicode hostname could be checked as one name and
    # fetched as another.
    try:
        parsed = httpx.URL(url)
    except httpx.InvalidURL as exc:
        raise ValueError(f"Invalid URL: {url!r}") from exc
    if parsed.scheme not in ("http", "https") or not parsed.raw_host:
        raise ValueError(f"Only HTTP/HTTPS URLs are supported: {url!r}")
    host = parsed.raw_host.decode("ascii")
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError) as exc:
        raise ValueError(f"cannot resolve host {host!r}") from exc
    addresses = {str(info[4][0]) for info in infos}
    if not addresses:
        raise ValueError(f"cannot resolve host {host!r}")
    for address in sorted(addresses):
        if not _is_public(address):
            raise BlockedURLError(f"blocked: non-public address {address} for host {host!r}")


def _safe_get(url: str, *, timeout: float, max_bytes: int) -> httpx.Response:
    """GET with redirects followed by hand, checking every hop with check_public_url.

    The body is streamed and refused past `max_bytes` (a declared Content-Length is
    refused before reading), redirect bodies are never read, and the whole fetch has
    a FETCH_DEADLINE so a server that drips bytes can't hold the thread.

    Raises:
        BlockedURLError / ValueError: as check_public_url, plus too large, too slow,
            too many redirects or an invalid redirect Location.
        httpx.HTTPError: On network errors.
    """
    deadline = _monotonic() + FETCH_DEADLINE
    current = url
    for _ in range(MAX_REDIRECTS + 1):
        _check_deadline(deadline)
        check_public_url(current)
        with httpx.stream(
            "GET",
            current,
            follow_redirects=False,
            timeout=timeout,
            headers={"User-Agent": _USER_AGENT, "Accept-Encoding": _ACCEPT_ENCODING},
        ) as response:
            if response.is_redirect:
                try:
                    current = str(response.url.join(response.headers["location"]))
                except httpx.InvalidURL as exc:
                    raise ValueError(f"invalid redirect location from {current!r}") from exc
                continue
            return _read_capped(response, max_bytes, deadline)
    raise ValueError(f"too many redirects (more than {MAX_REDIRECTS}) fetching {url!r}")


def _check_deadline(deadline: float) -> None:
    if _monotonic() > deadline:
        raise ValueError(f"Fetch took longer than {FETCH_DEADLINE:.0f}s")


def _read_capped(response: httpx.Response, max_bytes: int, deadline: float) -> httpx.Response:
    """Read a streamed body into a plain Response, within the size cap and deadline.

    The deadline is checked per hop and per chunk. httpx has no total timeout, so a
    server dripping its *headers* is bounded only by the per-read FETCH_TIMEOUT (an
    accepted limit, spec 009).
    """
    # A list, not a set: stacked layers ("gzip, gzip") each multiply the expansion.
    tokens = [e.strip().lower() for e in response.headers.get("content-encoding", "").split(",")]
    layers = [e for e in tokens if e not in ("", "identity")]
    if not set(tokens) <= _ALLOWED_ENCODINGS or len(layers) > 1:
        raise ValueError(
            f"Refused Content-Encoding {response.headers['content-encoding']!r} "
            "(only a single gzip/deflate layer is accepted)"
        )
    declared = response.headers.get("content-length")
    if declared is not None and declared.isdigit() and int(declared) > max_bytes:
        raise ValueError(f"Response too large: {declared} bytes (max {max_bytes})")
    body = bytearray()
    for chunk in response.iter_bytes():
        body.extend(chunk)
        if len(body) > max_bytes:
            raise ValueError(f"Response too large: over {max_bytes} bytes")
        _check_deadline(deadline)
    # iter_bytes already decoded any Content-Encoding, so drop the wire-level headers.
    headers = [
        (k, v)
        for k, v in response.headers.multi_items()
        if k.lower() not in ("content-encoding", "content-length", "transfer-encoding")
    ]
    return httpx.Response(
        response.status_code, headers=headers, content=bytes(body), request=response.request
    )


def detect_content_type(url: str) -> ContentType:
    """Detect the content type of a URL.

    Raises:
        ValueError: If the URL is invalid or uses a non-HTTP scheme.
    """
    try:
        parsed = urlparse(url)
    except Exception as exc:
        raise ValueError(f"Invalid URL: {url!r}") from exc

    if not parsed.scheme or not parsed.netloc:
        raise ValueError(f"Invalid URL: {url!r}")

    if parsed.scheme not in ("http", "https"):
        raise ValueError(f"Only HTTP/HTTPS URLs are supported, got scheme: {parsed.scheme!r}")

    host = parsed.netloc.lower()
    path = parsed.path.lower()

    # YouTube detection
    if host in _YOUTUBE_HOSTS:
        if "/watch" in path:
            return ContentType.YOUTUBE
        for prefix in _YOUTUBE_PATH_PREFIXES:
            if path.startswith(prefix):
                return ContentType.YOUTUBE
    if host == _YOUTUBE_SHORT_HOST:
        return ContentType.YOUTUBE

    # PDF detection — path must end with .pdf
    if path.endswith(".pdf"):
        return ContentType.PDF

    return ContentType.WEB_ARTICLE


def fetch_web_article(url: str) -> FetchedContent:
    """Fetch and extract a web article as Markdown text.

    Raises:
        ValueError: If the response exceeds MAX_HTML_BYTES.
        httpx.HTTPError: On network errors.
    """
    from bs4 import BeautifulSoup
    from markdownify import markdownify
    from readability import Document

    response = _safe_get(url, timeout=FETCH_TIMEOUT, max_bytes=MAX_HTML_BYTES)
    response.raise_for_status()

    if not response.content.strip():
        # Bot walls (ESPN answers 202 with no body) would otherwise surface as lxml's
        # opaque "Document is empty".
        raise ValueError(
            f"The site returned an empty page (HTTP {response.status_code}); "
            "it probably blocks automated fetching"
        )

    html = response.text
    doc = Document(html)
    title = doc.title()
    readable_html = doc.summary()

    # Strip unwanted tags before converting to markdown
    soup = BeautifulSoup(readable_html, "html.parser")
    for tag in soup.find_all(["img", "script", "style"]):
        tag.decompose()

    markdown = markdownify(str(soup), heading_style="ATX", strip=["a"])

    # Clean up excessive blank lines
    markdown = re.sub(r"\n{3,}", "\n\n", markdown).strip()

    return FetchedContent(
        source_url=url,
        title=title or "",
        content_type=ContentType.WEB_ARTICLE,
        raw_text=markdown,
        metadata={"final_url": str(response.url)},
    )


def _parse_vtt(vtt_text: str) -> str:
    """Parse a VTT subtitle file into plain text.

    Strips timestamps, HTML tags, deduplicates consecutive identical lines,
    and joins with spaces.
    """
    lines: list[str] = []
    prev_line = ""

    for raw_line in vtt_text.splitlines():
        line = raw_line.strip()

        # Skip VTT header, blank lines, and timestamp lines
        if not line:
            continue
        if line.startswith("WEBVTT"):
            continue
        if re.match(r"^\d{2}:\d{2}[:\.]", line):
            continue
        if "-->" in line:
            continue
        # Skip cue identifiers (pure digit lines or NOTE blocks)
        if line.isdigit():
            continue
        if line.startswith("NOTE"):
            continue

        # Strip HTML tags
        line = re.sub(r"<[^>]+>", "", line).strip()

        if not line:
            continue

        # Deduplicate consecutive identical lines
        if line != prev_line:
            lines.append(line)
            prev_line = line

    return " ".join(lines)


def fetch_youtube_transcript(url: str) -> FetchedContent:
    """Fetch a YouTube video's transcript (or description as fallback).

    Raises:
        ValueError: On download errors or unsupported videos.
    """
    import yt_dlp  # type: ignore[import-untyped]

    ydl_opts: dict[str, object] = {
        "quiet": True,
        "skip_download": True,
        "writesubtitles": True,
        "writeautomaticsub": True,
        "subtitleslangs": ["en"],
        "socket_timeout": YOUTUBE_TIMEOUT,
        # yt-dlp fetches outside the SSRF guard, so it may only run its YouTube
        # extractor: never the generic one, which would follow any URL (spec 009).
        "allowed_extractors": ["youtube"],
    }

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=False)

    if info is None:
        raise ValueError(f"Could not extract info from YouTube URL: {url!r}")

    title: str = info.get("title") or ""
    channel: str = info.get("channel") or info.get("uploader") or ""
    duration: int | None = info.get("duration")
    description: str = info.get("description") or ""

    # Try manual subtitles first, then auto-captions
    subtitle_url: str | None = None
    for sub_key in ("subtitles", "automatic_captions"):
        sub_data = info.get(sub_key, {})
        en_subs = sub_data.get("en", [])
        for fmt in en_subs:
            if fmt.get("ext") in ("vtt", "srv3"):
                subtitle_url = fmt.get("url")
                break
        if subtitle_url:
            break

    raw_text = ""

    if subtitle_url:
        try:
            vtt_response = _safe_get(
                subtitle_url, timeout=FETCH_TIMEOUT, max_bytes=MAX_SUBTITLE_BYTES
            )
            vtt_response.raise_for_status()
            raw_text = _parse_vtt(vtt_response.text)
        except (httpx.HTTPError, ValueError) as exc:
            # Blocked, unresolvable or failed: fall through to the description.
            logger.warning("Subtitle fetch skipped for %s: %s", url, exc)

    if not raw_text and description:
        raw_text = description

    metadata: dict[str, object] = {"channel": channel}
    if duration is not None:
        metadata["duration_seconds"] = duration

    return FetchedContent(
        source_url=url,
        title=title,
        content_type=ContentType.YOUTUBE,
        raw_text=raw_text,
        metadata=metadata,
    )


def fetch_pdf(url: str) -> FetchedContent:
    """Download and extract text from a PDF URL.

    Raises:
        ValueError: If the PDF exceeds MAX_PDF_BYTES.
        httpx.HTTPError: On network errors.
    """
    import pymupdf4llm  # type: ignore[import-untyped]

    response = _safe_get(url, timeout=FETCH_TIMEOUT, max_bytes=MAX_PDF_BYTES)
    response.raise_for_status()

    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
        tmp.write(response.content)
        tmp_path = tmp.name

    try:
        markdown = pymupdf4llm.to_markdown(tmp_path)
    finally:
        Path(tmp_path).unlink(missing_ok=True)

    # Try to extract title from first heading
    title = ""
    for line in markdown.splitlines():
        line = line.strip()
        if line.startswith("#"):
            title = line.lstrip("#").strip()
            break

    if not title:
        # Fall back to filename from URL
        parsed = urlparse(url)
        title = Path(parsed.path).stem.replace("-", " ").replace("_", " ").title()

    return FetchedContent(
        source_url=url,
        title=title,
        content_type=ContentType.PDF,
        raw_text=markdown,
        metadata={"source_filename": Path(urlparse(url).path).name},
    )


def fetch_content(url: str) -> FetchedContent:
    """Main dispatcher: detect content type and fetch accordingly.

    Raises:
        ValueError: For invalid URLs or unsupported schemes.
        httpx.HTTPError: On network errors.
    """
    content_type = detect_content_type(url)
    if content_type == ContentType.YOUTUBE:
        return fetch_youtube_transcript(url)
    elif content_type == ContentType.PDF:
        return fetch_pdf(url)
    else:
        return fetch_web_article(url)
