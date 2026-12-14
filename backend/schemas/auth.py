from pydantic import BaseModel, field_validator


class ProfileUpdate(BaseModel):
    display_name: str | None = None

    @field_validator("display_name")
    @classmethod
    def _name(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = " ".join(v.split())
        if len(v) > 60:
            raise ValueError("Name must be 60 characters or fewer")
        return v or None
