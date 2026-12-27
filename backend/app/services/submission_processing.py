from __future__ import annotations

import csv
import hashlib
import io
import logging
import stat
import zipfile
from pathlib import PurePosixPath
from uuid import uuid4
from xml.etree import ElementTree

from pydantic import ValidationError

from backend.app.core.config import settings
from backend.app.schemas.transaction import TransactionInput
from backend.app.services.investigation_repository import InvestigationRepository
from backend.app.services.submission_repository import SubmissionRepository
from backend.app.services.submission_storage import SubmissionFileStore
from backend.app.services.validation import validate_transactions

logger = logging.getLogger(__name__)
MAX_ZIP_MEMBERS = 10
MAX_ZIP_UNCOMPRESSED_BYTES = 80 * 1024 * 1024
MAX_SUBMISSION_ROWS = 100_000
SUPPORTED_EXTENSIONS = {"csv", "xml", "zip"}


class SubmissionContentError(ValueError):
    pass


class SubmissionProcessingService:
    """Shared PostgreSQL-backed processor for portal and SFTP submissions."""

    def __init__(
        self,
        submissions: SubmissionRepository,
        transactions: InvestigationRepository,
        file_store: SubmissionFileStore,
    ) -> None:
        self._submissions = submissions
        self._transactions = transactions
        self._file_store = file_store

    def submit_bytes(
        self,
        *,
        client_id: str,
        file_name: str,
        content: bytes,
        source_channel: str = "WEB_PORTAL",
    ) -> dict:
        if source_channel not in {"WEB_PORTAL", "SFTP"}:
            raise ValueError("Unsupported submission source channel.")
        if not content:
            raise SubmissionContentError("The uploaded file is empty.")
        if len(content) > settings.submission_max_bytes:
            raise SubmissionContentError("The uploaded file exceeds the size limit.")
        safe_name = _safe_file_name(file_name)
        extension = safe_name.rsplit(".", 1)[-1].casefold() if "." in safe_name else ""
        if extension not in SUPPORTED_EXTENSIONS:
            raise SubmissionContentError("Upload a CSV, XML, or ZIP file.")

        submission_id = str(uuid4())
        storage_key = self._file_store.put(submission_id, extension, content)
        try:
            self._submissions.create(
                submission_id=submission_id,
                client_id=client_id,
                source_channel=source_channel,
                file_name=safe_name,
                file_format=extension.upper(),
                storage_key=storage_key,
                sha256=hashlib.sha256(content).hexdigest(),
                byte_size=len(content),
            )
        except Exception:
            self._file_store.delete(storage_key)
            raise

        try:
            self._submissions.mark_processing(submission_id)
            records = _read_records(content, extension)
            if len(records) > MAX_SUBMISSION_ROWS:
                raise SubmissionContentError(
                    f"A submission may contain at most {MAX_SUBMISSION_ROWS} transaction rows."
                )
            entries: list[tuple[int, TransactionInput | None, list[dict]]] = []
            valid_records: list[tuple[int, TransactionInput]] = []
            for row_number, record in enumerate(records, start=1):
                try:
                    transaction = TransactionInput.model_validate(record)
                except ValidationError as error:
                    row_errors = [
                        {
                            "code": f"SCHEMA_{issue['type'].upper().replace('.', '_')}",
                            "field": ".".join(str(part) for part in issue["loc"]),
                            "message": issue["msg"],
                        }
                        for issue in error.errors(include_input=False)
                    ]
                    entries.append((row_number, None, row_errors))
                else:
                    valid_records.append((row_number, transaction))

            validation_results = validate_transactions(
                [transaction for _, transaction in valid_records]
            )
            validation_by_row = {
                row_number: result
                for (row_number, _), result in zip(
                    valid_records, validation_results, strict=True
                )
            }
            processing_rows = []
            invalid_by_row = {row_number: errors for row_number, _, errors in entries}
            transaction_by_row = dict(valid_records)
            for row_number in range(1, len(records) + 1):
                if row_number in invalid_by_row:
                    processing_rows.append(
                        (row_number, None, None, invalid_by_row[row_number])
                    )
                    continue
                transaction = transaction_by_row[row_number]
                result = validation_by_row[row_number]
                processing_rows.append(
                    (
                        row_number,
                        transaction,
                        result,
                        [
                            {
                                "code": issue.code.value,
                                "field": issue.field,
                                "message": issue.message,
                            }
                            for issue in result.exceptions
                        ],
                    )
                )

            self._transactions.save_submission_results(
                submission_id=submission_id,
                client_id=client_id,
                rows=processing_rows,
            )
        except SubmissionContentError as error:
            self._submissions.fail(submission_id, str(error))
        except Exception:
            logger.exception(
                "Submission processing failed",
                extra={"submission_id": submission_id},
            )
            self._submissions.fail(
                submission_id,
                "Processing failed. Contact support with this submission ID.",
            )

        submission = self._submissions.get(
            submission_id,
            client_id=client_id,
            page=1,
            page_size=100,
        )
        if submission is None:
            raise RuntimeError("The new submission could not be retrieved.")
        return submission

    def submit_from_sftp(
        self,
        *,
        client_id: str,
        file_name: str,
        content: bytes,
    ) -> dict:
        return self.submit_bytes(
            client_id=client_id,
            file_name=file_name,
            content=content,
            source_channel="SFTP",
        )

    def get_submission(
        self,
        submission_id: str,
        *,
        client_id: str | None,
        page: int = 1,
        page_size: int = 100,
    ) -> dict | None:
        return self._submissions.get(
            submission_id,
            client_id=client_id,
            page=page,
            page_size=page_size,
        )

    def list_submissions(
        self,
        *,
        client_id: str | None,
        page: int,
        page_size: int,
    ) -> tuple[list[dict], int]:
        return self._submissions.list_for_client(
            client_id=client_id,
            page=page,
            page_size=page_size,
        )


def _safe_file_name(file_name: str) -> str:
    name = file_name.replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(character for character in name if character.isprintable())
    name = name.strip()[:255]
    if not name or name in {".", ".."}:
        raise SubmissionContentError("A valid filename is required.")
    return name


def _read_records(content: bytes, extension: str) -> list[dict[str, str | None]]:
    if extension == "csv":
        return _read_csv(content)
    if extension == "xml":
        return _read_xml(content)
    return _read_zip(content)


def _read_csv(content: bytes) -> list[dict[str, str | None]]:
    try:
        source = content.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise SubmissionContentError("CSV files must use UTF-8 encoding.") from error
    reader = csv.DictReader(io.StringIO(source, newline=""))
    if not reader.fieldnames:
        raise SubmissionContentError("The CSV file has no header row.")
    headers = [header.strip().casefold() if header else "" for header in reader.fieldnames]
    if any(not header for header in headers) or len(set(headers)) != len(headers):
        raise SubmissionContentError("The CSV header row has blank or duplicate fields.")
    reader.fieldnames = headers
    records = []
    for source_record in reader:
        record = {
            header: value.strip() if isinstance(value, str) else value
            for header, value in source_record.items()
            if header is not None
        }
        if None in source_record:
            record["extra_columns"] = ",".join(source_record[None] or [])
        records.append(record)
    if not records:
        raise SubmissionContentError("The CSV file contains no transaction rows.")
    return records


def _read_xml(content: bytes) -> list[dict[str, str | None]]:
    try:
        xml_text = content.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise SubmissionContentError("XML files must use UTF-8 encoding.") from error
    upper_content = xml_text.upper()
    if "<!DOCTYPE" in upper_content or "<!ENTITY" in upper_content:
        raise SubmissionContentError("XML document type declarations are not allowed.")
    try:
        root = ElementTree.fromstring(xml_text)
    except ElementTree.ParseError as error:
        raise SubmissionContentError("The XML file is malformed.") from error

    transaction_nodes = [
        element
        for element in root.iter()
        if _local_name(element.tag) == "transaction"
    ]
    if not transaction_nodes:
        raise SubmissionContentError("The XML file contains no transaction elements.")
    records: list[dict[str, str | None]] = []
    for transaction in transaction_nodes:
        record: dict[str, str | None] = {}
        for child in list(transaction):
            field = _local_name(child.tag)
            if field in record:
                raise SubmissionContentError(
                    "An XML transaction contains duplicate field names."
                )
            record[field] = child.text.strip() if child.text else ""
        records.append(record)
    return records


def _read_zip(content: bytes) -> list[dict[str, str | None]]:
    try:
        archive = zipfile.ZipFile(io.BytesIO(content))
    except zipfile.BadZipFile as error:
        raise SubmissionContentError("The ZIP file is malformed.") from error
    with archive:
        members = archive.infolist()
        if len(members) > MAX_ZIP_MEMBERS:
            raise SubmissionContentError("The ZIP file has too many entries.")
        total_uncompressed = 0
        records: list[dict[str, str | None]] = []
        supported_count = 0
        for member in members:
            member_path = PurePosixPath(member.filename)
            mode = member.external_attr >> 16
            if (
                member_path.is_absolute()
                or ".." in member_path.parts
                or "\\" in member.filename
                or stat.S_ISLNK(mode)
            ):
                raise SubmissionContentError("The ZIP file contains an unsafe path.")
            if member.is_dir():
                continue
            if member.flag_bits & 0x1:
                raise SubmissionContentError("Encrypted ZIP entries are not supported.")
            extension = member_path.suffix.casefold()
            if extension not in {".csv", ".xml"}:
                raise SubmissionContentError(
                    "ZIP files may contain only CSV and XML transaction files."
                )
            supported_count += 1
            total_uncompressed += member.file_size
            if total_uncompressed > MAX_ZIP_UNCOMPRESSED_BYTES:
                raise SubmissionContentError(
                    "The uncompressed ZIP contents exceed the size limit."
                )
            member_content = archive.read(member)
            if extension == ".csv":
                records.extend(_read_csv(member_content))
            else:
                records.extend(_read_xml(member_content))
        if supported_count == 0 or not records:
            raise SubmissionContentError("The ZIP file contains no transaction rows.")
        return records


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].casefold()
