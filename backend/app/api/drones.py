from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse

from app.core.config import Settings, get_settings
from app.schemas.drones import DroneCatalog, DroneDetail
from app.services.drones import DroneCatalogService, DroneCatalogUnavailable

router = APIRouter(prefix="/drones", tags=["drones"])


def get_drone_catalog(
    settings: Annotated[Settings, Depends(get_settings)],
    brand: Annotated[
        Literal["dji", "parrot", "autel", "hubsan", "skydio"], Query(description="无人机品牌")
    ] = "dji",
) -> DroneCatalogService:
    if brand == "hubsan":
        return DroneCatalogService(
            settings.hubsan_documents_dir / "机型参数目录",
            manufacturer="Hubsan",
            documents_root=settings.hubsan_documents_dir,
        )
    if brand == "skydio":
        return DroneCatalogService(
            settings.skydio_documents_dir / "机型参数目录",
            manufacturer="Skydio",
            documents_root=settings.skydio_documents_dir,
        )
    if brand == "autel":
        return DroneCatalogService(
            settings.autel_documents_dir / "机型参数目录",
            manufacturer="Autel",
            documents_root=settings.autel_documents_dir,
        )
    if brand == "parrot":
        return DroneCatalogService(settings.parrot_documents_dir, manufacturer="Parrot")
    return DroneCatalogService(settings.drone_documents_dir)


@router.get("", response_model=DroneCatalog)
def list_drones(
    service: Annotated[DroneCatalogService, Depends(get_drone_catalog)],
) -> DroneCatalog:
    try:
        return service.catalog()
    except DroneCatalogUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.get("/{slug}", response_model=DroneDetail)
def get_drone(
    slug: str,
    service: Annotated[DroneCatalogService, Depends(get_drone_catalog)],
) -> DroneDetail:
    try:
        detail = service.detail(slug)
    except DroneCatalogUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if detail is None:
        raise HTTPException(status_code=404, detail="未找到该无人机型号。")
    return detail


@router.get("/{slug}/documents/{document_id}", response_class=FileResponse)
def get_drone_document(
    slug: str,
    document_id: str,
    service: Annotated[DroneCatalogService, Depends(get_drone_catalog)],
) -> FileResponse:
    try:
        path = service.pdf(slug, document_id)
    except DroneCatalogUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if path is None:
        raise HTTPException(status_code=404, detail="未找到该型号的 PDF 文档。")
    return FileResponse(
        path, media_type="application/pdf", filename=path.name,
        content_disposition_type="inline", headers={"X-Content-Type-Options": "nosniff"},
    )
