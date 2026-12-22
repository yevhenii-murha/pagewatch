"""The monitor form: from HTML fields to the API's schemas and back.

The rules themselves live in MonitorCreate / MonitorUpdate and MonitorService;
this module only converts strings and maps errors to message keys.
"""

from dataclasses import asdict, dataclass

from fastapi import Form
from pydantic import ValidationError

from app.models.monitor import Monitor
from app.schemas.monitor import MonitorCreate, MonitorUpdate

# One message per field, whatever pydantic rule failed
FIELD_ERROR_KEYS = {
    "name": "web_form_error_name",
    "url": "web_form_error_url",
    "css_selector": "web_form_error_css_selector",
    "interval_minutes": "web_form_error_interval",
    "ignore_patterns": "web_form_error_ignore_patterns",
}


@dataclass
class MonitorForm:
    """The submitted values as typed, so the form can be shown again."""

    name: str = ""
    url: str = ""
    css_selector: str = ""
    interval_minutes: str = "60"
    ignore_patterns: str = ""

    def pattern_list(self) -> list[str]:
        """One pattern per line; blank lines are dropped."""
        return [line for line in self.ignore_patterns.splitlines() if line.strip()]

    def _fields(self) -> dict[str, object]:
        return {**asdict(self), "ignore_patterns": self.pattern_list()}

    def to_create(self) -> MonitorCreate:
        return MonitorCreate(**self._fields())

    def to_update(self) -> MonitorUpdate:
        # Every field is sent, so an emptied selector or pattern list is saved,
        # and an empty name or interval fails validation as it should
        return MonitorUpdate(**self._fields())

    def to_check_target(self) -> MonitorUpdate:
        """Only what a check fetches, under the same rules as when it is saved."""
        return MonitorUpdate(url=self.url, css_selector=self.css_selector)

    @classmethod
    def from_monitor(cls, monitor: Monitor) -> "MonitorForm":
        return cls(
            name=monitor.name,
            url=monitor.url,
            css_selector=monitor.css_selector or "",
            interval_minutes=str(monitor.interval_minutes),
            ignore_patterns="\n".join(monitor.ignore_patterns),
        )


async def monitor_form(
    name: str = Form(""),
    url: str = Form(""),
    css_selector: str = Form(""),
    interval_minutes: str = Form(""),
    ignore_patterns: str = Form(""),
) -> MonitorForm:
    # Plain strings with defaults: a missing or malformed field becomes a
    # message in the form, not FastAPI's generic 422 page
    return MonitorForm(name, url, css_selector, interval_minutes, ignore_patterns)


def field_errors(error: ValidationError) -> dict[str, str]:
    """Message keys by field name, for the fields that failed."""
    errors: dict[str, str] = {}
    for item in error.errors():
        field = item["loc"][0] if item["loc"] else None
        if field in FIELD_ERROR_KEYS:
            errors.setdefault(str(field), FIELD_ERROR_KEYS[str(field)])
        else:
            errors.setdefault("form", "error_validation_error")
    return errors
