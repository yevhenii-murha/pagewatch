from app.core.i18n import translate

# Telegram rejects messages over 4096 characters; keep some margin
MAX_MESSAGE_LENGTH = 4000


def build_change_message(
    monitor_name: str, url: str, summary: str, language: str
) -> str:
    text = translate(
        "notify_change",
        language,
        monitor_name=monitor_name,
        url=url,
        summary=summary,
    )
    if len(text) > MAX_MESSAGE_LENGTH:
        text = text[: MAX_MESSAGE_LENGTH - 1] + "…"
    return text
