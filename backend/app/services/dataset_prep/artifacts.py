"""Versioned local artifact persistence for derived datasets (keeps raw MongoDB untouched)."""

import hashlib
import json
from pathlib import Path
from typing import Any

import numpy as np

from app.api.schemas.datasets import DatasetMetadata, DatasetSummaryItem
from app.core.config import BACKEND_DIR, Settings

METADATA_FILENAME = "metadata.json"
ARCHIVE_FILENAME = "dataset.npz"


def resolve_artifacts_root(settings: Settings) -> Path:
    configured = Path(settings.dataset_artifacts_dir)
    if configured.is_absolute():
        return configured
    return BACKEND_DIR / configured


def compute_config_hash(config_payload: dict[str, Any]) -> str:
    canonical = json.dumps(config_payload, sort_keys=True, default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:12]


def save_dataset_artifact(
    settings: Settings,
    metadata: DatasetMetadata,
    arrays: dict[str, np.ndarray],
) -> None:
    """Persist metadata.json and compressed dataset.npz under a versioned directory."""
    root = resolve_artifacts_root(settings)
    target_dir = root / metadata.dataset_id
    target_dir.mkdir(parents=True, exist_ok=True)

    np.savez_compressed(target_dir / ARCHIVE_FILENAME, **arrays)
    metadata_path = target_dir / METADATA_FILENAME
    metadata_path.write_text(
        json.dumps(metadata.model_dump(mode="json"), indent=2),
        encoding="utf-8",
    )


def load_dataset_metadata(settings: Settings, dataset_id: str) -> DatasetMetadata | None:
    """Load metadata for a stored dataset version, protecting against path traversal."""
    safe_id = Path(dataset_id).name
    if safe_id != dataset_id or not safe_id:
        return None
    metadata_path = resolve_artifacts_root(settings) / safe_id / METADATA_FILENAME
    if not metadata_path.is_file():
        return None
    raw = json.loads(metadata_path.read_text(encoding="utf-8"))
    return DatasetMetadata(**raw)


def list_dataset_summaries(settings: Settings) -> list[DatasetSummaryItem]:
    """List available versioned datasets sorted newest first without exposing host paths."""
    root = resolve_artifacts_root(settings)
    if not root.exists():
        return []

    items: list[DatasetSummaryItem] = []
    for entry in root.iterdir():
        if not entry.is_dir():
            continue
        meta_path = entry / METADATA_FILENAME
        if not meta_path.is_file():
            continue
        try:
            meta = DatasetMetadata(**json.loads(meta_path.read_text(encoding="utf-8")))
        except (ValueError, OSError):
            continue
        items.append(
            DatasetSummaryItem(
                dataset_id=meta.dataset_id,
                dataset_kind=meta.dataset_kind,
                version_tag=meta.version_tag,
                generated_at_utc=meta.generated_at_utc,
                target_definition=meta.target_definition,
                valid_sequences=meta.sequence_summary.valid_sequences,
                input_shape=meta.sequence_summary.input_shape,
                splits=meta.splits,
            )
        )

    items.sort(key=lambda item: item.generated_at_utc, reverse=True)
    return items
