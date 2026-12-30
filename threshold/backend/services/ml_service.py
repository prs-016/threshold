from __future__ import annotations

import logging
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import Dict, List, Optional

from sqlalchemy import text
from sqlalchemy.orm import Session

from score_pipeline import _days_from_score

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# ML model imports — resolved via sys.path. Everything here is optional: the
# API keeps working (heuristic scoring) when numpy models or torch are missing.
# ---------------------------------------------------------------------------
_BACKEND_DIR = Path(__file__).resolve().parents[1]
_ML_DIR = _BACKEND_DIR.parent / "ml"
_ML_MODELS_DIR = _ML_DIR / "models"
SAVED_MODELS_DIR = _ML_DIR / "saved_models"
CLASSIFIER_PATH = SAVED_MODELS_DIR / "tipping_point_classifier.json"
THRESHOLD_NET_PATH = SAVED_MODELS_DIR / "threshold_net_best.pt"

for _path in (str(_ML_DIR.parent), str(_ML_MODELS_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

_ML_AVAILABLE = False
_TippingPointClassifier = None
_DaysToThresholdForecaster = None
try:
    from tipping_point_classifier import TippingPointClassifier as _TippingPointClassifier
    from days_to_threshold_forecaster import DaysToThresholdForecaster as _DaysToThresholdForecaster

    _ML_AVAILABLE = True
except Exception as exc:  # pragma: no cover - depends on deployment layout
    logger.warning("ML models could not be imported — using simple projections. Reason: %s", exc)

try:  # torch is optional (large); install ml/requirements.txt to enable ThresholdNet
    import torch as _torch  # noqa: F401

    TORCH_AVAILABLE = True
except Exception:
    TORCH_AVAILABLE = False

# Feature order used when ThresholdNet was trained (ml/train_threshold_net.py
# FEATURE_COLS). ThresholdNet only runs when every one of these is measured
# for every day of the window; missing values are never filled.
THRESHOLD_NET_FEATURES = [
    "sst_anomaly", "o2_current", "dhw_current", "bleaching_alert_level",
    "co2_regional_ppm", "chlorophyll_anomaly", "nitrate_anomaly", "conflict_index",
]
SCORE_WINDOW = 30

# Threat names used by the regions table/frontend mapped to cost-breakdown profiles.
THREAT_ALIASES = {
    "thermal": "Coral Bleaching",
    "hypoxia": "Hypoxia",
    "acidification": "Acidification",
}


class DemoModelRegistry:
    def __init__(self) -> None:
        self.loaded = False
        self._classifier = None
        self._forecaster = None
        self._threshold_net = None
        self._threshold_net_meta: dict = {}   # mean, std, feature_cols from checkpoint

    def load(self) -> None:
        # ── ThresholdNet (BiLSTM + Attention) — only when torch and weights exist ──
        if TORCH_AVAILABLE and THRESHOLD_NET_PATH.exists():
            try:
                import torch
                from threshold_net import ThresholdNet

                ckpt = torch.load(THRESHOLD_NET_PATH, map_location="cpu", weights_only=False)
                args = ckpt.get("args", {})
                net = ThresholdNet(
                    hidden_size=args.get("hidden", 256),
                    num_lstm_layers=args.get("lstm_layers", 2),
                    num_heads=args.get("heads", 4),
                    mlp_hidden=args.get("hidden", 256),
                    dropout=0.0,
                )
                net.load_state_dict(ckpt["model_state"])
                net.eval()
                self._threshold_net = net
                self._threshold_net_meta = {
                    "mean": ckpt.get("mean", []),
                    "std": ckpt.get("std", []),
                    "feature_cols": ckpt.get("feature_cols") or THRESHOLD_NET_FEATURES,
                    "val_mae": ckpt.get("val_mae"),
                }
                logger.info("ThresholdNet loaded (val_mae=%s)", self._threshold_net_meta.get("val_mae"))
            except Exception as exc:
                logger.warning("ThresholdNet load failed: %s", exc)
                self._threshold_net = None
        elif not TORCH_AVAILABLE:
            logger.info("torch not installed — /score uses the scientific heuristic")

        # ── Numpy models (classifier + forecaster) ─────────────────────────
        if _ML_AVAILABLE:
            try:
                self._classifier = _TippingPointClassifier()
                if CLASSIFIER_PATH.exists():
                    self._classifier.load(CLASSIFIER_PATH)
                    logger.info("TippingPointClassifier loaded from %s", CLASSIFIER_PATH)
                else:
                    self._classifier._prime_defaults()
                    logger.info("TippingPointClassifier using heuristic defaults")
                self._forecaster = _DaysToThresholdForecaster()
            except Exception as exc:
                logger.warning("Failed to instantiate ML models: %s", exc)
                self._classifier = None
                self._forecaster = None
        self.loaded = True

    @property
    def threshold_net_available(self) -> bool:
        return self._threshold_net is not None

    # ------------------------------------------------------------------
    # region_trajectory
    # ------------------------------------------------------------------

    REGION_COORDS = {
        "great_barrier_reef": (-18.2, 147.7),
        "gulf_of_mexico": (25.3, -90.4),
        "california_current": (34.0, -120.0),
        "coral_triangle": (-2.4, 122.2),
        "bengal_bay": (14.5, 88.3),
        "mekong_delta": (10.0, 105.8),
        "arabian_sea": (15.5, 65.2),
        "baltic_sea": (58.6, 19.3),
    }

    def region_trajectory(self, db: Session, region_id: str) -> dict:
        region_row = db.execute(
            text(
                """
                SELECT id, current_score, days_to_threshold, primary_driver
                FROM regions
                WHERE id = :region_id
                """
            ),
            {"region_id": region_id},
        ).fetchone()
        if region_row is None:
            raise LookupError(region_id)

        region_map = region_row._mapping
        if region_map["current_score"] is None:
            # No measured data yet: no projection.
            return {
                "region_id": region_id,
                "days_to_threshold": None,
                "crossing_date": None,
                "confidence_interval_low": None,
                "confidence_interval_high": None,
                "primary_driver": region_map["primary_driver"],
                "trajectory": [],
            }

        if self._forecaster is not None:
            try:
                import pandas as pd

                # Newest 180 days, oldest-first for the forecaster.
                rows = db.execute(
                    text(
                        """
                        SELECT date, threshold_proximity_score
                        FROM region_features
                        WHERE region_id = :region_id AND threshold_proximity_score IS NOT NULL
                        ORDER BY date DESC
                        LIMIT 180
                        """
                    ),
                    {"region_id": region_id},
                ).fetchall()
                rows = list(reversed(rows))
                if len(rows) >= 14:
                    history_df = pd.DataFrame(
                        [{"date": str(r[0]), "threshold_proximity_score": float(r[1])} for r in rows]
                    )
                    result = self._forecaster.predict(history_df)
                    points = result.get("trajectory_data", [])
                    trajectory: List[Dict] = []
                    for point in points[::30][:12]:  # monthly samples, one year ahead
                        score = float(point["predicted_score"])
                        trajectory.append({
                            "date": point["date"],
                            "predicted_score": score,
                            "confidence_low": round(max(0.0, score - 0.5), 2),
                            "confidence_high": round(min(10.0, score + 0.5), 2),
                        })
                    return {
                        "region_id": region_id,
                        "days_to_threshold": int(result["days_to_threshold"]),
                        "crossing_date": result["crossing_date"],
                        "confidence_interval_low": int(result["confidence_interval_low"]),
                        "confidence_interval_high": int(result["confidence_interval_high"]),
                        "primary_driver": region_map["primary_driver"],
                        "trajectory": trajectory,
                    }
            except Exception as exc:
                logger.warning("DaysToThresholdForecaster failed: %s", exc)

        return self._simple_trajectory(region_id, region_map)

    def _simple_trajectory(self, region_id: str, mapping) -> dict:
        today = date.today()
        base_score = float(mapping["current_score"])
        days_to_threshold = int(mapping["days_to_threshold"] or _days_from_score(base_score))
        trajectory = []
        for step in range(0, 12):
            projected_date = today + timedelta(days=step * 30)
            projected_score = min(10.0, base_score + (step * (8.0 - base_score) / max(1, days_to_threshold / 30)))
            trajectory.append({
                "date": projected_date.isoformat(),
                "predicted_score": round(projected_score, 2),
                "confidence_low": round(max(0.0, projected_score - 0.5), 2),
                "confidence_high": round(min(10.0, projected_score + 0.5), 2),
            })
        return {
            "region_id": region_id,
            "days_to_threshold": days_to_threshold,
            "crossing_date": (today + timedelta(days=days_to_threshold)).isoformat(),
            "confidence_interval_low": max(1, days_to_threshold - 21),
            "confidence_interval_high": days_to_threshold + 34,
            "primary_driver": mapping["primary_driver"],
            "trajectory": trajectory,
        }

    # ------------------------------------------------------------------
    # counterfactual_estimate
    # ------------------------------------------------------------------

    # Prevention/recovery breakdown ratios per threat type
    _BREAKDOWN = {
        "Coral Bleaching":  {"monitoring": 0.22, "thermal_intervention": 0.38, "reef_restoration": 0.40,
                             "fishery_loss": 0.30, "tourism_loss": 0.45, "infra_loss": 0.15, "ag_loss": 0.10},
        "Reef Collapse":    {"monitoring": 0.18, "marine_protected_areas": 0.42, "reef_restoration": 0.40,
                             "fishery_loss": 0.40, "food_security_loss": 0.35, "infra_loss": 0.15, "tourism_loss": 0.10},
        "Hypoxia":          {"monitoring": 0.15, "nutrient_reduction": 0.55, "oxygen_mitigation": 0.30,
                             "fishery_loss": 0.45, "tourism_loss": 0.20, "infra_loss": 0.10, "ag_loss": 0.25},
        "Heatwave":         {"monitoring": 0.20, "fishery_management": 0.50, "habitat_restoration": 0.30,
                             "fishery_loss": 0.50, "tourism_loss": 0.25, "infra_loss": 0.15, "ag_loss": 0.10},
        "Storm Surge":      {"monitoring": 0.25, "coastal_barriers": 0.45, "mangrove_restoration": 0.30,
                             "infra_loss": 0.45, "displacement_cost": 0.30, "ag_loss": 0.15, "fishery_loss": 0.10},
        "Salinity":         {"monitoring": 0.20, "water_management": 0.50, "crop_adaptation": 0.30,
                             "ag_loss": 0.50, "fishery_loss": 0.25, "infra_loss": 0.15, "displacement_cost": 0.10},
        "Dead Zone":        {"monitoring": 0.18, "oxygen_intervention": 0.47, "fishery_management": 0.35,
                             "fishery_loss": 0.55, "food_security_loss": 0.25, "infra_loss": 0.10, "tourism_loss": 0.10},
        "Acidification":    {"monitoring": 0.20, "alkalinity_management": 0.35, "habitat_restoration": 0.45,
                             "fishery_loss": 0.45, "shellfish_loss": 0.30, "tourism_loss": 0.15, "infra_loss": 0.10},
        "Eutrophication":   {"monitoring": 0.20, "nutrient_reduction": 0.50, "wetland_restoration": 0.30,
                             "fishery_loss": 0.35, "tourism_loss": 0.35, "infra_loss": 0.20, "ag_loss": 0.10},
    }

    def counterfactual_estimate(self, db: Session, region_id: str) -> dict:
        """Prevention vs recovery cost, only when a sourced case cost exists.

        Costs come from counterfactual_cases rows that carry prevention and
        recovery figures (with a source_url). Without one, the estimate is
        reported as unavailable instead of being invented.
        """
        region_row = db.execute(
            text("SELECT name, current_score, primary_threat FROM regions WHERE id = :region_id"),
            {"region_id": region_id},
        ).fetchone()
        if region_row is None:
            raise LookupError(region_id)
        mapping = region_row._mapping
        region_name = mapping["name"]
        primary_threat = mapping["primary_threat"]

        case = db.execute(
            text("""
                SELECT prevention_cost, recovery_cost, year_crossed, event_name, source_url
                FROM counterfactual_cases
                WHERE region_id = :region_id AND prevention_cost IS NOT NULL AND recovery_cost IS NOT NULL
                ORDER BY year_crossed DESC
                LIMIT 1
            """),
            {"region_id": region_id},
        ).fetchone()
        if case is None:
            return {
                "region_id": region_id,
                "region_name": region_name,
                "available": False,
                "note": "No sourced prevention/recovery cost figures for this region yet.",
            }

        latest = case._mapping
        prevention_cost = round(float(latest["prevention_cost"]), 2)
        recovery_cost = round(float(latest["recovery_cost"]), 2)
        profile = THREAT_ALIASES.get(str(primary_threat).lower(), primary_threat)
        bd = self._BREAKDOWN.get(profile, self._BREAKDOWN["Hypoxia"])
        prev_keys = [k for k in bd if "loss" not in k and "displacement" not in k]
        rec_keys = [k for k in bd if "loss" in k or "displacement" in k]
        return {
            "region_id": region_id,
            "region_name": region_name,
            "available": True,
            "note": (
                f"Costs from {latest['event_name']} ({latest['year_crossed']}); the breakdown splits them "
                f"with THRESHOLD's {profile} profile (model shares, not reported line items)."
            ),
            "prevention_cost_usd": prevention_cost,
            "recovery_cost_usd": recovery_cost,
            "cost_multiplier": round(recovery_cost / max(prevention_cost, 1), 2),
            "optimal_intervention_type": f"{primary_threat} resilience package",
            "prevention_breakdown": {k: round(prevention_cost * bd[k], 2) for k in prev_keys},
            "recovery_breakdown": {k: round(recovery_cost * bd[k], 2) for k in rec_keys},
            "source_url": latest["source_url"],
        }

    # ------------------------------------------------------------------
    # score_region
    # ------------------------------------------------------------------

    def _threshold_net_score(self, window: List[Dict[str, float]], region_id: str) -> float:
        import numpy as np
        import torch
        from threshold_net import REGION_TO_IDX

        meta = self._threshold_net_meta
        cols = meta.get("feature_cols") or THRESHOLD_NET_FEATURES
        mean = np.array(meta.get("mean") or [0.0] * len(cols), dtype=np.float32)
        std = np.array(meta.get("std") or [1.0] * len(cols), dtype=np.float32)
        std = np.where(std == 0, 1.0, std)
        arr = np.array([[row[c] for c in cols] for row in window], dtype=np.float32)
        x = torch.from_numpy((arr - mean) / std).unsqueeze(0)  # (1, T, F)
        region_idx = torch.tensor([REGION_TO_IDX.get(region_id, len(REGION_TO_IDX))])
        with torch.no_grad():
            return float(self._threshold_net(x, region_idx).item())

    def threshold_net_ready(self, window: List[Dict[str, Optional[float]]]) -> tuple[bool, str]:
        """ThresholdNet needs every feature on every day of a full window."""
        if self._threshold_net is None:
            reason = "torch not installed" if not TORCH_AVAILABLE else "ThresholdNet checkpoint not loaded"
            return False, f"{reason}; using the scientific heuristic"
        if len(window) < SCORE_WINDOW:
            return False, f"ThresholdNet needs {SCORE_WINDOW} days of features, only {len(window)} stored; using the heuristic"
        cols = self._threshold_net_meta.get("feature_cols") or THRESHOLD_NET_FEATURES
        missing = sorted({c for row in window for c in cols if row.get(c) is None})
        if missing:
            return False, f"ThresholdNet needs every input; missing {', '.join(missing)}; using the heuristic"
        return True, ""

    def score_region(self, db: Session, region_id: str) -> dict:
        """Score a region from its latest feature window.

        method = "threshold_net" when torch + checkpoint are loaded AND every
        input is measured for the whole window; otherwise "heuristic"
        (score_pipeline.score_from_features over the inputs that exist).
        """
        from score_pipeline import (
            COMPONENT_LABELS, REGION_META, _alert_from_score, latest_sparse_values, score_from_features,
        )

        if db.execute(text("SELECT 1 FROM regions WHERE id = :rid"), {"rid": region_id}).fetchone() is None:
            raise LookupError(region_id)
        rows = db.execute(
            text(
                """
                SELECT date, sst_anomaly, o2_current, dhw_current, bleaching_alert_level,
                       co2_regional_ppm, chlorophyll_anomaly, nitrate_anomaly, conflict_index
                FROM region_features
                WHERE region_id = :rid
                ORDER BY date DESC
                LIMIT :window
                """
            ),
            {"rid": region_id, "window": SCORE_WINDOW},
        ).fetchall()

        window: List[Dict[str, Optional[float]]] = []
        for row in reversed(rows):  # oldest first
            m = dict(row._mapping)
            window.append({col: (float(m[col]) if m.get(col) is not None else None) for col in THRESHOLD_NET_FEATURES})
        latest = window[-1] if window else {col: None for col in THRESHOLD_NET_FEATURES}
        as_of = rows[0]._mapping["date"] if rows else None
        threat = REGION_META.get(region_id, {}).get("threat", "hypoxia")
        # Sparse inputs (cruise O2/nitrate, satellite chlorophyll): the newest
        # value within OCEAN_SPARSE_WINDOW_DAYS of the latest row, with its date.
        inputs_as_of: Dict[str, str] = {}
        for col, (value, when) in latest_sparse_values(db, region_id, as_of).items():
            if latest.get(col) is None:
                latest = {**latest, col: value}
            inputs_as_of[col] = when

        method, note, score = "heuristic", None, None
        ready, why = self.threshold_net_ready(window)
        if ready:
            try:
                score = self._threshold_net_score(window, region_id)
                method = "threshold_net"
            except Exception as exc:
                logger.warning("ThresholdNet inference failed, using heuristic: %s", exc)
                note = "ThresholdNet inference failed; using the heuristic"
        else:
            note = why

        result = score_from_features(
            sst_anomaly=latest["sst_anomaly"], o2_current=latest["o2_current"], dhw=latest["dhw_current"],
            alert=latest["bleaching_alert_level"], co2_ppm=latest["co2_regional_ppm"],
            chlor_anomaly=latest["chlorophyll_anomaly"], nitrate_anomaly=latest["nitrate_anomaly"],
            conflict_index=latest["conflict_index"], threat=threat,
        )
        if score is None:
            score = result.score
            if score is None:
                note = "No measured regional inputs stored for this region yet"
        if score is not None:
            score = round(min(10.0, max(0.0, float(score))), 3)

        def fmt(value, pattern, col=None):
            if value is None:
                return "no data"
            text_ = pattern.format(value)
            when = inputs_as_of.get(col) if col else None
            return f"{text_} (as of {when})" if when and when != str(as_of)[:10] else text_

        inputs = {
            "sst_anomaly": "SST anomaly", "o2_current": "dissolved oxygen", "dhw_current": "degree heating weeks",
            "bleaching_alert_level": "bleaching alert area", "co2_regional_ppm": "CO2",
            "chlorophyll_anomaly": "chlorophyll anomaly", "nitrate_anomaly": "nitrate anomaly",
            "conflict_index": "news-tone proxy",
        }
        return {
            "region_id": region_id,
            "threshold_proximity_score": score,
            "method": method,
            "method_note": note,
            "model_available": self._threshold_net is not None,
            "as_of": as_of,
            "window_days": len(window),
            "alert_level": _alert_from_score(score),
            "data_coverage": 1.0 if method == "threshold_net" else result.coverage,
            "missing_inputs": [label for col, label in inputs.items() if latest.get(col) is None],
            "inputs_as_of": inputs_as_of,
            "components": [
                {"key": "thermal", "label": COMPONENT_LABELS["sst"], "value": latest["sst_anomaly"], "detail": fmt(latest["sst_anomaly"], "{:+.2f} °C")},
                {"key": "oxygen", "label": COMPONENT_LABELS["o2"], "value": latest["o2_current"], "detail": fmt(latest["o2_current"], "{:.2f} ml/L", "o2_current")},
                {"key": "heat_stress", "label": COMPONENT_LABELS["dhw"], "value": latest["dhw_current"], "detail": fmt(latest["dhw_current"], "{:.1f} °C-weeks")},
                {"key": "bleaching_alert", "label": COMPONENT_LABELS["alert"], "value": latest["bleaching_alert_level"], "detail": fmt(latest["bleaching_alert_level"], "level {:.0f}")},
                {"key": "acidification", "label": COMPONENT_LABELS["co2"], "value": latest["co2_regional_ppm"], "detail": fmt(latest["co2_regional_ppm"], "{:.1f} ppm")},
                {"key": "productivity", "label": "Chlorophyll anomaly", "value": latest["chlorophyll_anomaly"], "detail": fmt(latest["chlorophyll_anomaly"], "{:+.2f} mg/m³", "chlorophyll_anomaly")},
                {"key": "nutrients", "label": "Nitrate anomaly", "value": latest["nitrate_anomaly"], "detail": fmt(latest["nitrate_anomaly"], "{:+.2f} µmol/L", "nitrate_anomaly")},
                {"key": "pressure", "label": COMPONENT_LABELS["conflict"], "value": latest["conflict_index"], "detail": fmt(latest["conflict_index"], "{:.2f} (proxy)")},
            ],
        }


model_registry = DemoModelRegistry()
