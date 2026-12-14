class ServiceError(Exception):
    """Raised when a business rule is violated."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class ValidationError(ServiceError):
    """Raised when form input fails validation, carrying per-field errors."""

    def __init__(self, summary: str, field_errors: dict[str, str] | None = None):
        super().__init__(summary)
        self.field_errors = field_errors or {}
