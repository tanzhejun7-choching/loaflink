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
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError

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
    ShortlinkCreate,
    create_short_url_with_source,
    DEFAULT_SHORT_LINK_ORIGIN,
)
from ..database import SessionLocal
from ..models import Barcodes, BulkJobs, BulkUploadRows, QRcodes, ShortUrls, Users


router = APIRouter(prefix="/bulk", tags=["Bulk upload"])
MAX_FILE_SIZE = 10 * 1024 * 1024


class OutputType(str, Enum):
    short_links = "short-links"
    qr_codes = "qr-codes"
    barcodes = "barcodes"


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
    output_url: str | None = Field(default=None, description="Share address saved for a created or reused resource. QR codes and barcodes return their public scan address.")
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
# Review a short-link file
# --------------------------------------
@router.post("/review/short-links", status_code=status.HTTP_200_OK)
def review_short_links(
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
    return review_rows(read_file(file), ShortlinkCreate, defaults)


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
def find_existing_job(db, user_id: int, key: str, request_hash: str):
    job = db.execute(
        select(BulkJobs).where(
            BulkJobs.user_id == user_id,
            BulkJobs.idempotency_key == key,
        )
    ).scalar_one_or_none()
    if job and job.request_hash != request_hash:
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
    model = {
        OutputType.short_links: ShortlinkCreate,
        OutputType.qr_codes: QRcodeRequest,
        OutputType.barcodes: BarcodeRequest,
    }[request.output_type]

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

    payload = json.dumps(request.model_dump(mode="json"), sort_keys=True)
    request_hash = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    job = find_existing_job(db, user.user_id, idempotency_key, request_hash)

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
            job = find_existing_job(db, user.user_id, idempotency_key, request_hash)
            if job is None:
                raise

    response.headers["Location"] = f"/bulk/jobs/{job.job_id}"
    if job.status != "completed":
        background_tasks.add_task(process_bulk_job, job.job_id)
    return BulkJobCreated(job_id=job.job_id)


def resource_exists(db, user: Users, output_type: str, request: BaseModel) -> bool:
    if output_type == OutputType.short_links.value:
        query = select(ShortUrls.shortlink_id).where(
            ShortUrls.original_url == request.original_url,
            ShortUrls.is_active.is_(True),
        )
        if request.path_style == PathStyle.automatic:
            query = query.where(ShortUrls.path_style == PathStyle.automatic.value)
        else:
            query = query.where(
                ShortUrls.path_style == request.path_style.value,
                ShortUrls.domain == request.domain,
                ShortUrls.custom_path == request.custom_path,
                ShortUrls.title == request.title,
                ShortUrls.copy_format == request.copy_format.value,
            )
    elif output_type == OutputType.qr_codes.value:
        query = select(QRcodes.qrcode_id).where(
            QRcodes.user_id == user.user_id,
            QRcodes.original_url == request.original_url,
            QRcodes.title == (request.title.strip() if request.title else None),
            QRcodes.pattern == request.pattern.value,
            QRcodes.corners == request.corners.value,
            QRcodes.color == request.color.value,
            QRcodes.frame == request.frame.value,
            QRcodes.caption == request.caption.value,
            QRcodes.is_active.is_(True),
            or_(QRcodes.expires_at.is_(None), QRcodes.expires_at > func.now()),
        )
    else:
        query = select(Barcodes.barcode_id).where(
            Barcodes.user_id == user.user_id,
            Barcodes.original_url == request.original_url,
            Barcodes.title == (request.title.strip() if request.title else None),
            Barcodes.height == request.height.value,
            Barcodes.color == request.color.value,
            Barcodes.frame == request.frame.value,
            Barcodes.caption == request.caption,
            Barcodes.is_active.is_(True),
            or_(Barcodes.expires_at.is_(None), Barcodes.expires_at > func.now()),
        )
    return db.execute(query.limit(1)).scalar_one_or_none() is not None


def process_bulk_job(job_id: UUID) -> None:
    """Create or reuse each requested resource and save the row outcome."""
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

        models = {
            OutputType.short_links.value: ShortlinkCreate,
            OutputType.qr_codes.value: QRcodeRequest,
            OutputType.barcodes.value: BarcodeRequest,
        }
        rows = db.execute(
            select(BulkUploadRows)
            .where(BulkUploadRows.job_id == job_id)
            .order_by(BulkUploadRows.row_number)
        ).scalars().all()

        for row in rows:
            row.status = "processing"
            db.commit()
            try:
                request = models[job.output_type].model_validate(
                    {**job.batch_defaults, **row.row_input}
                )
                reused = resource_exists(db, user, job.output_type, request)

                if job.output_type == OutputType.short_links.value:
                    result = asyncio.run(
                        create_short_url_with_source(user, db, request, "batch")
                    )
                    item_id, output_url = result.shortlink_id, result.short_link
                elif job.output_type == OutputType.qr_codes.value:
                    result = create_qrcode_with_source(request, user, db, "batch")
                    item_id = result.qrcode_id
                    output_url = f"{DEFAULT_SHORT_LINK_ORIGIN}{result.qr_code_url}"
                else:
                    result = create_barcode_with_source(request, user, db, "batch")
                    item_id = result.barcode_id
                    output_url = f"{DEFAULT_SHORT_LINK_ORIGIN}{result.barcode_url}"

                row = db.get(BulkUploadRows, (job_id, row.row_number))
                row.status = "reused" if reused else "created"
                row.output_item_id = item_id
                row.output_url = output_url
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
        query.order_by(BulkUploadRows.row_number)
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
                output_item_id=record.output_item_id,
                output_url=record.output_url,
                error=record.error,
            )
            for record in records
        ],
    )
