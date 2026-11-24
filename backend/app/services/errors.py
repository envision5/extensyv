"""Domain errors. The API layer maps these to HTTP status codes."""
from __future__ import annotations

from ..orchestrator.constraints import Violation


class ServiceError(Exception):
    status = 400

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class Unauthorized(ServiceError):
    status = 401


class Forbidden(ServiceError):
    status = 403


class TooMany(ServiceError):
    status = 429


class NotFound(ServiceError):
    status = 404


class Conflict(ServiceError):
    status = 409


class Invalid(ServiceError):
    status = 422


class Blocked(ServiceError):
    """A constraint stops the action. `violations` says which and why."""

    status = 409

    def __init__(self, message: str, violations: list[Violation]):
        super().__init__(message)
        self.violations = violations