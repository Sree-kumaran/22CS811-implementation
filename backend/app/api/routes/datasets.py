"""FastAPI routes for dataset readiness audit, LSTM/ConvLSTM preparation, and artifact metadata."""

from fastapi import APIRouter, Depends, HTTPException

from app.api.dependencies import get_mongo_manager
from app.api.schemas.datasets import (
    ConvLstmPrepareRequest,
    DatasetListResponse,
    DatasetMetadata,
    DatasetPrepareResponse,
    DatasetReadinessResponse,
    LstmPrepareRequest,
)
from app.core.config import Settings, get_settings
from app.db.mongo import MongoManager
from app.services.dataset_prep.artifacts import (
    list_dataset_summaries,
    load_dataset_metadata,
)
from app.services.dataset_prep.audit import audit_database_readiness
from app.services.dataset_prep.orchestrator import (
    prepare_convlstm_dataset,
    prepare_lstm_dataset,
)

router = APIRouter(prefix="/datasets", tags=["datasets"])


@router.get(
    "/readiness",
    response_model=DatasetReadinessResponse,
    summary="Audit MongoDB data readiness for LSTM and ConvLSTM datasets",
)
def get_dataset_readiness(
    settings: Settings = Depends(get_settings),
    mongo_manager: MongoManager = Depends(get_mongo_manager),
) -> DatasetReadinessResponse:
    """Perform a strictly read-only audit of persisted data and model readiness."""
    return audit_database_readiness(settings, mongo_manager)


@router.post(
    "/prepare/lstm",
    response_model=DatasetPrepareResponse,
    summary="Prepare a reproducible, leakage-free LSTM dataset",
)
def prepare_lstm(
    payload: LstmPrepareRequest,
    settings: Settings = Depends(get_settings),
    mongo_manager: MongoManager = Depends(get_mongo_manager),
) -> DatasetPrepareResponse:
    db = mongo_manager.get_database()
    try:
        return prepare_lstm_dataset(payload, settings=settings, db=db)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post(
    "/prepare/convlstm",
    response_model=DatasetPrepareResponse,
    summary="Prepare a reproducible, mask-preserving ConvLSTM grid dataset",
)
def prepare_convlstm(
    payload: ConvLstmPrepareRequest,
    settings: Settings = Depends(get_settings),
    mongo_manager: MongoManager = Depends(get_mongo_manager),
) -> DatasetPrepareResponse:
    db = mongo_manager.get_database()
    try:
        return prepare_convlstm_dataset(payload, settings=settings, db=db)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get(
    "",
    response_model=DatasetListResponse,
    summary="List versioned derived dataset summaries",
)
def list_datasets(
    settings: Settings = Depends(get_settings),
) -> DatasetListResponse:
    items = list_dataset_summaries(settings)
    return DatasetListResponse(count=len(items), datasets=items)


@router.get(
    "/{dataset_id}",
    response_model=DatasetMetadata,
    summary="Get full metadata manifest for one dataset version",
)
def get_dataset(
    dataset_id: str,
    settings: Settings = Depends(get_settings),
) -> DatasetMetadata:
    meta = load_dataset_metadata(settings, dataset_id)
    if meta is None:
        raise HTTPException(
            status_code=404,
            detail=f"Dataset '{dataset_id}' was not found.",
        )
    return meta
