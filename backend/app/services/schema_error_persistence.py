import json
from collections.abc import Mapping, Sequence
from json import JSONDecodeError
from typing import Any, Protocol

from backend.app.models import (
    SchemaInvalidMessage,
    SchemaInvalidMessageError,
)
from backend.app.schemas.validation import ValidationSeverity


class SchemaErrorRepository(Protocol):
    def save_schema_invalid_messages(
        self,
        messages: Sequence[SchemaInvalidMessage],
        client_id: str | None = None,
    ) -> None: ...


class SchemaErrorPersistenceService:
    def __init__(self, repository: SchemaErrorRepository) -> None:
        self._repository = repository

    def persist(
        self,
        raw_payload: bytes,
        errors: Sequence[Mapping[str, Any]],
        endpoint_path: str,
        client_id: str | None = None,
    ) -> None:
        messages = _build_schema_invalid_messages(
            raw_payload,
            errors,
            endpoint_path,
        )
        if client_id is None:
            self._repository.save_schema_invalid_messages(messages)
        else:
            self._repository.save_schema_invalid_messages(
                messages, client_id=client_id
            )


def _build_schema_invalid_messages(
    raw_payload: bytes,
    errors: Sequence[Mapping[str, Any]],
    endpoint_path: str,
) -> list[SchemaInvalidMessage]:
    raw_text = raw_payload.decode("utf-8", errors="replace")
    try:
        parsed_payload: Any = json.loads(raw_text)
        payload_is_json = True
    except JSONDecodeError:
        parsed_payload = raw_text
        payload_is_json = False

    if (
        payload_is_json
        and endpoint_path.endswith("/transactions/validate")
        and isinstance(parsed_payload, dict)
        and isinstance(parsed_payload.get("transactions"), list)
        and parsed_payload["transactions"]
    ):
        payloads = parsed_payload["transactions"]
        payload_texts = [
            json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
            for payload in payloads
        ]
    else:
        payloads = [parsed_payload]
        payload_texts = [raw_text]

    errors_by_index: list[list[SchemaInvalidMessageError]] = [
        [] for _ in payloads
    ]
    for error in errors:
        location = error.get("loc", ())
        error_index = _batch_item_index(location, endpoint_path)
        error_row = SchemaInvalidMessageError(
            code=(
                "SCHEMA_"
                + str(error.get("type", "INVALID")).upper().replace(".", "_")
            ),
            severity=ValidationSeverity.ERROR.value,
            field=_schema_error_field(location),
            description=_schema_error_description(error),
        )
        if error_index is not None and error_index < len(payloads):
            errors_by_index[error_index].append(error_row)
        else:
            for rows in errors_by_index:
                rows.append(error_row)

    for rows in errors_by_index:
        if not rows:
            rows.append(
                SchemaInvalidMessageError(
                    code="REQUEST_SCHEMA_INVALID",
                    severity=ValidationSeverity.ERROR.value,
                    field="request",
                    description=(
                        "The request was not processed because another item "
                        "in the request failed schema validation."
                    ),
                )
            )

    return [
        SchemaInvalidMessage(raw_payload=payload_text, errors=tuple(rows))
        for payload_text, rows in zip(
            payload_texts,
            errors_by_index,
            strict=True,
        )
    ]


def _batch_item_index(location: Any, endpoint_path: str) -> int | None:
    if not endpoint_path.endswith("/transactions/validate"):
        return None

    try:
        transactions_position = location.index("transactions")
        item_index = location[transactions_position + 1]
    except (AttributeError, IndexError, ValueError):
        return None

    return item_index if isinstance(item_index, int) else None


def _schema_error_field(location: Any) -> str:
    if not isinstance(location, Sequence) or isinstance(location, (str, bytes)):
        return "request"
    field = next((part for part in reversed(location) if isinstance(part, str)), None)
    return field or "request"


def _schema_error_description(error: Mapping[str, Any]) -> str:
    location = error.get("loc", ())
    location_text = ".".join(str(part) for part in location) or "request"
    return f"{location_text}: {error.get('msg', 'Invalid request')}"
