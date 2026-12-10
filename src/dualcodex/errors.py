class DualCodexError(Exception):
    """An actionable error safe to display."""


class BusyError(DualCodexError):
    """The profile is in use by a different process."""


class ProtocolError(DualCodexError):
    def __init__(self, message, *, kind="unavailable", retry_after=None):
        super().__init__(message)
        self.kind = kind
        self.retry_after = retry_after
