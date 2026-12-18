import logging
import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.change import Change
from app.models.monitor import Monitor
from app.models.notification import Notification
from app.models.user import User
from app.services.notifier.base import (
    NotificationError,
    Notifier,
    PermanentNotificationError,
)
from app.services.notifier.formatting import build_change_message
from app.services.notifier.telegram import TelegramNotifier

logger = logging.getLogger("pagewatch.notifications")

TELEGRAM_CHANNEL = "telegram"
DIFF_PREVIEW_CHARS = 500


def get_notifier() -> Notifier | None:
    # An empty TELEGRAM_BOT_TOKEN= in .env arrives as "", not None
    if not settings.telegram_bot_token:
        return None
    return TelegramNotifier(settings.telegram_bot_token)


async def dispatch_change(
    session: AsyncSession, change_id: uuid.UUID, notifier: Notifier | None = None
) -> None:
    notifier = notifier or get_notifier()
    if notifier is None:
        return
    change = await session.get(Change, change_id)
    if change is None:
        return
    monitor = await session.get(Monitor, change.monitor_id)
    user = await session.get(User, monitor.user_id) if monitor else None
    if user is None or user.telegram_chat_id is None:
        return

    notification = await session.scalar(
        insert(Notification)
        .values(change_id=change.id, user_id=user.id, channel=TELEGRAM_CHANNEL)
        .on_conflict_do_nothing(index_elements=["change_id", "channel"])
        .returning(Notification)
    )
    await session.commit()
    if notification is None:
        # Already created by an earlier dispatch, which also handles the delivery
        return
    await deliver(session, notification, notifier)


async def deliver(
    session: AsyncSession, notification: Notification, notifier: Notifier
) -> None:
    change = await session.get(Change, notification.change_id)
    monitor = await session.get(Monitor, change.monitor_id)
    user = await session.get(User, notification.user_id)
    text = build_change_message(
        monitor.name,
        monitor.url,
        change.ai_summary or change.diff_text[:DIFF_PREVIEW_CHARS],
        user.language,
    )

    notification.attempts += 1
    try:
        if user.telegram_chat_id is None:
            # Possible on a retry: the user unlinked Telegram in the meantime
            raise PermanentNotificationError("User has no Telegram chat")
        await notifier.send(user.telegram_chat_id, text)
    except NotificationError as e:
        notification.error = str(e)
        if (
            isinstance(e, PermanentNotificationError)
            or notification.attempts >= settings.notification_max_attempts
        ):
            notification.status = "failed"
        logger.warning(
            "notification %s not delivered (attempt %s, %s): %s",
            notification.id,
            notification.attempts,
            notification.status,
            e,
        )
    else:
        notification.status = "sent"
        notification.sent_at = datetime.now(UTC)
        notification.error = None
    await session.commit()


async def retry_pending(
    session: AsyncSession, notifier: Notifier, limit: int = 20
) -> None:
    # One row per query: deliver() commits, which releases every row lock held by
    # the transaction, so a whole locked batch would be exposed to other workers.
    seen: list[uuid.UUID] = []
    for _ in range(limit):
        notification = await session.scalar(
            select(Notification)
            .where(
                Notification.status == "pending",
                Notification.attempts > 0,
                Notification.channel == TELEGRAM_CHANNEL,
                Notification.id.not_in(seen),
            )
            .order_by(Notification.created_at)
            .limit(1)
            .with_for_update(skip_locked=True)
            .execution_options(populate_existing=True)
        )
        if notification is None:
            return
        seen.append(notification.id)
        await deliver(session, notification, notifier)
