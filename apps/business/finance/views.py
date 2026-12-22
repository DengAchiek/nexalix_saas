"""Tenant-scoped finance ledger and expense-category views."""
import csv
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Count, Q, Sum
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.views import View
from django.views.generic import CreateView, DetailView, FormView, ListView

from apps.business.invoicing.models import Payment
from apps.core.tenant import set_active_organization
from apps.organizations.access import organizations_for
from apps.organizations.models import Organization
from apps.permissions.services import user_has_organization_permission

from .forms import ExpenseCategoryForm, TransactionFilterForm, TransactionForm
from .models import Expense, ExpenseCategory, Transaction
from .services import create_expense_category, create_transaction, reverse_transaction


def filtered_transactions(organization, values):
    queryset = Transaction.objects.filter(organization=organization).select_related(
        "branch",
        "created_by",
        "expense_details__category",
        "reversal_of__expense_details__category",
    )
    query = values.get("q")
    if query:
        queryset = queryset.filter(
            Q(description__icontains=query)
            | Q(reference__icontains=query)
            | Q(expense_details__payee_name__icontains=query)
            | Q(expense_details__receipt_reference__icontains=query)
            | Q(expense_details__category__name__icontains=query)
        )
    kind = values.get("kind")
    if kind:
        queryset = queryset.filter(kind=kind)
    category = values.get("expense_category")
    if category:
        queryset = queryset.filter(
            Q(expense_details__category=category)
            | Q(reversal_of__expense_details__category=category)
        )
    branch = values.get("branch")
    if branch:
        queryset = queryset.filter(branch=branch)
    currency_code = values.get("currency_code")
    if currency_code:
        queryset = queryset.filter(currency_code=currency_code)
    date_from = values.get("date_from")
    if date_from:
        queryset = queryset.filter(transaction_date__gte=date_from)
    date_to = values.get("date_to")
    if date_to:
        queryset = queryset.filter(transaction_date__lte=date_to)
    return queryset.distinct()


class FinanceOrganizationMixin(LoginRequiredMixin):
    """Resolve an SME through the signed-in user's membership and permission."""

    permission_required = "business.finance.view"

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        organization = organizations_for(request.user).filter(
            pk=kwargs.get("organization_id"),
            status=Organization.Status.ACTIVE,
            organization_type=Organization.Type.SME,
        ).first()
        if organization is None:
            raise Http404
        if not user_has_organization_permission(
            request.user, organization, self.permission_required
        ):
            raise PermissionDenied
        self.organization = organization
        set_active_organization(request, organization)
        return super().dispatch(request, *args, **kwargs)


class TransactionListView(FinanceOrganizationMixin, ListView):
    template_name = "business/finance/transactions.html"
    context_object_name = "transactions"
    paginate_by = 25
    permission_required = "business.finance.view"

    def get_filter_form(self):
        if not hasattr(self, "filter_form"):
            self.filter_form = TransactionFilterForm(
                data=self.request.GET,
                organization=self.organization,
            )
        return self.filter_form

    def get_queryset(self):
        form = self.get_filter_form()
        if not form.is_valid():
            self.filtered_queryset = Transaction.objects.none()
            return self.filtered_queryset
        self.filtered_queryset = filtered_transactions(self.organization, form.cleaned_data)
        return self.filtered_queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        object_list = getattr(self, "filtered_queryset", Transaction.objects.none())
        totals = {}
        if object_list is not None:
            for row in object_list.values("currency_code", "kind").annotate(total=Sum("amount")):
                currency = totals.setdefault(row["currency_code"], {
                    "code": row["currency_code"],
                    "income": Decimal("0.00"),
                    "expense": Decimal("0.00"),
                })
                currency[row["kind"]] = row["total"] or Decimal("0.00")
        currency_totals = [
            {**values, "net": values["income"] - values["expense"]}
            for _code, values in sorted(totals.items())
        ]
        query_params = self.request.GET.copy()
        query_params.pop("page", None)
        context.update({
            "organization": self.organization,
            "filter_form": self.get_filter_form(),
            "currency_totals": currency_totals,
            "export_querystring": query_params.urlencode(),
            "can_create_transaction": user_has_organization_permission(
                self.request.user, self.organization, "business.finance.create"
            ),
            "can_update_transaction": user_has_organization_permission(
                self.request.user, self.organization, "business.finance.update"
            ),
        })
        return context


class TransactionExportView(FinanceOrganizationMixin, View):
    permission_required = "business.finance.view"

    def get(self, request, *args, **kwargs):
        form = TransactionFilterForm(data=request.GET, organization=self.organization)
        if not form.is_valid():
            return HttpResponse("Invalid finance filters.", status=400, content_type="text/plain")
        response = HttpResponse(content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = (
            f'attachment; filename="finance-{timezone.localdate().isoformat()}.csv"'
        )
        writer = csv.writer(response)
        writer.writerow([
            "Date", "Type", "Amount", "Currency", "Branch", "Category", "Payee",
            "Reference", "Description", "Created by", "Reversal of",
        ])
        for item in filtered_transactions(self.organization, form.cleaned_data).iterator():
            try:
                expense = item.expense_details
            except Expense.DoesNotExist:
                expense = None
            if expense is None and item.reversal_of_id:
                try:
                    expense = item.reversal_of.expense_details
                except Expense.DoesNotExist:
                    expense = None
            category = expense.category.name if expense else ""
            payee = expense.payee_name if expense else ""
            reversal_of = str(item.reversal_of_id or "")
            values = [
                item.transaction_date.isoformat(),
                item.get_kind_display(),
                item.amount,
                item.currency_code,
                item.branch.name if item.branch else "",
                category,
                payee,
                item.reference,
                item.description,
                item.created_by.email if item.created_by else "",
                reversal_of,
            ]
            writer.writerow([self._spreadsheet_safe(value) for value in values])
        return response

    @staticmethod
    def _spreadsheet_safe(value):
        value = str(value or "")
        probe = value.lstrip(" \t\r\n")
        if value.startswith(("\t", "\r", "\n")) or probe.startswith(("=", "+", "-", "@")):
            return "'" + value
        return value


class TransactionCreateView(FinanceOrganizationMixin, FormView):
    template_name = "business/finance/transaction_form.html"
    form_class = TransactionForm
    permission_required = "business.finance.create"

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["organization"] = self.organization
        return kwargs

    def form_valid(self, form):
        try:
            self.object = create_transaction(
                self.organization,
                form.cleaned_data,
                actor=self.request.user,
            )
        except ValidationError as error:
            form.add_error(None, error)
            return self.form_invalid(form)
        messages.success(self.request, "Finance transaction recorded.")
        return redirect(self.get_success_url())

    def form_invalid(self, form):
        if not self.organization.expense_categories.filter(is_active=True).exists():
            messages.info(self.request, "Create an expense category before recording an expense.")
        return super().form_invalid(form)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["organization"] = self.organization
        context["has_expense_categories"] = self.organization.expense_categories.filter(is_active=True).exists()
        return context

    def get_success_url(self):
        return reverse(
            "business_finance:transaction_detail",
            kwargs={"organization_id": self.organization.pk, "transaction_id": self.object.pk},
        )


class TransactionDetailView(FinanceOrganizationMixin, DetailView):
    template_name = "business/finance/transaction_detail.html"
    context_object_name = "transaction"
    permission_required = "business.finance.view"
    pk_url_kwarg = "transaction_id"

    def get_queryset(self):
        return Transaction.objects.filter(organization=self.organization).select_related(
            "branch", "created_by", "reversal_of", "expense_details__category",
            "invoice_payment__invoice", "invoice_payment__reversal_transaction",
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        try:
            expense = self.object.expense_details
        except Expense.DoesNotExist:
            expense = None
        try:
            reversal_entry = self.object.reversal_entry
        except Transaction.DoesNotExist:
            reversal_entry = None
        try:
            invoice_payment = self.object.invoice_payment
        except Payment.DoesNotExist:
            invoice_payment = None
        context.update({
            "organization": self.organization,
            "expense": expense,
            "invoice_payment": invoice_payment,
            "reversal_entry": reversal_entry,
            "can_reverse": (
                not self.object.reversal_of_id
                and reversal_entry is None
                and user_has_organization_permission(
                    self.request.user, self.organization, "business.finance.update"
                )
            ),
        })
        return context


class TransactionReverseView(FinanceOrganizationMixin, View):
    permission_required = "business.finance.update"

    def post(self, request, *args, **kwargs):
        entry = get_object_or_404(
            Transaction.objects.filter(organization=self.organization),
            pk=kwargs["transaction_id"],
        )
        try:
            reversal = reverse_transaction(entry, actor=request.user)
        except ValidationError as error:
            messages.error(request, " ".join(error.messages))
        else:
            messages.success(request, "A reversing ledger entry was recorded.")
            entry = reversal.reversal_of
        return redirect(
            "business_finance:transaction_detail",
            organization_id=self.organization.pk,
            transaction_id=entry.pk,
        )


class ExpenseCategoryListView(FinanceOrganizationMixin, ListView):
    template_name = "business/finance/categories.html"
    context_object_name = "categories"
    permission_required = "business.finance.view"

    def get_queryset(self):
        return ExpenseCategory.objects.filter(organization=self.organization).annotate(
            expense_count=Count("expenses")
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["organization"] = self.organization
        context["can_create_category"] = user_has_organization_permission(
            self.request.user, self.organization, "business.finance.create"
        )
        context["can_update_category"] = user_has_organization_permission(
            self.request.user, self.organization, "business.finance.update"
        )
        return context


class ExpenseCategoryCreateView(FinanceOrganizationMixin, FormView):
    template_name = "business/finance/category_form.html"
    form_class = ExpenseCategoryForm
    permission_required = "business.finance.create"

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["organization"] = self.organization
        return kwargs

    def form_valid(self, form):
        try:
            create_expense_category(
                self.organization,
                form.cleaned_data["name"],
                form.cleaned_data["description"],
                actor=self.request.user,
                is_active=form.cleaned_data["is_active"],
            )
        except ValidationError as error:
            form.add_error(None, error)
            return self.form_invalid(form)
        messages.success(self.request, "Expense category added.")
        return redirect("business_finance:categories", organization_id=self.organization.pk)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["organization"] = self.organization
        return context


class ExpenseCategoryUpdateView(FinanceOrganizationMixin, FormView):
    template_name = "business/finance/category_form.html"
    form_class = ExpenseCategoryForm
    permission_required = "business.finance.update"

    def get_category(self):
        return get_object_or_404(
            ExpenseCategory.objects.filter(organization=self.organization),
            pk=self.kwargs["category_id"],
        )

    def get_initial(self):
        category = self.get_category()
        return {
            "name": category.name,
            "description": category.description,
            "is_active": category.is_active,
        }

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["organization"] = self.organization
        kwargs["category"] = self.get_category()
        return kwargs

    def form_valid(self, form):
        category = self.get_category()
        category.name = form.cleaned_data["name"]
        category.description = form.cleaned_data["description"]
        category.is_active = form.cleaned_data["is_active"]
        try:
            category.save()
        except ValidationError as error:
            form.add_error(None, error)
            return self.form_invalid(form)
        messages.success(self.request, "Expense category updated.")
        return redirect("business_finance:categories", organization_id=self.organization.pk)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["organization"] = self.organization
        context["category"] = self.get_category()
        return context
