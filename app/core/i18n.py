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
    },
    "uk": {
        "numeric_up": "Значення зросло з {old} до {new} ({percent}%)",
        "numeric_down": "Значення зменшилось з {old} до {new} ({percent}%)",
        "line_changed": "Рядок змінено: «{old}» → «{new}»",
        "lines_changed": "Додано рядків: {added}, видалено: {removed}",
        "example_new": ". Приклад нового: «{example}»",
        "no_visible_text": "Зміни без видимого тексту",
        "notify_change": "Виявлено зміну: {monitor_name}\n{url}\n\n{summary}",
    },
}

SUPPORTED_LANGUAGES = frozenset(MESSAGES)


def translate(key: str, language: str, **params: object) -> str:
    table = MESSAGES.get(language) or MESSAGES[DEFAULT_LANGUAGE]
    template = table.get(key) or MESSAGES[DEFAULT_LANGUAGE][key]
    return template.format(**params)
