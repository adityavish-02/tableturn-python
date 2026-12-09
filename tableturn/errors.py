"""Domain refusals and the error types. No FastAPI or Starlette import: services raise these, and
`handlers.py` turns them into application/problem+json."""


class DomainError(Exception):
    status: int = 400
    type: str = "/errors/domain"
    title: str = "Refused"

    def __init__(self, detail: str, **extra):
        super().__init__(detail)
        self.detail = detail
        self.extra = extra


class Unauthorized(DomainError):
    status, type, title = 401, "/errors/unauthorized", "Authentication required"


class Forbidden(DomainError):
    status, type, title = 403, "/errors/forbidden", "Insufficient permissions"


class RateLimited(DomainError):
    status, type, title = 429, "/errors/rate-limited", "Too many requests"


class Conflict(DomainError):
    status, type, title = 409, "/errors/conflict", "Resource conflict"


class NoSuchBranch(DomainError):
    status, type, title = 404, "/errors/no-such-branch", "No such branch"


class NoSuchTable(DomainError):
    status, type, title = 404, "/errors/no-such-table", "No such table"


class NoSuchParty(DomainError):
    status, type, title = 404, "/errors/no-such-party", "No such party"


class NoSuchSeating(DomainError):
    status, type, title = 404, "/errors/no-such-seating", "No such seating"


class NoSuchUser(DomainError):
    status, type, title = 404, "/errors/no-such-user", "No such user"


class PartyTooBig(DomainError):
    status, type, title = 400, "/errors/party-too-big", "No table here could seat that many"


class TableTooSmall(DomainError):
    status, type, title = 409, "/errors/table-too-small", "The table is too small for the party"


class AlreadySeated(DomainError):
    status, type, title = 409, "/errors/already-seated", "The party is already at a table"


class TableNotCleared(DomainError):
    status, type, title = 409, "/errors/table-not-cleared", "The table has not been cleared"


class Overtaking(DomainError):
    """A smaller party may not take a larger table ahead of a larger party the table would fit."""

    status, type, title = 409, "/errors/overtaking", "A larger party waiting must be seated first"


class AlreadyLeft(DomainError):
    status, type, title = 409, "/errors/already-left", "The party has already left"


class NotLeftYet(DomainError):
    status, type, title = 409, "/errors/not-left-yet", "The party has not left yet"


class AlreadyCleared(DomainError):
    status, type, title = 409, "/errors/already-cleared", "The table has already been cleared"


class NotSeatedYet(DomainError):
    status, type, title = 409, "/errors/not-seated-yet", "The party has not been seated yet"


class InvalidTransition(DomainError):
    status, type, title = 409, "/errors/invalid-transition", "That transition is not allowed in the current state"


class ConcurrentModification(DomainError):
    status, type, title = (
        409,
        "/errors/concurrent-modification",
        "That record was updated by someone else; please retry",
    )


VALIDATION_BODY = (422, "/errors/validation", "The request body is not valid")
VALIDATION_QUERY = (400, "/errors/validation", "Invalid filter value")
INTERNAL = (500, "/errors/internal", "Something went wrong")
NOT_FOUND = (404, "/errors/not-found", "No such resource")
METHOD_NOT_ALLOWED = (405, "/errors/method-not-allowed", "Method not allowed")
HTTP = "/errors/http"
