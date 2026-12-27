class ScraperError(Exception):
    """Base class for errors that are safe to show to the user."""


class FetchError(ScraperError):
    pass


class LLMError(ScraperError):
    pass


class AuthError(LLMError):
    pass


class QuotaError(LLMError):
    pass


class TruncatedError(LLMError):
    pass
