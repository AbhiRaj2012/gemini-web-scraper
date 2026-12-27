from dataclasses import dataclass, field
from typing import Callable

from .cleaner import Page, parse_page
from .errors import FetchError, LLMError
from .extractor import Extractor
from .fetcher import Fetcher
from .llm import GeminiClient
from .planner import make_plan, parse_columns
from .settings import Settings
from .urls import normalize_url, page_key, same_site

IMAGE_WORDS = ("image", "photo", "picture", "logo", "thumbnail")


@dataclass
class ScrapeResult:
    columns: list[str]
    rows: list[dict]
    pages: list[str]
    model: str
    warnings: list[str] = field(default_factory=list)


def _load(fetcher: Fetcher, url: str, keep_images: bool) -> Page:
    fetched = fetcher.fetch(url)
    page = parse_page(fetched.html, fetched.url, keep_images)
    if not page.text.strip():
        raise FetchError(f"{url} loaded but has no readable text.")
    return page


def run_scrape(
    settings: Settings,
    url: str,
    intent: str,
    columns: str = "",
    max_pages: int = 1,
    respect_robots: bool = True,
    use_browser: bool = True,
    notify: Callable[[str], None] = lambda _: None,
) -> ScrapeResult:
    start = normalize_url(url)
    intent = intent.strip()
    chosen = parse_columns(columns)
    if not intent and not chosen:
        raise LLMError("Describe what to extract.")
    intent = intent or "Extract " + ", ".join(c.description for c in chosen)
    keep_images = any(w in f"{intent} {columns}".lower() for w in IMAGE_WORDS)
    llm = GeminiClient(settings.api_key, settings.model, notify)
    warnings: list[str] = []

    with Fetcher(respect_robots=respect_robots, use_browser=use_browser) as fetcher:
        notify(f"Opening {start}")
        first = _load(fetcher, start, keep_images)
        notify("Planning columns and pages")
        plan = make_plan(llm, intent, first, chosen, max_pages - 1)
        pages, seen = [first], {page_key(start), page_key(first.url)}
        next_url, follow = first.next_url, list(plan.follow)

        while len(pages) < max_pages and (next_url or follow):
            is_next = next_url is not None
            target = next_url or follow.pop(0)
            next_url = None
            if page_key(target) in seen:
                continue
            seen.add(page_key(target))
            notify(f"Opening page {len(pages) + 1}: {target}")
            try:
                page = _load(fetcher, target, keep_images)
            except FetchError as e:
                warnings.append(f"Skipped a page. {e}")
                continue
            landed = page_key(page.url)
            if not same_site(first.url, page.url) or (landed != page_key(target) and landed in seen):
                continue
            seen.add(landed)
            pages.append(page)
            if is_next:
                next_url = page.next_url
            elif page.next_url:
                follow.append(page.next_url)
        warnings = fetcher.warnings + warnings

    extractor = Extractor(llm, intent, plan, pages, notify)
    rows = extractor.run()
    return ScrapeResult(
        columns=[f.name for f in plan.fields] + ["source_url"],
        rows=rows,
        pages=[p.url for p in pages],
        model=llm.model,
        warnings=warnings + llm.warnings + extractor.warnings,
    )
