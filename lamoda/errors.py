"""Error types of lamoda-mcp."""


class LamodaError(RuntimeError):
    """Lamoda refused or failed the request: most often its security check is not passed."""


class AccountError(RuntimeError):
    """The local setup blocks the action: the sign-in window is open or the browser did not start."""
