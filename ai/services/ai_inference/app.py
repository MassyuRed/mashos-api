"""Compatibility with the pinned Cloud Run adapter while its schedule exists.

Only the former report-distribution job calls this module. Current Web Push,
FCM and question notifications are handled by the independent worker.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class ReportDistributionPushBatchRequest:
    limit: int
    dry_run: bool


async def run_report_distribution_push_once(*, body):
    """There are no enabled delivery families. No storage or network access."""
    return dict(status="ok", bundles=0, processed=0, sent=0, skipped=0, errors=0)


def _model_to_jsonable(result):
    return dict(result)


def _run_report_distribution_push_cli(args=None):
    return 0
