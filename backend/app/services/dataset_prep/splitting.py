"""Chronological leakage-free splitting and training-partition-only preprocessing."""

from dataclasses import dataclass
from datetime import datetime

import numpy as np

from app.api.schemas.datasets import ScalerMetadata, SplitSummary


@dataclass(frozen=True)
class SplitIndices:
    train: np.ndarray
    val: np.ndarray
    test: np.ndarray
    summaries: list[SplitSummary]
    split_note: str


def chronological_split_indices(
    target_timestamps: list[datetime],
    input_start_timestamps: list[datetime],
    *,
    train_ratio: float = 0.7,
    val_ratio: float = 0.15,
) -> SplitIndices:
    """Partition sequences strictly chronologically by target timestamp (never randomly).

    Ensures:
    - All validation targets occur strictly at or after the last training target.
    - All test targets occur strictly at or after the last validation target.
    - No validation/test target ever enters the training target set.
    """
    n = len(target_timestamps)
    if n < 3:
        raise ValueError(
            f"At least 3 valid sequences are required for train/val/test chronological splitting (got {n})."
        )
    if train_ratio + val_ratio >= 0.98:
        raise ValueError("train_ratio + val_ratio must leave room for a non-empty test partition.")

    order = np.argsort([ts.timestamp() for ts in target_timestamps])
    train_end = max(1, int(n * train_ratio))
    val_end = max(train_end + 1, int(n * (train_ratio + val_ratio)))
    if val_end >= n:
        val_end = n - 1
        if train_end >= val_end:
            train_end = max(1, val_end - 1)

    train_idx = order[:train_end]
    val_idx = order[train_end:val_end]
    test_idx = order[val_end:]

    def _summarize(label: str, indices: np.ndarray) -> SplitSummary:
        t_times = [target_timestamps[i] for i in indices]
        in_times = [input_start_timestamps[i] for i in indices]
        return SplitSummary(
            partition=label,  # type: ignore[arg-type]
            sample_count=len(indices),
            first_target_utc=min(t_times) if t_times else None,
            last_target_utc=max(t_times) if t_times else None,
            first_input_utc=min(in_times) if in_times else None,
            last_input_utc=max(in_times) if in_times else None,
        )

    summaries = [
        _summarize("train", train_idx),
        _summarize("val", val_idx),
        _summarize("test", test_idx),
    ]
    note = (
        "Sequences are partitioned strictly chronologically by target_timestamp. "
        "No validation or test target appears in training labels. Input windows at "
        "partition boundaries may reference historical observations strictly prior to "
        "their own target timestamp."
    )
    return SplitIndices(
        train=train_idx,
        val=val_idx,
        test=test_idx,
        summaries=summaries,
        split_note=note,
    )


class TrainingOnlyPreprocessor:
    """Fits median imputer and z-score scaler EXCLUSIVELY on the training partition."""

    def __init__(self, feature_names: list[str]) -> None:
        self.feature_names = list(feature_names)
        self.medians_: np.ndarray | None = None
        self.means_: np.ndarray | None = None
        self.stds_: np.ndarray | None = None

    def fit(self, X_train: np.ndarray) -> "TrainingOnlyPreprocessor":
        """Fit per-feature medians, means, and stds using ONLY training tensor `X_train`."""
        n_features = X_train.shape[-1]
        flat = X_train.reshape(-1, n_features).astype(np.float64)

        medians = np.zeros(n_features, dtype=np.float64)
        means = np.zeros(n_features, dtype=np.float64)
        stds = np.ones(n_features, dtype=np.float64)

        for f in range(n_features):
            col = flat[:, f]
            finite = col[np.isfinite(col)]
            if finite.size == 0:
                medians[f] = 0.0
                means[f] = 0.0
                stds[f] = 1.0
                continue
            med = float(np.median(finite))
            medians[f] = med
            filled = np.where(np.isfinite(col), col, med)
            means[f] = float(np.mean(filled))
            std_val = float(np.std(filled))
            stds[f] = std_val if std_val > 1e-8 else 1.0

        self.medians_ = medians
        self.means_ = means
        self.stds_ = stds
        return self

    def transform(self, X: np.ndarray) -> np.ndarray:
        """Apply training-fitted imputation and z-score standardization without refitting."""
        if self.medians_ is None or self.means_ is None or self.stds_ is None:
            raise RuntimeError("Preprocessor must be fitted on training data before transform().")

        out = X.astype(np.float64, copy=True)
        for f in range(out.shape[-1]):
            slice_f = out[..., f]
            filled = np.where(np.isfinite(slice_f), slice_f, self.medians_[f])
            out[..., f] = (filled - self.means_[f]) / self.stds_[f]
        return out.astype(np.float32)

    def to_metadata(self) -> ScalerMetadata:
        if self.medians_ is None or self.means_ is None or self.stds_ is None:
            raise RuntimeError("Preprocessor not fitted yet.")
        return ScalerMetadata(
            fitted_on_partition="train",
            method="zscore_standardization",
            feature_names=self.feature_names,
            means=[round(float(x), 6) for x in self.means_],
            stds=[round(float(x), 6) for x in self.stds_],
            imputer_medians=[round(float(x), 6) for x in self.medians_],
        )
