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
        # Web interface
        "web_app_name": "Pagewatch",
        "web_login_title": "Sign in",
        "web_register_title": "Create an account",
        "web_email": "Email",
        "web_password": "Password",
        "web_password_hint": (
            "At least 8 characters, no longer than 72 bytes (about 36 Cyrillic letters)"
        ),
        "web_login_button": "Sign in",
        "web_register_button": "Create account",
        "web_no_account": "No account yet?",
        "web_have_account": "Already have an account?",
        "web_logout": "Sign out",
        "web_nav_sections": "Sections",
        "web_nav_monitors": "Monitors",
        "web_nav_monitor": "Monitor",
        "web_nav_monitor_edit": "Parameters",
        "web_login_failed": "Invalid email or password.",
        "web_email_taken": "This email is already registered.",
        "web_invalid_email": "Enter a valid email address.",
        "web_password_length": (
            "The password must have at least 8 characters and be no longer "
            "than 72 bytes (about 36 Cyrillic letters)."
        ),
        "web_monitors_title": "Your monitors",
        "web_monitors_list": "List of monitors",
        "web_monitors_count": "Monitors: {count}",
        "web_no_monitors": "You have no monitors yet.",
        "web_col_interval": "Interval",
        "web_col_last_checked": "Last check",
        "web_interval_minutes": "{minutes} min",
        "web_never_checked": "Not checked yet",
        "web_checked_at": "Checked {time}",
        "web_last_check_failed": "The last check failed.",
        "web_status_active": "Active",
        "web_status_paused": "Paused",
        "web_status_error": "Stopped after errors",
        "web_error_title": "Error {status}",
        "web_back_home": "Back to the start page",
        "web_new_monitor": "New monitor",
        "web_new_monitor_title": "New monitor",
        "web_edit_monitor_title": "Edit monitor",
        "web_new_help_title": "How a monitor works",
        "web_new_help_baseline": (
            "The first check saves the current text of the page. "
            "Pagewatch then compares every new version with it."
        ),
        "web_new_help_telegram": (
            "If Telegram is linked, the bot will tell you about changes."
        ),
        "web_new_help_check_link": "Open the Telegram settings",
        "web_edit_note_title": "After saving",
        "web_edit_note": (
            "If you change the URL, the CSS selector or the ignore patterns, "
            "the count of failures is reset, and the next check saves a new "
            "version to compare with."
        ),
        "web_edit": "Edit",
        "web_pause": "Pause",
        "web_resume": "Resume",
        "web_delete": "Delete",
        "web_field_name": "Name",
        "web_field_url": "Page URL",
        "web_field_css_selector": "CSS selector (optional)",
        "web_field_css_selector_hint": (
            "Watch only part of the page, for example h1 or #price. "
            "Leave empty to watch the whole page."
        ),
        "web_field_interval": "Check interval, minutes",
        "web_field_interval_hint": "From 5 minutes to 7 days (10080 minutes).",
        "web_field_ignore_patterns": "Ignore patterns (optional)",
        "web_field_ignore_patterns_hint": (
            "One regular expression per line, up to 20. Lines that match are "
            "left out when pages are compared."
        ),
        "web_create_button": "Create monitor",
        "web_save": "Save",
        "web_cancel": "Cancel",
        "web_form_has_errors": "Please correct the highlighted fields.",
        "web_form_error_name": "Enter a name of up to 255 characters.",
        "web_form_error_url": "Enter a URL of up to 2048 characters.",
        "web_form_error_css_selector": "The CSS selector can be up to 500 characters.",
        "web_form_error_interval": "Enter a whole number of minutes from 5 to 10080.",
        "web_form_error_ignore_patterns": (
            "Up to 20 patterns, each no longer than 200 characters."
        ),
        "web_check_button": "Check selector",
        "web_check_hint": (
            "Opens the page now and shows the text that will be watched. Ignore "
            "patterns are not applied here, and nothing is saved."
        ),
        "web_check_progress": "Checking the page…",
        "web_check_matches": "Elements found: {count}",
        "web_check_whole_page": "No selector: the whole page is watched",
        "web_check_text": "Text that will be watched:",
        "web_check_truncated": (
            "The beginning of the text that will be watched "
            "(characters: {shown} of {total}):"
        ),
        "web_check_no_text": (
            "There is no text here. The page may add it with JavaScript, "
            "which Pagewatch does not run."
        ),
        "web_delete_title": "Delete monitor",
        "web_delete_question": "Delete this monitor?",
        "web_delete_warning": (
            "Its history of changes is deleted too. This cannot be undone."
        ),
        "web_delete_button": "Delete monitor",
        "web_changes_title": "Changes",
        "web_changes_list": "History of changes",
        "web_change_title": "Change",
        "web_change_heading": "Change detected {time}",
        "web_about_title": "About the monitor",
        "web_about_page": "Page",
        "web_about_css_selector": "CSS selector",
        "web_about_whole_page": "Not set: the whole page is watched",
        "web_no_changes": (
            "No changes have been found yet. They will appear here when "
            "the page changes."
        ),
        "web_col_detected": "Detected",
        "web_col_summary": "Summary",
        "web_summary_pending": "The summary is not ready yet",
        "web_summary_failed": "The summary could not be created",
        "web_newer": "Newer",
        "web_older": "Older",
        "web_page_of": "Page {page} of {pages}",
        "web_pagination": "Pages of the history",
        "web_back_to_changes": "All changes of this monitor",
        "web_diff_title": "What changed",
        "web_diff_removed": "removed line",
        "web_diff_added": "added line",
        "web_diff_removed_count": "lines removed: {count}",
        "web_diff_added_count": "lines added: {count}",
        "web_diff_skipped": "Unchanged lines skipped",
        "web_diff_truncated": (
            "The change is too large to show in full. Only its beginning is "
            "shown (lines: {count})."
        ),
        "web_settings_title": "Settings",
        "web_language_title": "Language",
        "web_language_label": "Language of the pages and notifications",
        "web_language_hint": (
            "Summaries that are already saved are not translated: "
            "only new ones will be in the chosen language."
        ),
        "web_language_error": "Choose one of the languages in the list.",
        "web_language_name_en": "English",
        "web_language_name_uk": "Українська",
        "web_telegram_label_linked": "Linked",
        "web_telegram_label_not_linked": "Not linked",
        "web_telegram_linked": (
            "Telegram is linked. Change notifications arrive in your chat with the bot."
        ),
        "web_telegram_not_linked": (
            "Telegram is not linked. Link it to be notified about changes."
        ),
        "web_telegram_get_code": "Get a code",
        "web_telegram_send_code": "Send this message to the bot in a private chat:",
        "web_telegram_bot": "The bot:",
        "web_telegram_code_ttl": (
            "The code is valid for {minutes} min and works once. "
            "It is shown only now, and a new code replaces it."
        ),
        "web_telegram_check": "I have sent it, check the link",
        "web_telegram_unlink": "Unlink",
        "web_unlink_title": "Unlink Telegram",
        "web_unlink_question": "Unlink Telegram from your account?",
        "web_unlink_warning": (
            "Change notifications will stop, including those waiting to be sent. "
            "You can link Telegram again with a new code."
        ),
        # Why a check failed (Monitor.last_error)
        "check_error_fetch_failed": "The page could not be reached",
        "check_error_dns_failed": "The site's address could not be found",
        "check_error_access_denied": "The site does not allow automated checks",
        "check_error_http_error": "The site answered with an error",
        "check_error_invalid_redirect": "The site sent a broken redirect",
        "check_error_blocked_url": "The address is not allowed",
        "check_error_too_large": "The page is too large",
        "check_error_too_many_redirects": "Too many redirects",
        "check_error_selector_not_found": "The CSS selector found nothing",
        "check_error_invalid_selector": "The CSS selector is invalid",
        "check_error_invalid_pattern": "An ignore pattern is invalid",
        # Error pages, one per ErrorCode
        "error_validation_error": "Some of the submitted data is invalid.",
        "error_not_authenticated": "Please sign in to continue.",
        "error_invalid_token": "Your session has expired. Please sign in again.",
        "error_invalid_credentials": "Invalid email or password.",
        "error_email_taken": "This email is already registered.",
        "error_not_found": "This page does not exist.",
        "error_method_not_allowed": "This action is not supported here.",
        "error_forbidden": "You do not have access to this page.",
        "error_monitor_not_found": "This monitor does not exist.",
        "error_change_not_found": "This change does not exist.",
        "error_monitor_limit_reached": "You have reached the monitor limit.",
        "error_rate_limited": "Too many attempts. Please wait and try again.",
        "error_url_not_allowed": (
            "This address is not allowed. Use one that is open to the internet."
        ),
        "error_invalid_pattern": "An ignore pattern is invalid.",
        "error_csrf_failed": (
            "The form has expired or came from another site. "
            "Reload the page and try again."
        ),
        "error_http_error": "Something went wrong.",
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
        # Вебінтерфейс
        "web_app_name": "Pagewatch",
        "web_login_title": "Вхід",
        "web_register_title": "Створення акаунта",
        "web_email": "Email",
        "web_password": "Пароль",
        "web_password_hint": (
            "Щонайменше 8 символів, не довший за 72 байти "
            "(приблизно 36 кириличних літер)"
        ),
        "web_login_button": "Увійти",
        "web_register_button": "Створити акаунт",
        "web_no_account": "Ще немає акаунта?",
        "web_have_account": "Вже маєте акаунт?",
        "web_logout": "Вийти",
        "web_nav_sections": "Розділи",
        "web_nav_monitors": "Монітори",
        "web_nav_monitor": "Монітор",
        "web_nav_monitor_edit": "Параметри",
        "web_login_failed": "Невірний email або пароль.",
        "web_email_taken": "Цей email уже зареєстровано.",
        "web_invalid_email": "Введіть правильну адресу email.",
        "web_password_length": (
            "Пароль має містити щонайменше 8 символів і бути не довшим "
            "за 72 байти (приблизно 36 кириличних літер)."
        ),
        "web_monitors_title": "Ваші монітори",
        "web_monitors_list": "Список моніторів",
        "web_monitors_count": "Моніторів: {count}",
        "web_no_monitors": "У вас ще немає моніторів.",
        "web_col_interval": "Інтервал",
        "web_col_last_checked": "Остання перевірка",
        "web_interval_minutes": "{minutes} хв",
        "web_never_checked": "Ще не перевірявся",
        "web_checked_at": "Перевірено {time}",
        "web_last_check_failed": "Остання перевірка не вдалася.",
        "web_status_active": "Активний",
        "web_status_paused": "Призупинено",
        "web_status_error": "Зупинено через помилки",
        "web_error_title": "Помилка {status}",
        "web_back_home": "На початкову сторінку",
        "web_new_monitor": "Новий монітор",
        "web_new_monitor_title": "Новий монітор",
        "web_edit_monitor_title": "Редагування монітора",
        "web_new_help_title": "Як працює монітор",
        "web_new_help_baseline": (
            "Перша перевірка збереже поточний текст сторінки. "
            "Далі Pagewatch порівнюватиме з ним кожну нову версію."
        ),
        "web_new_help_telegram": "Якщо Telegram прив'язано, про зміни повідомить бот.",
        "web_new_help_check_link": "Перевірити прив'язку",
        "web_edit_note_title": "Після збереження",
        "web_edit_note": (
            "Якщо змінити URL, CSS-селектор або шаблони ігнорування, лічильник "
            "помилок обнулиться, а наступна перевірка збереже нову версію "
            "для порівняння."
        ),
        "web_edit": "Змінити",
        "web_pause": "Призупинити",
        "web_resume": "Відновити",
        "web_delete": "Видалити",
        "web_field_name": "Назва",
        "web_field_url": "URL сторінки",
        "web_field_css_selector": "CSS-селектор (необов'язково)",
        "web_field_css_selector_hint": (
            "Стежити лише за частиною сторінки, наприклад h1 або #price. "
            "Залиште порожнім, щоб стежити за всією сторінкою."
        ),
        "web_field_interval": "Інтервал перевірки, хвилин",
        "web_field_interval_hint": "Від 5 хвилин до 7 днів (10080 хвилин).",
        "web_field_ignore_patterns": "Шаблони ігнорування (необов'язково)",
        "web_field_ignore_patterns_hint": (
            "Один регулярний вираз на рядок, до 20. Рядки, що їм відповідають, "
            "не враховуються під час порівняння."
        ),
        "web_create_button": "Створити монітор",
        "web_save": "Зберегти",
        "web_cancel": "Скасувати",
        "web_form_has_errors": "Виправте позначені поля.",
        "web_form_error_name": "Введіть назву довжиною до 255 символів.",
        "web_form_error_url": "Введіть URL довжиною до 2048 символів.",
        "web_form_error_css_selector": "CSS-селектор може мати до 500 символів.",
        "web_form_error_interval": "Введіть ціле число хвилин від 5 до 10080.",
        "web_form_error_ignore_patterns": (
            "До 20 шаблонів, кожен не довший за 200 символів."
        ),
        "web_check_button": "Перевірити селектор",
        "web_check_hint": (
            "Відкриває сторінку зараз і показує текст, який буде відстежуватися. "
            "Шаблони ігнорування тут не застосовуються, і нічого не зберігається."
        ),
        "web_check_progress": "Перевіряємо сторінку…",
        "web_check_matches": "Знайдено елементів: {count}",
        "web_check_whole_page": "Без селектора: відстежується вся сторінка",
        "web_check_text": "Текст, який буде відстежуватися:",
        "web_check_truncated": (
            "Початок тексту, який буде відстежуватися (символів: {shown} з {total}):"
        ),
        "web_check_no_text": (
            "Тут немає тексту. Можливо, сторінка додає його через JavaScript, "
            "який Pagewatch не виконує."
        ),
        "web_delete_title": "Видалення монітора",
        "web_delete_question": "Видалити цей монітор?",
        "web_delete_warning": (
            "Історію його змін теж буде видалено. Цю дію не можна скасувати."
        ),
        "web_delete_button": "Видалити монітор",
        "web_changes_title": "Зміни",
        "web_changes_list": "Історія змін",
        "web_change_title": "Зміна",
        "web_change_heading": "Зміна від {time}",
        "web_about_title": "Про монітор",
        "web_about_page": "Сторінка",
        "web_about_css_selector": "CSS-селектор",
        "web_about_whole_page": "Не задано: перевіряється вся сторінка",
        "web_no_changes": (
            "Змін ще не виявлено. Вони з'являться тут, коли сторінка зміниться."
        ),
        "web_col_detected": "Виявлено",
        "web_col_summary": "Підсумок",
        "web_summary_pending": "Підсумок ще не готовий",
        "web_summary_failed": "Не вдалося створити підсумок",
        "web_newer": "Новіші",
        "web_older": "Старіші",
        "web_page_of": "Сторінка {page} з {pages}",
        "web_pagination": "Сторінки історії",
        "web_back_to_changes": "Усі зміни цього монітора",
        "web_diff_title": "Що змінилося",
        "web_diff_removed": "видалений рядок",
        "web_diff_added": "доданий рядок",
        "web_diff_removed_count": "видалено рядків: {count}",
        "web_diff_added_count": "додано рядків: {count}",
        "web_diff_skipped": "Пропущено рядки без змін",
        "web_diff_truncated": (
            "Зміна завелика, щоб показати її повністю. Показано лише початок "
            "(рядків: {count})."
        ),
        "web_settings_title": "Налаштування",
        "web_language_title": "Мова",
        "web_language_label": "Мова сторінок і сповіщень",
        "web_language_hint": (
            "Уже збережені підсумки не перекладаються: обраною мовою будуть лише нові."
        ),
        "web_language_error": "Виберіть одну з мов у списку.",
        "web_language_name_en": "English",
        "web_language_name_uk": "Українська",
        "web_telegram_label_linked": "Прив'язано",
        "web_telegram_label_not_linked": "Не прив'язано",
        "web_telegram_linked": (
            "Telegram прив'язано. Сповіщення про зміни надходять у ваш чат із ботом."
        ),
        "web_telegram_not_linked": (
            "Telegram не прив'язано. Прив'яжіть його, щоб отримувати "
            "сповіщення про зміни."
        ),
        "web_telegram_get_code": "Отримати код",
        "web_telegram_send_code": "Надішліть боту це повідомлення в приватному чаті:",
        "web_telegram_bot": "Бот:",
        "web_telegram_code_ttl": (
            "Код дійсний {minutes} хв і спрацює один раз. "
            "Він показується лише зараз, а новий код його замінить."
        ),
        "web_telegram_check": "Код надіслано, перевірити прив'язку",
        "web_telegram_unlink": "Відв'язати",
        "web_unlink_title": "Відв'язування Telegram",
        "web_unlink_question": "Відв'язати Telegram від вашого акаунта?",
        "web_unlink_warning": (
            "Сповіщення про зміни більше не надходитимуть, зокрема й ті, що "
            "чекають на відправлення. Прив'язати Telegram знову можна новим кодом."
        ),
        # Причина збою перевірки (Monitor.last_error)
        "check_error_fetch_failed": "Не вдалося відкрити сторінку",
        "check_error_dns_failed": "Не вдалося знайти адресу сайту",
        "check_error_access_denied": "Сайт не дозволяє автоматичні перевірки",
        "check_error_http_error": "Сайт відповів помилкою",
        "check_error_invalid_redirect": "Сайт надіслав хибне перенаправлення",
        "check_error_blocked_url": "Ця адреса заборонена",
        "check_error_too_large": "Сторінка завелика",
        "check_error_too_many_redirects": "Забагато перенаправлень",
        "check_error_selector_not_found": "CSS-селектор нічого не знайшов",
        "check_error_invalid_selector": "CSS-селектор некоректний",
        "check_error_invalid_pattern": "Шаблон ігнорування некоректний",
        # Сторінки помилок, по одній на ErrorCode
        "error_validation_error": "Частина надісланих даних некоректна.",
        "error_not_authenticated": "Увійдіть, щоб продовжити.",
        "error_invalid_token": "Сесія завершилась. Увійдіть знову.",
        "error_invalid_credentials": "Невірний email або пароль.",
        "error_email_taken": "Цей email уже зареєстровано.",
        "error_not_found": "Такої сторінки не існує.",
        "error_method_not_allowed": "Ця дія тут не підтримується.",
        "error_forbidden": "У вас немає доступу до цієї сторінки.",
        "error_monitor_not_found": "Такого монітора не існує.",
        "error_change_not_found": "Такої зміни не існує.",
        "error_monitor_limit_reached": "Ви досягли ліміту моніторів.",
        "error_rate_limited": "Забагато спроб. Зачекайте й спробуйте знову.",
        "error_url_not_allowed": (
            "Ця адреса заборонена. Вкажіть адресу, доступну з інтернету."
        ),
        "error_invalid_pattern": "Шаблон ігнорування некоректний.",
        "error_csrf_failed": (
            "Форма застаріла або надіслана з іншого сайту. "
            "Оновіть сторінку й спробуйте знову."
        ),
        "error_http_error": "Щось пішло не так.",
    },
}

SUPPORTED_LANGUAGES = frozenset(MESSAGES)


def translate(key: str, language: str, **params: object) -> str:
    table = MESSAGES.get(language) or MESSAGES[DEFAULT_LANGUAGE]
    template = table.get(key) or MESSAGES[DEFAULT_LANGUAGE][key]
    return template.format(**params)
