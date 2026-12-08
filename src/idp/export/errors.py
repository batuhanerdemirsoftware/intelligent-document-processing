"""Export failures: transient ones are retried with backoff, permanent ones are parked."""


class ExportError(Exception):
    """A failure worth retrying (network, timeout, HTTP 429/5xx)."""


class PermanentExportError(ExportError):
    """A failure retrying will not fix (rejected data, bad credentials)."""
