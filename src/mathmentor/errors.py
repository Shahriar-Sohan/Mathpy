"""Error types for the curriculum graph and content engine."""


class GraphValidationError(Exception):
    """Raised when a curriculum graph is malformed or invalid.

    The message names the offending node/section so callers and tests can
    surface precise diagnostics.
    """


class ContentGenerationError(Exception):
    """Raised when a content specification cannot produce a question."""
