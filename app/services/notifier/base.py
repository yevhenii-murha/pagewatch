from typing import Protocol


class NotificationError(Exception):
    """Delivery failed, but a retry may succeed."""


class PermanentNotificationError(NotificationError):
    """Delivery failed and retrying is pointless."""


class Notifier(Protocol):
    async def send(self, chat_id: int, text: str) -> None: ...
