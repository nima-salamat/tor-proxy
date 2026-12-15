"""Worker-facing errors that do not import networking or archive libraries."""


class BackgroundTaskCancelled(RuntimeError):
    """A cooperative background operation stopped because its owner is closing."""

    expected_cancellation = True


class BundleVerificationError(RuntimeError):
    """A Tor release could not be authenticated or safely installed."""


class ProxyCheckError(RuntimeError):
    """A proxied exit-IP request failed or could not be verified."""
