"""Non-modal delivery for asynchronous page results."""

from __future__ import annotations


def notify_if_page_inactive(
    page,
    owner_window,
    title: str,
    message: str,
    level: str = "info",
) -> bool:
    """Notify only when the originating page is no longer available to the user.

    A visible page already has its inline status and should not receive a
    duplicate notification. Hidden pages use the app's notification center;
    minimized/hidden top-level windows also use the native tray channel.
    """
    owner_hidden = False
    for state_name in ("isHidden", "isMinimized"):
        state = getattr(owner_window, state_name, None)
        if callable(state):
            try:
                owner_hidden = owner_hidden or bool(state())
            except RuntimeError:
                pass

    try:
        page_visible = bool(page is not None and page.isVisible())
    except RuntimeError:
        page_visible = False

    if page_visible and not owner_hidden:
        return False

    delivered = False
    add_notification = getattr(owner_window, "notify_user", None)
    if callable(add_notification):
        try:
            add_notification(title, message, level=level)
            delivered = True
        except Exception:
            # A notification failure must never replace the original operation
            # result or bring up a modal fallback over another page.
            pass

    if owner_hidden:
        tray_notify = getattr(owner_window, "_notify", None)
        if callable(tray_notify):
            try:
                tray_notify(title, message)
                delivered = True
            except Exception:
                pass
    return delivered
