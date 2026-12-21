DEFAULT_LANGUAGE = "en"

MESSAGES: dict[str, dict[str, str]] = {
    "en": {
        "numeric_up": "Value increased from {old} to {new} ({percent}%)",
        "numeric_down": "Value decreased from {old} to {new} ({percent}%)",
        "line_changed": 'Line changed: "{old}" → "{new}"',
        "lines_changed": "Lines added: {added}, removed: {removed}",
        "example_new": '. Example of new: "{example}"',
        "no_visible_text": "Changes without visible text",
        "notify_change": "Change detected: {monitor_name}\n{url}\n\n{summary}",
        "bot_linked": (
            "Your account is linked. Change notifications will arrive in this chat."
        ),
        "bot_invalid_code": (
            "This code is invalid or has expired. Get a new one in the app."
        ),
        "bot_start_help": (
            "To link your account, get a code in the app and send /start <code>."
        ),
    },
    "uk": {
        "numeric_up": "Значення зросло з {old} до {new} ({percent}%)",
        "numeric_down": "Значення зменшилось з {old} до {new} ({percent}%)",
        "line_changed": "Рядок змінено: «{old}» → «{new}»",
        "lines_changed": "Додано рядків: {added}, видалено: {removed}",
        "example_new": ". Приклад нового: «{example}»",
        "no_visible_text": "Зміни без видимого тексту",
        "notify_change": "Виявлено зміну: {monitor_name}\n{url}\n\n{summary}",
        "bot_linked": "Акаунт прив'язано. Сповіщення про зміни надходитимуть сюди.",
        "bot_invalid_code": (
            "Код недійсний або прострочений. Отримайте новий у застосунку."
        ),
        "bot_start_help": (
            "Щоб прив'язати акаунт, отримайте код у застосунку "
            "і надішліть /start <код>."
        ),
    },
}

SUPPORTED_LANGUAGES = frozenset(MESSAGES)


def translate(key: str, language: str, **params: object) -> str:
    table = MESSAGES.get(language) or MESSAGES[DEFAULT_LANGUAGE]
    template = table.get(key) or MESSAGES[DEFAULT_LANGUAGE][key]
    return template.format(**params)
