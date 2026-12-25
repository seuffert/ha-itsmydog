"""Exceptions for the IT'S MY DOG Pet Tracker API v3 client."""


class ItsMyDogError(Exception):
    """Base exception for all IT'S MY DOG API errors."""


class ItsMyDogConnectionError(ItsMyDogError):
    """Raised on network, timeout, server (5xx), or malformed response errors."""


class ItsMyDogAuthError(ItsMyDogError):
    """Raised on authentication/authorization failure (HTTP 401)."""


class ItsMyDogPaymentRequiredError(ItsMyDogError):
    """Raised when a device has no active service booking (HTTP 402)."""


class ItsMyDogNotFoundError(ItsMyDogError):
    """Raised when the requested resource does not exist (HTTP 404)."""


class ItsMyDogValidationError(ItsMyDogError):
    """Raised on client validation or conflict errors (HTTP 400, 409, 422)."""


class ItsMyDogRateLimitError(ItsMyDogError):
    """Raised when the API enforces rate limiting (HTTP 429)."""

    def __init__(
        self,
        message: str = "Rate limit exceeded",
        *,
        retry_after: float | None = None,
        local_cooldown: bool = False,
    ) -> None:
        """Initialize the rate limit error.

        ``local_cooldown`` is True when the client skipped the request because of
        an earlier HTTP 429, so the API itself was not contacted.
        """
        super().__init__(message)
        self.retry_after = retry_after
        self.local_cooldown = local_cooldown
