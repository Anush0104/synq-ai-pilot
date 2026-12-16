
from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    model_validator,
    field_validator,
)


class EventPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: str = Field(min_length=1, max_length=200)
    document_id: str = Field(min_length=1, max_length=200)
    # Upper bound matches the INTEGER column so an oversized value is a
    # 422, not a database error.
    revision: int = Field(gt=0, le=2_147_483_647, strict=True)
    operation: Literal["upsert", "withdraw"]

    supplier: str | None = Field(default=None, max_length=200)
    visibility: Literal["operations", "finance"] | None = None
    excerpt: str | None = None

    @field_validator("event_id", "document_id")
    @classmethod
    def reject_blank_identifiers(cls, value):
        if not value.strip():
            raise ValueError("Identifier must not be blank")
        return value

    @model_validator(mode="after")
    def validate_operation_fields(self):
        if self.operation == "upsert":
            if not self.supplier or not self.supplier.strip():
                raise ValueError("Upsert requires a supplier")

            if not self.visibility:
                raise ValueError("Upsert requires visibility")

            if not self.excerpt or not self.excerpt.strip():
                raise ValueError("Upsert requires an excerpt")

        elif self.operation == "withdraw":
            supplied_fields = {
                "supplier",
                "visibility",
                "excerpt",
            } & self.model_fields_set

            if supplied_fields:
                raise ValueError(
                    "Withdraw must omit supplier, visibility and excerpt"
                )

        return self
