import csv
import asyncio
import hashlib
import io
import json
from datetime import datetime, timezone
from enum import Enum
from uuid import UUID, uuid4

from fastapi import APIRouter, BackgroundTasks, File, Form, Header, HTTPException, Path, Query, Response, UploadFile, status
from openpyxl import load_workbook
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload

from .auth import db_dependency, user_dependency
from .barcode import (
    BarcodeRequest,
    Color as BarcodeColor,
    Frame as BarcodeFrame,
    Height,
    create_barcode_with_source,
)
from .qrcode import (
    Caption as QRCaption,
    Color as QRColor,
    Corners,
    Frame as QRFrame,
    Pattern,
    QRcodeRequest,
    create_qrcode_with_source,
)
from .shorturl import (
    CopyFormat,
    PathStyle,
    ShortUrlCreate,
    create_short_url_with_source,
    DEFAULT_SHORT_URL_ORIGIN,
)
from ..database import SessionLocal
from ..models import BulkJobs, BulkUploadRows, Users


router = APIRouter(prefix="/bulk", tags=["Bulk upload"])
MAX_FILE_SIZE = 10 * 1024 * 1024


class OutputType(str, Enum):
    short_urls = "short-urls"
    qr_codes = "qr-codes"
    barcodes = "barcodes"


RESOURCE_MODELS = {
    OutputType.short_urls: ShortUrlCreate,
    OutputType.qr_codes: QRcodeRequest,
    OutputType.barcodes: BarcodeRequest,
}


class UploadedRow(BaseModel):
    row: int
    values: dict[str, str]


class BulkJobRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    row: int = Field(gt=0)
    values: dict[str, object]


class BulkJobCreate(BaseModel):
    output_type: OutputType
    batch_defaults: dict[str, object] = Field(default_factory=dict)
    rows: list[BulkJobRow] = Field(min_length=1)

    @field_validator("rows")
    @classmethod
    def rows_must_be_unique(cls, rows: list[BulkJobRow]) -> list[BulkJobRow]:
        row_numbers = [row.row for row in rows]
        if len(row_numbers) != len(set(row_numbers)):
            raise ValueError("row values must be unique")
        return rows


class BulkJobCreated(BaseModel):
    job_id: UUID


class BulkJobProgress(BaseModel):
    job_id: UUID
    output_type: OutputType
    status: str
    total: int
    processed: int
    created: int
    reused: int
    failed: int


class BulkRowStatus(str, Enum):
    queued = "queued"
    processing = "processing"
    created = "created"
    reused = "reused"
    failed = "failed"


class BulkRowResult(BaseModel):
    row: int
    values: dict[str, object] = Field(description="Submitted row values, including original_url and any per-row settings.")
    status: BulkRowStatus
    output_item_id: int | None = None
    output_url: str | None = Field(default=None, description="Current share address of the resource, or null if it was deleted.")
    error: dict | None = None


class BulkRowsPage(BaseModel):
    page: int
    limit: int
    total: int
    items: list[BulkRowResult]


def read_file(file: UploadFile) -> list[UploadedRow]:
    """Read a CSV or the first worksheet in an XLSX file."""
    filename = file.filename or ""
    content = file.file.read(MAX_FILE_SIZE + 1)
    if len(content) > MAX_FILE_SIZE:
        raise HTTPException(status_code=413, detail="File must be 10 MiB or smaller")

    if filename.lower().endswith(".csv"):
        try:
            table = list(csv.reader(io.StringIO(content.decode("utf-8-sig"))))
        except UnicodeDecodeError as exc:
            raise HTTPException(status_code=400, detail="The CSV file could not be read") from exc
    elif filename.lower().endswith(".xlsx"):
        try:
            workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
            table = list(workbook.worksheets[0].iter_rows(values_only=True))
        except Exception as exc:
            raise HTTPException(status_code=400, detail="The Excel file could not be read") from exc
        finally:
            if "workbook" in locals():
                workbook.close()
    else:
        raise HTTPException(status_code=415, detail="Upload a CSV or XLSX file")

    if not table:
        raise HTTPException(status_code=422, detail="The file is empty")

    headers = []
    for value in table[0]:
        header = str(value or "").strip().lower().split("(", 1)[0].strip()
        headers.append(header.replace(" ", "_"))
    if "original_url" not in headers:
        raise HTTPException(status_code=422, detail="The file needs an original_url column")
    if len(headers) != len(set(headers)):
        raise HTTPException(status_code=422, detail="The file has duplicate column headers")

    rows = []
    for row_number, cells in enumerate(table[1:], start=2):
        values = {
            header: str(cells[index]).strip()
            for index, header in enumerate(headers)
            if index < len(cells) and cells[index] is not None and str(cells[index]).strip()
        }
        if values:
            rows.append(UploadedRow(row=row_number, values=values))
    return rows


def review_rows(rows: list[UploadedRow], model: type[BaseModel], defaults: dict) -> dict:
    defaults = {key: value for key, value in defaults.items() if value not in (None, "")}
    results = []
    for row in rows:
        try:
            values = model.model_validate({**defaults, **row.values}).model_dump(
                mode="json",
                exclude_none=True,
            )
            results.append({"row": row.row, "status": "ready", "values": values})
        except ValidationError as exc:
            issue = exc.errors()[0]
            field = ".".join(str(part) for part in issue["loc"]) or "settings"
            results.append({
                "row": row.row,
                "status": "invalid",
                "error": {"field": field, "message": issue["msg"]},
            })

    return {
        "total": len(results),
        "ready": sum(row["status"] == "ready" for row in results),
        "invalid": sum(row["status"] == "invalid" for row in results),
        "rows": results,
    }


# --------------------------------------
# Review a short-url file
# --------------------------------------
@router.post("/review/short-urls", status_code=status.HTTP_200_OK)
def review_short_urls(
    user: user_dependency,
    file: UploadFile = File(...),
    title: str | None = Form(None, max_length=64),
    path_style: PathStyle = Form(PathStyle.automatic),
    custom_path: str | None = Form(None, max_length=64),
    copy_format: CopyFormat = Form(CopyFormat.link),
    domain: str | None = Form(None, max_length=253),
):
    defaults = {
        "title": title,
        "path_style": path_style,
        "custom_path": custom_path,
        "copy_format": copy_format,
        "domain": domain,
    }
    return review_rows(read_file(file), ShortUrlCreate, defaults)


# --------------------------------------
# Review a QR-code file
# --------------------------------------
@router.post("/review/qr-codes", status_code=status.HTTP_200_OK)
def review_qr_codes(
    user: user_dependency,
    file: UploadFile = File(...),
    title: str | None = Form(None, max_length=80),
    pattern: Pattern = Form(Pattern.square),
    corners: Corners = Form(Corners.square),
    color: QRColor = Form(QRColor.brown),
    frame: QRFrame = Form(QRFrame.none),
    caption: QRCaption = Form(QRCaption.none),
):
    defaults = {
        "title": title,
        "pattern": pattern,
        "corners": corners,
        "color": color,
        "frame": frame,
        "caption": caption,
    }
    return review_rows(read_file(file), QRcodeRequest, defaults)


# --------------------------------------
# Review a barcode file
# --------------------------------------
@router.post("/review/barcodes", status_code=status.HTTP_200_OK)
def review_barcodes(
    user: user_dependency,
    file: UploadFile = File(...),
    title: str | None = Form(None, max_length=80),
    height: Height = Form(Height.standard),
    color: BarcodeColor = Form(BarcodeColor.black),
    frame: BarcodeFrame = Form(BarcodeFrame.none),
    caption: str | None = Form(None, max_length=200),
):
    defaults = {
        "title": title,
        "height": height,
        "color": color,
        "frame": frame,
        "caption": caption,
    }
    return review_rows(read_file(file), BarcodeRequest, defaults)


# --------------------------------------
# Submit a reviewed bulk job
# --------------------------------------
def find_existing_job(db, user_id: int, key: str, request_hash: str, legacy_hash: str | None = None):
    job = db.execute(
        select(BulkJobs).where(
            BulkJobs.user_id == user_id,
            BulkJobs.idempotency_key == key,
        )
    ).scalar_one_or_none()
    if job and job.request_hash not in (request_hash, legacy_hash):
        raise HTTPException(
            status_code=409,
            detail="Idempotency-Key was already used with a different request",
        )
    return job


@router.post(
    "/jobs",
    response_model=BulkJobCreated,
    status_code=status.HTTP_202_ACCEPTED,
)
def create_bulk_job(
    user: user_dependency,
    db: db_dependency,
    background_tasks: BackgroundTasks,
    response: Response,
    request: BulkJobCreate,
    idempotency_key: str = Header(..., alias="Idempotency-Key", min_length=1, max_length=255),
):
    model = RESOURCE_MODELS[request.output_type]

    for row in request.rows:
        try:
            model.model_validate({**request.batch_defaults, **row.values})
        except ValidationError as exc:
            issue = exc.errors()[0]
            field = ".".join(str(part) for part in issue["loc"]) or "settings"
            raise HTTPException(
                status_code=422,
                detail={"row": row.row, "field": field, "message": issue["msg"]},
            ) from exc

    request_data = request.model_dump(mode="json")
    payload = json.dumps(request_data, sort_keys=True)
    request_hash = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    # Jobs created before the rename used the old output type in their hash.
    legacy_hash = None
    if request.output_type == OutputType.short_urls:
        legacy_data = {**request_data, "output_type": "short-links"}
        legacy_payload = json.dumps(legacy_data, sort_keys=True)
        legacy_hash = hashlib.sha256(legacy_payload.encode("utf-8")).hexdigest()
    job = find_existing_job(db, user.user_id, idempotency_key, request_hash, legacy_hash)

    if job is None:
        job = BulkJobs(
            job_id=uuid4(),
            user_id=user.user_id,
            idempotency_key=idempotency_key,
            request_hash=request_hash,
            output_type=request.output_type.value,
            batch_defaults=request.batch_defaults,
        )
        db.add(job)
        db.add_all([
            BulkUploadRows(job_id=job.job_id, row_number=row.row, row_input=row.values)
            for row in request.rows
        ])
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            job = find_existing_job(db, user.user_id, idempotency_key, request_hash, legacy_hash)
            if job is None:
                raise

    response.headers["Location"] = f"/bulk/jobs/{job.job_id}"
    if job.status != "completed":
        background_tasks.add_task(process_bulk_job, job.job_id)
    return BulkJobCreated(job_id=job.job_id)


def process_bulk_job(job_id: UUID) -> None:
    """Process each row using the same creation rules as the single-item API."""
    with SessionLocal() as db:
        job = db.execute(
            select(BulkJobs).where(BulkJobs.job_id == job_id).with_for_update()
        ).scalar_one_or_none()
        if job is None or job.status in {"processing", "completed"}:
            return

        user = db.get(Users, job.user_id)
        if user is None:
            return
        job.status = "processing"
        db.commit()

        rows = db.execute(
            select(BulkUploadRows)
            .where(BulkUploadRows.job_id == job_id)
            .order_by(BulkUploadRows.row_number)
        ).scalars().all()

        for row in rows:
            row.status = "processing"
            db.commit()
            try:
                request = RESOURCE_MODELS[OutputType(job.output_type)].model_validate(
                    {**job.batch_defaults, **row.row_input}
                )

                # The creation function tells us whether it created or reused the item.
                if job.output_type == OutputType.short_urls.value:
                    result, created = asyncio.run(
                        create_short_url_with_source(user, db, request, "batch", return_created=True)
                    )
                    resource_id = result.short_url_id
                elif job.output_type == OutputType.qr_codes.value:
                    result, created = create_qrcode_with_source(
                        request, user, db, "batch", return_created=True
                    )
                    resource_id = result.qrcode_id
                else:
                    result, created = create_barcode_with_source(
                        request, user, db, "batch", return_created=True
                    )
                    resource_id = result.barcode_id

                row = db.get(BulkUploadRows, (job_id, row.row_number))
                row.status = "created" if created else "reused"
                if job.output_type == OutputType.short_urls.value:
                    row.short_url_id = resource_id
                elif job.output_type == OutputType.qr_codes.value:
                    row.qrcode_id = resource_id
                else:
                    row.barcode_id = resource_id
                row.error = None
                db.commit()
            except Exception as exc:
                db.rollback()
                row = db.get(BulkUploadRows, (job_id, row.row_number))
                row.status = "failed"
                message = exc.detail if isinstance(exc, HTTPException) else str(exc)
                row.error = {"code": "processing_error", "message": str(message)}
                db.commit()

        job = db.get(BulkJobs, job_id)
        job.status = "completed"
        job.completed_at = datetime.now(timezone.utc)
        db.commit()


def get_owned_job(db, job_id: UUID, user_id: int) -> BulkJobs:
    job = db.get(BulkJobs, job_id)
    if job is None or job.user_id != user_id:
        raise HTTPException(status_code=404, detail="Bulk job not found")
    return job


# --------------------------------------
# Get bulk job progress
# --------------------------------------
@router.get("/jobs/{job_id}", response_model=BulkJobProgress)
def get_bulk_job_progress(
    user: user_dependency,
    db: db_dependency,
    job_id: UUID = Path(...),
):
    job = get_owned_job(db, job_id, user.user_id)
    counts = dict(db.execute(
        select(BulkUploadRows.status, func.count())
        .where(BulkUploadRows.job_id == job_id)
        .group_by(BulkUploadRows.status)
    ).all())

    created = counts.get("created", 0)
    reused = counts.get("reused", 0)
    failed = counts.get("failed", 0)
    return BulkJobProgress(
        job_id=job.job_id,
        output_type=job.output_type,
        status=job.status,
        total=sum(counts.values()),
        processed=created + reused + failed,
        created=created,
        reused=reused,
        failed=failed,
    )


# --------------------------------------
# List bulk job rows
# --------------------------------------
def get_output_url(row: BulkUploadRows) -> str | None:
    if row.short_url:
        return row.short_url.short_url
    if row.qrcode:
        return f"{DEFAULT_SHORT_URL_ORIGIN}{row.qrcode.qr_code_url}"
    if row.barcode:
        return f"{DEFAULT_SHORT_URL_ORIGIN}{row.barcode.barcode_url}"
    return None


@router.get("/jobs/{job_id}/rows", response_model=BulkRowsPage)
def list_bulk_job_rows(
    user: user_dependency,
    db: db_dependency,
    job_id: UUID = Path(...),
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=100),
    row_status: BulkRowStatus | None = Query(None, alias="status"),
):
    get_owned_job(db, job_id, user.user_id)
    query = select(BulkUploadRows).where(BulkUploadRows.job_id == job_id)
    if row_status is not None:
        query = query.where(BulkUploadRows.status == row_status.value)

    total = db.scalar(
        select(func.count()).select_from(query.subquery())
    )
    records = db.execute(
        query.options(
            selectinload(BulkUploadRows.short_url),
            selectinload(BulkUploadRows.qrcode),
            selectinload(BulkUploadRows.barcode),
        ).order_by(BulkUploadRows.row_number)
        .offset((page - 1) * limit)
        .limit(limit)
    ).scalars().all()
    return BulkRowsPage(
        page=page,
        limit=limit,
        total=total,
        items=[
            BulkRowResult(
                row=record.row_number,
                values=record.row_input,
                status=record.status,
                output_item_id=record.short_url_id or record.qrcode_id or record.barcode_id,
                output_url=get_output_url(record),
                error=record.error,
            )
            for record in records
        ],
    )
