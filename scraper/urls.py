import re
from urllib.parse import urldefrag, urljoin, urlsplit, urlunsplit

from .errors import FetchError

SKIP_EXTENSIONS = (
    ".pdf", ".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg", ".ico", ".zip", ".rar", ".gz", ".7z",
    ".mp3", ".mp4", ".avi", ".mov", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".exe", ".apk",
    ".css", ".js", ".xml", ".rss",
)


def normalize_url(raw: str) -> str:
    url = (raw or "").strip()
    if not url:
        raise FetchError("Please enter a URL.")
    if url.startswith("//"):
        url = "https:" + url
    elif not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", url):
        local = re.match(r"^(localhost|127\.0\.0\.1)(:|/|$)", url)
        url = ("http://" if local else "https://") + url
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
        _ = parts.port
    except ValueError:
        raise FetchError(f"That doesn't look like a valid URL: {raw}") from None
    if parts.scheme.lower() not in ("http", "https"):
        raise FetchError("Only http:// and https:// URLs are supported.")
    if re.search(r"\s", parts.netloc) or not ("." in host or ":" in host or host == "localhost"):
        raise FetchError(f"That doesn't look like a valid URL: {raw}")
    return urlunsplit((parts.scheme.lower(), parts.netloc, parts.path or "/", parts.query, ""))


def absolute(base: str, href: str) -> str | None:
    try:
        url = urldefrag(urljoin(base, href.strip())).url
        parts = urlsplit(url)
    except ValueError:
        return None
    return url if parts.scheme in ("http", "https") and parts.netloc else None


def page_key(url: str) -> str:
    parts = urlsplit(url)
    host = parts.netloc.lower().removeprefix("www.")
    path = re.sub(r"/index\.(html?|php)$", "/", parts.path).rstrip("/")
    return f"{host}{path}?{parts.query}"


def same_site(a: str, b: str) -> bool:
    return urlsplit(a).netloc.lower().removeprefix("www.") == urlsplit(b).netloc.lower().removeprefix("www.")


def is_page(url: str) -> bool:
    path = urlsplit(url).path.lower()
    return not path.endswith(SKIP_EXTENSIONS) and not re.search(r"/(logout|signout|log-out|sign-out)\b", path)
