from dataclasses import dataclass


@dataclass(frozen=True)
class SchemaInvalidMessageError:
    code: str
    severity: str
    field: str
    description: str


@dataclass(frozen=True)
class SchemaInvalidMessage:
    raw_payload: str
    errors: tuple[SchemaInvalidMessageError, ...]
