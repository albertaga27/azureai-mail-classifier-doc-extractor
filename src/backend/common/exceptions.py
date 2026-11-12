class Conflict(Exception):
    """A conditional write conflicted with another operation."""


class NotFound(Exception):
    """The requested record or evidence does not exist."""


class CommandError(Exception):
    def __init__(self, code: str, detail: str, status: int = 409):
        super().__init__(detail)
        self.code, self.status = code, status