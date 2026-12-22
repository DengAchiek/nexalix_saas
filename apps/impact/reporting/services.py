"""Build privacy-conscious programme report snapshots and exports."""
import csv
from textwrap import wrap

from django.db.models import Count, Q, Sum
from django.http import HttpResponse

from apps.impact.activities.models import Activity
from apps.impact.beneficiaries.models import ProjectEnrollment
from apps.impact.grants.models import ProjectBudget
from apps.impact.monitoring.models import Indicator, IndicatorPeriod, IndicatorResult


def build_project_snapshot(project, period_start, period_end):
    objectives = list(project.objectives.all())
    objective_ids = [item.pk for item in objectives]
    indicators = list(Indicator.objects.filter(
        organization=project.organization,
        objective_id__in=objective_ids,
        is_active=True,
    ).select_related("objective"))

    periods = IndicatorPeriod.objects.filter(
        organization=project.organization,
        indicator__in=indicators,
        period_start__lte=period_end,
        period_end__gte=period_start,
    ).select_related("indicator")
    results = IndicatorResult.objects.filter(
        organization=project.organization,
        period__in=periods,
    ).select_related("period__indicator")
    result_period_ids = set(results.values_list("period_id", flat=True))
    periods_by_indicator = set(periods.values_list("indicator_id", flat=True))

    missing_data = []
    for objective in objectives:
        if not any(indicator.objective_id == objective.pk for indicator in indicators):
            missing_data.append({"area": "Objective", "item": objective.title, "reason": "No active indicator is linked."})
    for indicator in indicators:
        if indicator.pk not in periods_by_indicator:
            missing_data.append({"area": "Indicator", "item": indicator.name, "reason": "No reporting period overlaps this report window."})
    for period in periods:
        if period.pk not in result_period_ids:
            missing_data.append({
                "area": "Indicator period",
                "item": f"{period.indicator.name} · {period.period_start}–{period.period_end}",
                "reason": "No approved result is recorded.",
            })

    activity_rows = Activity.objects.filter(project=project).filter(
        (Q(start_date__isnull=True) | Q(start_date__lte=period_end))
        & (Q(due_date__isnull=True) | Q(due_date__gte=period_start))
    ).values("status").annotate(total=Count("id"))
    activity_counts = {row["status"]: row["total"] for row in activity_rows}
    activities_without_due = Activity.objects.filter(project=project, due_date__isnull=True).count()
    if activities_without_due:
        missing_data.append({
            "area": "Activities", "item": str(activities_without_due),
            "reason": "Activity records have no due date.",
        })

    enrollments = ProjectEnrollment.objects.filter(
        organization=project.organization,
        project=project,
        enrolled_at__gte=period_start,
        enrolled_at__lte=period_end,
    ).values("status").annotate(total=Count("id"))
    enrollment_counts = {row["status"]: row["total"] for row in enrollments}

    budgets = list(ProjectBudget.objects.filter(
        organization=project.organization, project=project
    ).values("grant__currency").annotate(
        allocated=Sum("allocated_amount"), spent=Sum("spent_amount")
    ).order_by("grant__currency"))
    budget_rows = [
        {
            "currency": row["grant__currency"],
            "allocated": str(row["allocated"] or 0),
            "spent": str(row["spent"] or 0),
            "remaining": str((row["allocated"] or 0) - (row["spent"] or 0)),
        }
        for row in budgets
    ]
    return {
        "project": {"name": project.name, "reference": project.code, "status": project.get_status_display()},
        "period": {"start": period_start.isoformat(), "end": period_end.isoformat()},
        "objectives": {"total": len(objectives), "without_indicator": sum(1 for item in missing_data if item["area"] == "Objective")},
        "indicators": {"active": len(indicators), "periods": periods.count(), "approved_results": results.count()},
        "activities": {
            "total": sum(activity_counts.values()),
            "planned": activity_counts.get(Activity.Status.PLANNED, 0),
            "in_progress": activity_counts.get(Activity.Status.IN_PROGRESS, 0),
            "blocked": activity_counts.get(Activity.Status.BLOCKED, 0),
            "completed": activity_counts.get(Activity.Status.COMPLETED, 0),
        },
        "beneficiaries": {"enrolled_in_period": sum(enrollment_counts.values())},
        "budgets": budget_rows,
        "missing_data": missing_data,
    }


def report_csv_response(report):
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="programme-report-{report.pk}.csv"'
    writer = csv.writer(response)
    writer.writerow(["Programme report", _spreadsheet_safe(report.title)])
    writer.writerow(["Project", _spreadsheet_safe(report.snapshot["project"]["name"])])
    writer.writerow(["Reporting window", report.period_start.isoformat(), report.period_end.isoformat()])
    writer.writerow([])
    writer.writerow(["Area", "Metric", "Value"])
    for area, values in report.snapshot.items():
        if isinstance(values, dict) and area not in {"project", "period", "budgets"}:
            for key, value in values.items():
                writer.writerow([
                    _spreadsheet_safe(area.replace("_", " ").title()),
                    _spreadsheet_safe(key.replace("_", " ").title()),
                    _spreadsheet_safe(value),
                ])
    writer.writerow([])
    writer.writerow(["Budget currency", "Allocated", "Spent", "Remaining"])
    for budget in report.snapshot["budgets"]:
        writer.writerow([_spreadsheet_safe(budget[key]) for key in ("currency", "allocated", "spent", "remaining")])
    writer.writerow([])
    writer.writerow(["Missing data area", "Item", "Flag"])
    for item in report.snapshot["missing_data"]:
        writer.writerow([_spreadsheet_safe(item[key]) for key in ("area", "item", "reason")])
    return response


def _spreadsheet_safe(value):
    value = "" if value is None else str(value)
    probe = value.lstrip(" \t\r\n")
    if value.startswith(("\t", "\r", "\n")) or probe.startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def _pdf_text(value):
    value = " ".join(str(value).split()).encode("latin-1", "replace").decode("latin-1")
    return value.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def report_pdf_response(report):
    snapshot = report.snapshot
    lines = [
        "NEXALIX IMPACT  |  PROGRAMME REPORT",
        report.title,
        f"Project: {snapshot['project']['name']} ({snapshot['project']['status']})",
        f"Period: {report.period_start} to {report.period_end}",
        "",
        f"Objectives: {snapshot['objectives']['total']} | Without indicator: {snapshot['objectives']['without_indicator']}",
        f"Active indicators: {snapshot['indicators']['active']} | Periods: {snapshot['indicators']['periods']} | Approved results: {snapshot['indicators']['approved_results']}",
        f"Activities: {snapshot['activities']['total']} | Planned: {snapshot['activities']['planned']} | In progress: {snapshot['activities']['in_progress']}",
        f"Blocked: {snapshot['activities']['blocked']} | Completed: {snapshot['activities']['completed']}",
        f"Beneficiaries enrolled in period: {snapshot['beneficiaries']['enrolled_in_period']}",
        "",
        "PROJECT BUDGETS",
    ]
    lines.extend(
        [f"{item['currency']}: allocated {item['allocated']}, spent {item['spent']}, remaining {item['remaining']}" for item in snapshot["budgets"]]
        or ["No project budget allocations recorded."]
    )
    lines.extend(["", "MISSING DATA FLAGS"])
    lines.extend(
        [f"{item['area']}: {item['item']} — {item['reason']}" for item in snapshot["missing_data"]]
        or ["No missing data flags for this report window."]
    )
    wrapped_lines = []
    for line in lines:
        wrapped_lines.extend(wrap(line, width=82, replace_whitespace=True) or [""])
    page_lines = [wrapped_lines[index:index + 38] for index in range(0, len(wrapped_lines), 38)] or [[]]
    page_object_ids = [4 + 2 * index for index in range(len(page_lines))]
    kids = " ".join(f"{object_id} 0 R" for object_id in page_object_ids)
    objects = [
        (1, b"<< /Type /Catalog /Pages 2 0 R >>"),
        (2, f"<< /Type /Pages /Kids [{kids}] /Count {len(page_lines)} >>".encode("ascii")),
        (3, b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"),
    ]
    for index, current_lines in enumerate(page_lines):
        page_id = page_object_ids[index]
        stream_id = page_id + 1
        commands = ["BT", "/F1 11 Tf", "50 790 Td"]
        for line_index, line in enumerate(current_lines):
            if line_index:
                commands.append("0 -18 Td")
            commands.append(f"({_pdf_text(line)}) Tj")
        commands.append("ET")
        stream = "\n".join(commands).encode("latin-1")
        objects.extend([
            (page_id, f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 3 0 R >> >> /Contents {stream_id} 0 R >>".encode("ascii")),
            (stream_id, b"<< /Length " + str(len(stream)).encode("ascii") + b" >>\nstream\n" + stream + b"\nendstream"),
        ])
    output = bytearray(b"%PDF-1.4\n")
    offsets = [0] * (max(object_id for object_id, _ in objects) + 1)
    for object_id, obj in objects:
        offsets[object_id] = len(output)
        output.extend(f"{object_id} 0 obj\n".encode("ascii"))
        output.extend(obj + b"\nendobj\n")
    xref_offset = len(output)
    output.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode("ascii"))
    for offset in offsets[1:]:
        output.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    output.extend(f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_offset}\n%%EOF".encode("ascii"))
    response = HttpResponse(bytes(output), content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="programme-report-{report.pk}.pdf"'
    return response
