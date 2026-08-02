"""Domain errors presented to CLI users without tracebacks."""


class RubricError(Exception):
    """Base class for expected configuration and runtime failures."""


class ConfigurationError(RubricError):
    """The user configuration is absent or invalid."""


class RegistryError(RubricError):
    """The bundled registry is invalid or unavailable."""


class EngineError(RubricError):
    """The configured analysis engine cannot complete the request."""


class EngineNotFoundError(EngineError):
    """The configured analysis-engine executable does not exist."""


class ProviderError(RubricError):
    """A rule-authoring provider failed its bounded JSON contract."""


class WorkspaceError(RubricError):
    """The local .rubric workspace is absent or invalid."""


class AuthoringError(RubricError):
    """A candidate could not pass the bounded compile/test loop."""
