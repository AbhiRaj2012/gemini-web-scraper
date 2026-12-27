import json
import re
from dataclasses import dataclass, field
from urllib.parse import unquote

from bs4 import BeautifulSoup, Comment

from .urls import absolute, is_page, page_key, same_site

BREAK = "\ue000"
BLOCKS = [
    "address", "article", "aside", "blockquote", "dd", "div", "dl", "dt", "fieldset", "figcaption", "figure",
    "footer", "form", "h1", "h2", "h3", "h4", "h5", "h6", "header", "hr", "li", "main", "nav", "ol", "p",
    "pre", "section", "table", "tr", "ul",
]
NEXT_TEXT = re.compile(r"^(next( page)?|older( posts| entries)?|>|›|»|→|अगला)\s*[>›»→]*$", re.I)
MAX_JSONLD = 20_000


@dataclass
class Page:
    url: str
    title: str
    text: str
    links: list[tuple[str, str]] = field(default_factory=list)
    next_url: str | None = None


def _decode_cfemail(code: str) -> str:
    try:
        raw = bytes.fromhex(code)
        return bytes(b ^ raw[0] for b in raw[1:]).decode("utf-8")
    except (ValueError, IndexError):
        return ""


def _deobfuscate(text: str) -> str:
    text = re.sub(r"(?<=[\w.+-])\s*[\[({]\s*at\s*[\])}]\s*(?=\w)", "@", text, flags=re.I)
    return re.sub(r"(?<=\w)\s*[\[({]\s*dot\s*[\])}]\s*(?=\w)", ".", text, flags=re.I)


def _json_ld(soup: BeautifulSoup) -> str:
    blocks = []
    for tag in soup.find_all("script", type="application/ld+json"):
        try:
            blocks.append(json.dumps(json.loads(tag.string or ""), ensure_ascii=False, separators=(",", ":")))
        except ValueError:
            continue
    return "\n".join(blocks)[:MAX_JSONLD]


def _is_next(tag, label: str) -> bool:
    rel = tag.get("rel") or []
    rel = rel.split() if isinstance(rel, str) else rel
    aria = (tag.get("aria-label") or "").strip()
    return "next" in [r.lower() for r in rel] or bool(NEXT_TEXT.match(label)) or bool(NEXT_TEXT.match(aria))


def parse_page(html: str, url: str, keep_images: bool = False) -> Page:
    soup = BeautifulSoup(html, "lxml")
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    base_tag = soup.find("base", href=True)
    base = (absolute(url, base_tag["href"]) if base_tag else None) or url

    next_url = None
    head_next = soup.find("link", rel="next", href=True)
    if head_next:
        next_url = absolute(base, head_next["href"])

    structured = _json_ld(soup)
    for tag in soup(["script", "style", "noscript", "svg", "template", "iframe", "select", "head"]):
        tag.decompose()
    for comment in soup.find_all(string=lambda s: isinstance(s, Comment)):
        comment.extract()

    for tag in soup.select("[data-cfemail]"):
        email = _decode_cfemail(tag["data-cfemail"])
        if email:
            tag.string = email

    for img in soup.find_all("img"):
        alt = (img.get("alt") or "").strip()
        src = absolute(base, img.get("src") or img.get("data-src") or "") if keep_images else None
        img.replace_with(f" {alt} [image: {src}] " if src else f" {alt} ")

    links, seen = [], {page_key(url)}
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        label = a.get_text(" ", strip=True)
        lower = href.lower()
        if lower.startswith(("mailto:", "tel:")):
            value = unquote(href.split(":", 1)[1]).split("?")[0].strip()
            if value and value not in label:
                a.append(f" [{value}]")
            continue
        if not href or href.startswith("#") or "/cdn-cgi/l/email-protection" in lower:
            continue
        target = absolute(base, href)
        if not target:
            continue
        a.append(f" [{target}]")
        if not same_site(url, target) or not is_page(target):
            continue
        if next_url is None and _is_next(a, label):
            next_url = target
        if page_key(target) not in seen:
            seen.add(page_key(target))
            links.append((label[:100] or target, target))

    for br in soup.find_all("br"):
        br.replace_with(BREAK)
    for pre in soup.find_all("pre"):
        for node in pre.find_all(string=True):
            node.replace_with(str(node).replace("\n", BREAK))
    for cell in soup.find_all(["td", "th"]):
        cell.append(" | ")
    for tag in soup.find_all(BLOCKS):
        if tag.name in ("h1", "h2", "h3", "h4", "h5", "h6"):
            tag.insert(0, "#" * int(tag.name[1]) + " ")
        tag.insert_before(BREAK)
        tag.insert_after(BREAK)

    lines = (re.sub(r"\s+", " ", line).strip(" |") for line in soup.get_text().split(BREAK))
    text = _deobfuscate("\n".join(line for line in lines if line and line.strip("#")))
    if structured:
        text += "\n\nStructured data:\n" + structured

    if next_url and (not same_site(url, next_url) or page_key(next_url) == page_key(url)):
        next_url = None
    return Page(url=url, title=title, text=text, links=links, next_url=next_url)
