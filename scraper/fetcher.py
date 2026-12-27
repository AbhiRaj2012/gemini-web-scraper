import asyncio
import sys
from dataclasses import dataclass
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import httpx
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import TimeoutError as PlaywrightTimeout
from playwright.async_api import async_playwright

from .errors import FetchError

INSTALL_HINT = "run `playwright install chromium`"
HTTP_HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; gemini-web-scraper)", "Accept-Language": "en-US,en;q=0.9"}
TEXT_TYPES = ("html", "xml", "text/", "json")


@dataclass
class Fetched:
    url: str
    html: str


def _new_loop() -> asyncio.AbstractEventLoop:
    # Streamlit switches Windows to a selector loop, which cannot start Playwright's browser process.
    if sys.platform == "win32":
        return asyncio.ProactorEventLoop()
    return asyncio.new_event_loop()


def _status_error(status: int, url: str) -> FetchError:
    reasons = {
        401: "the page needs a login",
        403: "the site refuses automated visits",
        404: "the page does not exist",
        429: "the site is rate-limiting visits, try again later",
    }
    reason = reasons.get(status, "the server failed" if status >= 500 else "the request was refused")
    return FetchError(f"{url} returned HTTP {status}: {reason}.")


class Fetcher:
    """Loads pages in one headless Chromium per run, or over plain HTTP if no browser is available."""

    def __init__(self, timeout: int = 45, use_browser: bool = True, respect_robots: bool = True):
        self.timeout = timeout
        self.use_browser = use_browser
        self.respect_robots = respect_robots
        self.warnings: list[str] = []
        self._loop = None
        self._pw = None
        self._browser = None
        self._context = None
        self._robots: dict[str, RobotFileParser | None] = {}
        self._http = httpx.Client(headers=HTTP_HEADERS, timeout=timeout, follow_redirects=True)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self) -> None:
        self._http.close()
        if self._loop is None:
            return
        try:
            self._loop.run_until_complete(self._shutdown())
        finally:
            self._loop.close()
            self._loop = None

    def fetch(self, url: str) -> Fetched:
        if self.respect_robots and not self._allowed(url):
            raise FetchError(f"{url} is disallowed by the site's robots.txt.")
        if self.use_browser and self._start_browser():
            page = self._loop.run_until_complete(self._load(url))
            if page is not None:
                return page
        return self._load_http(url)

    def _allowed(self, url: str) -> bool:
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin not in self._robots:
            parser = None
            try:
                response = self._http.get(origin + "/robots.txt", timeout=10)
                if response.status_code == 200 and "html" not in response.headers.get("content-type", ""):
                    parser = RobotFileParser()
                    parser.parse(response.text.splitlines())
            except httpx.HTTPError:
                parser = None
            self._robots[origin] = parser
        rules = self._robots[origin]
        return rules is None or rules.can_fetch("gemini-web-scraper", url)

    def _start_browser(self) -> bool:
        if self._context is not None:
            return True
        self._loop = self._loop or _new_loop()
        try:
            self._loop.run_until_complete(self._launch())
            return True
        except (PlaywrightError, OSError, NotImplementedError) as e:
            self.use_browser = False
            reason = "is not installed" if "Executable doesn't exist" in str(e) else "could not start"
            self.warnings.append(
                f"Chromium {reason}, so pages were read without JavaScript and may be incomplete. "
                f"To fix this, {INSTALL_HINT}."
            )
            return False

    async def _launch(self) -> None:
        self._pw = await async_playwright().start()
        self._browser = await self._pw.chromium.launch(headless=True)
        self._context = await self._browser.new_context(
            viewport={"width": 1366, "height": 900}, locale="en-US", service_workers="block"
        )
        await self._context.route("**/*", self._filter_request)

    @staticmethod
    async def _filter_request(route) -> None:
        if route.request.resource_type in ("image", "media", "font"):
            await route.abort()
        else:
            await route.continue_()

    async def _shutdown(self) -> None:
        for resource in (self._context, self._browser):
            if resource is not None:
                try:
                    await resource.close()
                except PlaywrightError:
                    continue
        if self._pw is not None:
            await self._pw.stop()
        self._context = self._browser = self._pw = None

    async def _load(self, url: str) -> Fetched | None:
        page = await self._context.new_page()
        try:
            response = await page.goto(url, wait_until="domcontentloaded", timeout=self.timeout * 1000)
            if response is not None:
                if response.status >= 400:
                    raise _status_error(response.status, url)
                if "html" not in response.headers.get("content-type", "html"):
                    return None
            await self._settle(page)
            return Fetched(page.url, await page.content())
        except PlaywrightTimeout:
            raise FetchError(f"{url} did not load within {self.timeout} seconds.") from None
        except PlaywrightError as e:
            message = str(e)
            if "Download is starting" in message or "ERR_ABORTED" in message:
                return None
            if "ERR_NAME_NOT_RESOLVED" in message:
                raise FetchError(f"{url} could not be found. Check the address.") from None
            raise FetchError(f"Could not open {url}: {message.splitlines()[0]}") from None
        finally:
            await page.close()

    async def _settle(self, page) -> None:
        await self._wait_idle(page, 6000)
        height = 0
        for _ in range(10):
            new_height = await page.evaluate("document.body ? document.body.scrollHeight : 0")
            if new_height <= height:
                break
            height = new_height
            await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            await page.wait_for_timeout(500)
            await self._wait_idle(page, 3000)

    @staticmethod
    async def _wait_idle(page, ms: int) -> None:
        try:
            await page.wait_for_load_state("networkidle", timeout=ms)
        except PlaywrightTimeout:
            return

    def _load_http(self, url: str) -> Fetched:
        try:
            response = self._http.get(url)
        except httpx.TimeoutException:
            raise FetchError(f"{url} did not load within {self.timeout} seconds.") from None
        except httpx.HTTPError as e:
            raise FetchError(f"Could not open {url}: {e}") from None
        if response.status_code >= 400:
            raise _status_error(response.status_code, url)
        kind = response.headers.get("content-type", "text/html").lower()
        if not any(t in kind for t in TEXT_TYPES):
            raise FetchError(f"{url} is a {kind.split(';')[0]} file, not a web page.")
        body = response.text
        if "html" not in kind and "xml" not in kind:
            body = "<pre>" + body.replace("&", "&amp;").replace("<", "&lt;") + "</pre>"
        return Fetched(str(response.url), body)
