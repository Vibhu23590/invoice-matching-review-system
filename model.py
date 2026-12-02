"""Contract between the document reader and the AP decision engine."""

from typing import Literal
from pydantic import BaseModel, ConfigDict, Field


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Evidence(Record):
    field: Literal[
        "vendor",
        "buyer",
        "number",
        "date",
        "currency",
        "po",
        "total",
        "subtotal",
        "tax",
        "item_code",
    ]
    page: int = Field(ge=1)
    quote: str = Field(min_length=1, max_length=320)


class Item(Record):
    description: str
    code: str | None


class Invoice(Record):
    document_type: Literal["invoice", "credit_note", "other", "multiple"]
    vendor: str | None
    buyer: str | None
    number: str | None
    date: str | None
    currency: str | None
    po: str | None
    site: str | None
    subtotal: str | None
    tax: str | None
    total: str | None
    tax_basis: Literal["separate", "inclusive", "unclear"]
    items: list[Item]
    evidence: list[Evidence]
    concerns: list[str]
