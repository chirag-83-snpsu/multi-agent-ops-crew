from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db_models import Run, RunStep
from app.orchestrator.state import RunStatus


@dataclass(frozen=True)
class AnomalyReport:
    has_anomaly: bool
    baseline_cost_usd: float
    recent_avg_cost_usd: float
    cost_spike_ratio: float
    baseline_latency_ms: float
    recent_avg_latency_ms: float
    latency_spike_ratio: float
    alerts: list[str]


async def evaluate_cost_and_latency_anomalies(db: AsyncSession) -> AnomalyReport:
    """
    Compare recent completed runs against 7-day baseline (PRD FR-15):
    Triggers an alert when recent average cost or step latency spikes >= 2.0x baseline.
    Requires at least 4 completed runs to establish a meaningful baseline.
    """
    cutoff = datetime.now(timezone.utc) - timedelta(days=7)
    runs = (
        await db.execute(
            select(Run)
            .where(Run.status == RunStatus.COMPLETED.value, Run.created_at >= cutoff)
            .order_by(Run.created_at.desc())
            .limit(100)
        )
    ).scalars().all()

    if len(runs) < 4:
        return AnomalyReport(
            has_anomaly=False,
            baseline_cost_usd=0.0,
            recent_avg_cost_usd=0.0,
            cost_spike_ratio=1.0,
            baseline_latency_ms=0.0,
            recent_avg_latency_ms=0.0,
            latency_spike_ratio=1.0,
            alerts=[],
        )

    recent_runs = runs[:2]
    baseline_runs = runs[2:]

    base_cost = sum(float(r.cost_usd) for r in baseline_runs) / len(baseline_runs)
    rec_cost = sum(float(r.cost_usd) for r in recent_runs) / len(recent_runs)
    cost_ratio = round((rec_cost / base_cost), 2) if base_cost > 0 else 1.0

    # Latency per run computed from run_steps
    async def _avg_run_latency(run_list: list[Run]) -> float:
        ids = [r.id for r in run_list]
        steps = (
            await db.execute(select(RunStep).where(RunStep.run_id.in_(ids)))
        ).scalars().all()
        if not steps:
            return 0.0
        by_run: dict[object, int] = {}
        for s in steps:
            by_run[s.run_id] = by_run.get(s.run_id, 0) + int(s.latency_ms or 0)
        return sum(by_run.values()) / max(1, len(by_run))

    base_lat = await _avg_run_latency(baseline_runs)
    rec_lat = await _avg_run_latency(recent_runs)
    lat_ratio = round((rec_lat / base_lat), 2) if base_lat > 0 else 1.0

    alerts: list[str] = []
    if cost_ratio >= 2.0:
        alerts.append(
            f"Token cost spike {cost_ratio:.2f}x above 7d baseline "
            f"(${rec_cost:.4f} vs ${base_cost:.4f})"
        )
    if lat_ratio >= 2.0:
        alerts.append(
            f"Execution latency spike {lat_ratio:.2f}x above 7d baseline "
            f"({rec_lat:.0f}ms vs {base_lat:.0f}ms)"
        )

    return AnomalyReport(
        has_anomaly=bool(alerts),
        baseline_cost_usd=round(base_cost, 6),
        recent_avg_cost_usd=round(rec_cost, 6),
        cost_spike_ratio=cost_ratio,
        baseline_latency_ms=round(base_lat, 2),
        recent_avg_latency_ms=round(rec_lat, 2),
        latency_spike_ratio=lat_ratio,
        alerts=alerts,
    )
