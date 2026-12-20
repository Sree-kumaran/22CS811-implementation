"""Typed provider exceptions mapped cleanly to HTTP responses without leaking secrets."""


class ProviderError(Exception):
    """Base error raised by external data provider adapters."""

    def __init__(self, provider: str, message: str, status_code: int = 502) -> None:
        super().__init__(message)
        self.provider = provider
        self.message = message
        self.status_code = status_code


class ProviderConfigError(ProviderError):
    """Raised when required provider credentials or configuration are missing."""

    def __init__(self, provider: str, message: str) -> None:
        super().__init__(provider=provider, message=message, status_code=503)


class ProviderValidationError(ProviderError):
    """Raised when caller-supplied query parameters violate provider constraints."""

    def __init__(self, provider: str, message: str) -> None:
        super().__init__(provider=provider, message=message, status_code=400)


class ProviderNotFoundError(ProviderError):
    """Raised when a requested upstream resource (e.g., location) does not exist."""

    def __init__(self, provider: str, message: str) -> None:
        super().__init__(provider=provider, message=message, status_code=404)


class ProviderRateLimitError(ProviderError):
    """Raised when an upstream provider enforces rate limiting (HTTP 429)."""

    def __init__(self, provider: str, message: str) -> None:
        super().__init__(provider=provider, message=message, status_code=429)


class ProviderTimeoutError(ProviderError):
    """Raised when an upstream request times out."""

    def __init__(self, provider: str, message: str) -> None:
        super().__init__(provider=provider, message=message, status_code=504)


class ProviderUpstreamError(ProviderError):
    """Raised for upstream HTTP errors, network failures, or malformed JSON responses."""

    def __init__(self, provider: str, message: str) -> None:
        super().__init__(provider=provider, message=message, status_code=502)
