"""The administrator's routes, which report what accounts used on OpenAI."""

# pylint: disable=invalid-name,missing-function-docstring,global-statement

from __future__ import annotations

from dataclasses import asdict
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import AwareDatetime

from dockb.controllers.schemas.admin import UsageAccount, UsageCountsWire, UsageFiltersResponse, UsageReportResponse, UsageRow
from dockb.infrastructure.accounts.model_usage import UsagePurpose, UsageSelection
from dockb.services.after_hours import parse_time_zone
from dockb.services.usage_report import UsageGrouping

router = APIRouter(prefix="/api/admin", tags=["admin"])

_usage_report_service: Any = None


def get_usage_report_service() -> Any:
    return _usage_report_service


def set_usage_report_service(service: Any) -> None:
    global _usage_report_service  # noqa: PLW0603
    _usage_report_service = service


@router.get("/usage/filters")
def usage_filters(svc: Any = Depends(get_usage_report_service)) -> UsageFiltersResponse:
    if svc is None:
        raise HTTPException(status_code=503, detail="usage_report_unavailable")
    return UsageFiltersResponse(
        accounts=[UsageAccount(**asdict(account)) for account in svc.accounts()],
        purposes=[purpose.value for purpose in UsagePurpose],
    )


@router.get("/usage")
def usage_report(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    start: AwareDatetime,
    end: AwareDatetime,
    account_id: Annotated[list[str] | None, Query()] = None,
    purpose: Annotated[list[UsagePurpose] | None, Query()] = None,
    group_by: Annotated[list[UsageGrouping] | None, Query()] = None,
    time_zone: str | None = None,
    svc: Any = Depends(get_usage_report_service),
) -> UsageReportResponse:
    if svc is None:
        raise HTTPException(status_code=503, detail="usage_report_unavailable")
    if end <= start:
        raise HTTPException(status_code=422, detail="end must be after start")
    selection = UsageSelection(start, end, tuple(account_id or ()), tuple(purpose or ()))
    try:
        zone = None if time_zone is None else parse_time_zone(time_zone)
        report = svc.report(selection, group_by or (), zone)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return UsageReportResponse(
        rows=[
            UsageRow(
                time=row.time,
                account_id=row.account_id,
                username=row.username,
                purpose=row.purpose,
                model=row.model,
                service_tier=row.service_tier,
                **asdict(row.counts),
            )
            for row in report.rows
        ],
        total=UsageCountsWire(**asdict(report.total)),
    )
