from pydantic import BaseModel


class LinkCodeRead(BaseModel):
    code: str
    expires_in_seconds: int
    link: str | None
