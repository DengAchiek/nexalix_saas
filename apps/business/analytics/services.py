"""Tenant-scoped summary data for SME operational analytics."""
from collections import defaultdict
from datetime import date
from decimal import Decimal

from django.db.models import Case, Count, DecimalField, F, Sum, When
from django.db.models.functions import TruncMonth

from apps.business.customers.models import Customer
from apps.business.finance.models import Transaction
from apps.business.invoicing.models import Invoice, Payment


ZERO = Decimal("0.00")
MONEY = DecimalField(max_digits=18, decimal_places=2)


def month_starts(start_date, end_date):
    serial = start_date.year * 12 + start_date.month - 1
    last = end_date.year * 12 + end_date.month - 1
    result = []
    while serial <= last:
        year, month = divmod(serial, 12)
        result.append(date(year, month + 1, 1))
        serial += 1
    return result


def build_analytics_summary(
    organization, start_date, end_date, *,
    can_view_invoices, can_view_finance, can_view_customers,
):
    invoices = Invoice.objects.filter(
        organization=organization,
        issue_date__range=(start_date, end_date),
    ).exclude(status__in=[Invoice.Status.DRAFT, Invoice.Status.VOID]) if can_view_invoices else Invoice.objects.none()
    transactions = Transaction.objects.filter(
        organization=organization,
        transaction_date__range=(start_date, end_date),
    ) if can_view_finance else Transaction.objects.none()
    customers = Customer.objects.filter(
        organization=organization,
        created_at__date__range=(start_date, end_date),
    ) if can_view_customers else Customer.objects.none()
    payments = Payment.objects.filter(
        organization=organization,
        payment_date__range=(start_date, end_date),
        reversal_transaction__isnull=True,
    ) if can_view_invoices else Payment.objects.none()

    currencies = defaultdict(lambda: {
        "invoice_total": ZERO,
        "income_total": ZERO,
        "expense_total": ZERO,
        "net_total": ZERO,
        "payment_total": ZERO,
    })
    for row in invoices.values("currency_code").annotate(
        total=Sum("total_amount", output_field=MONEY),
    ):
        currencies[row["currency_code"]]["invoice_total"] = row["total"] or ZERO
    for row in transactions.values("currency_code").annotate(
        income=Sum(Case(When(kind=Transaction.Kind.INCOME, then=F("amount")), default=ZERO, output_field=MONEY)),
        expense=Sum(Case(When(kind=Transaction.Kind.EXPENSE, then=F("amount")), default=ZERO, output_field=MONEY)),
        net=Sum(Case(
            When(kind=Transaction.Kind.INCOME, then=F("amount")),
            default=-F("amount"),
            output_field=MONEY,
        )),
    ):
        entry = currencies[row["currency_code"]]
        entry["income_total"] = row["income"] or ZERO
        entry["expense_total"] = row["expense"] or ZERO
        entry["net_total"] = row["net"] or ZERO
    for row in payments.values("currency_code").annotate(total=Sum("amount", output_field=MONEY)):
        currencies[row["currency_code"]]["payment_total"] = row["total"] or ZERO

    issued_by_month = {}
    monthly_invoice_counts = invoices.annotate(
        month=TruncMonth("issue_date")
    ).values("month").annotate(total=Count("pk"))
    for row in monthly_invoice_counts:
        month = row["month"]
        issued_by_month[month.date() if hasattr(month, "date") else month] = row["total"]
    months = [
        {"month": month, "label": month.strftime("%b %Y"), "count": issued_by_month.get(month, 0)}
        for month in month_starts(start_date, end_date)
    ]
    max_count = max((row["count"] for row in months), default=0)
    for month in months:
        month["height"] = max(6, round(month["count"] * 100 / max_count)) if max_count else 6

    top_customers = []
    if can_view_invoices and can_view_customers:
        top_customers = list(
            invoices.values("customer_id", "customer_name", "currency_code")
            .annotate(invoice_count=Count("pk"), billed_total=Sum("total_amount", output_field=MONEY))
            .order_by("currency_code", "-billed_total", "customer_name")[:10]
        )
    overdue_count = Invoice.objects.filter(
        organization=organization,
        status__in=[Invoice.Status.ISSUED, Invoice.Status.PARTIALLY_PAID],
        due_date__lt=end_date,
    ).count() if can_view_invoices else None

    currency_rows = [
        {"currency_code": currency, **values}
        for currency, values in sorted(currencies.items())
    ]
    return {
        "invoice_count": invoices.count(),
        "new_customer_count": customers.count(),
        "overdue_count": overdue_count,
        "transaction_count": transactions.count(),
        "currency_rows": currency_rows,
        "finance_currency_rows": [
            row for row in currency_rows
            if row["income_total"] or row["expense_total"] or row["net_total"]
        ],
        "invoice_currency_rows": [
            row for row in currency_rows if row["invoice_total"] or row["payment_total"]
        ],
        "monthly_invoices": months,
        "top_customers": top_customers,
    }
