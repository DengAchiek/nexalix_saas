"""Tenant-scoped invoice, payment and printable document views."""
from decimal import Decimal, ROUND_HALF_UP

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.views import View
from django.views.generic import DetailView, FormView, ListView

from apps.core.tenant import set_active_organization
from apps.organizations.access import organizations_for
from apps.organizations.models import Organization
from apps.permissions.services import user_has_organization_permission

from .forms import InvoiceForm, InvoiceItemFormSet, PaymentForm
from .models import Invoice
from .services import create_invoice, issue_invoice, record_payment, update_invoice_draft


class InvoiceOrganizationMixin(LoginRequiredMixin):
    permission_required = "business.invoicing.view"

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
        if not user_has_organization_permission(request.user, organization, self.permission_required):
            raise PermissionDenied
        self.organization = organization
        set_active_organization(request, organization)
        return super().dispatch(request, *args, **kwargs)


def _invoices_for(organization):
    return Invoice.objects.filter(organization=organization).select_related(
        "customer", "branch", "created_by", "issued_by"
    ).prefetch_related("payments")


class InvoiceListView(InvoiceOrganizationMixin, ListView):
    template_name = "business/invoicing/list.html"
    context_object_name = "invoices"
    paginate_by = 25

    def get_queryset(self):
        queryset = _invoices_for(self.organization)
        self.query = self.request.GET.get("q", "").strip()[:120]
        self.status = self.request.GET.get("status", "").strip()
        if self.query:
            queryset = queryset.filter(
                Q(invoice_number__icontains=self.query)
                | Q(customer_name__icontains=self.query)
                | Q(customer_email__icontains=self.query)
            )
        if self.status in Invoice.Status.values:
            queryset = queryset.filter(status=self.status)
        elif self.status == "overdue":
            queryset = queryset.filter(
                status__in=[Invoice.Status.ISSUED, Invoice.Status.PARTIALLY_PAID],
                due_date__lt=timezone.localdate(),
            )
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update({
            "organization": self.organization,
            "query": getattr(self, "query", ""),
            "selected_status": getattr(self, "status", ""),
            "can_create_invoice": user_has_organization_permission(
                self.request.user, self.organization, "business.invoicing.create"
            ),
        })
        return context


class InvoiceEditorView(InvoiceOrganizationMixin, View):
    permission_required = "business.invoicing.create"
    is_update = False
    template_name = "business/invoicing/form.html"

    def dispatch(self, request, *args, **kwargs):
        if self.is_update:
            self.permission_required = "business.invoicing.update"
        return super().dispatch(request, *args, **kwargs)

    def get_invoice(self):
        if not self.is_update:
            return None
        invoice = get_object_or_404(
            Invoice.objects.filter(organization=self.organization, status=Invoice.Status.DRAFT)
            .prefetch_related("items"),
            pk=self.kwargs["invoice_id"],
        )
        return invoice

    def get_initial_items(self, invoice):
        if invoice:
            return list(invoice.items.values("description", "quantity", "unit_price", "discount_rate", "tax_rate"))
        return []

    def get(self, request, *args, **kwargs):
        invoice = self.get_invoice()
        form = InvoiceForm(organization=self.organization, invoice=invoice)
        formset = InvoiceItemFormSet(prefix="items", initial=self.get_initial_items(invoice))
        return self.render(request, form, formset, invoice)

    def post(self, request, *args, **kwargs):
        invoice = self.get_invoice()
        form = InvoiceForm(request.POST, organization=self.organization, invoice=invoice)
        formset = InvoiceItemFormSet(request.POST, prefix="items")
        if form.is_valid() and formset.is_valid():
            item_values = [
                {key: value for key, value in row.items() if key != "DELETE"}
                for row in formset.cleaned_data
                if row and not row.get("DELETE") and row.get("description")
            ]
            try:
                if self.is_update:
                    invoice = update_invoice_draft(
                        invoice.pk, self.organization, form.cleaned_data, item_values, request.user
                    )
                    messages.success(request, "Draft invoice updated.")
                else:
                    invoice = create_invoice(
                        self.organization, form.cleaned_data, item_values, request.user
                    )
                    messages.success(request, "Draft invoice created.")
                return redirect("business_invoicing:detail", organization_id=self.organization.pk, invoice_id=invoice.pk)
            except ValidationError as error:
                form.add_error(None, error)
        return self.render(request, form, formset, invoice)

    def render(self, request, form, formset, invoice):
        from django.shortcuts import render

        return render(request, self.template_name, {
            "organization": self.organization,
            "form": form,
            "item_formset": formset,
            "invoice": invoice,
        })


class InvoiceEditView(InvoiceEditorView):
    is_update = True


class InvoiceDetailView(InvoiceOrganizationMixin, DetailView):
    template_name = "business/invoicing/detail.html"
    context_object_name = "invoice"
    pk_url_kwarg = "invoice_id"

    def get_queryset(self):
        return _invoices_for(self.organization).prefetch_related(
            "items", "payments__transaction", "payments__reversal_transaction"
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        invoice = self.object
        context.update({
            "organization": self.organization,
            "can_update_invoice": user_has_organization_permission(
                self.request.user, self.organization, "business.invoicing.update"
            ),
            "can_record_payment": user_has_organization_permission(
                self.request.user, self.organization, "business.invoicing.create"
            ),
        })
        return context


class InvoiceIssueView(InvoiceOrganizationMixin, View):
    permission_required = "business.invoicing.update"

    def post(self, request, *args, **kwargs):
        invoice = get_object_or_404(
            Invoice.objects.filter(organization=self.organization), pk=kwargs["invoice_id"]
        )
        try:
            issue_invoice(invoice.pk, self.organization, request.user)
            messages.success(request, f"Invoice {invoice.invoice_number} issued.")
        except ValidationError as error:
            messages.error(request, " ".join(error.messages))
        return redirect("business_invoicing:detail", organization_id=self.organization.pk, invoice_id=invoice.pk)


class PaymentCreateView(InvoiceOrganizationMixin, FormView):
    permission_required = "business.invoicing.create"
    template_name = "business/invoicing/payment_form.html"
    form_class = PaymentForm

    def get_invoice(self):
        return get_object_or_404(
            _invoices_for(self.organization), pk=self.kwargs["invoice_id"]
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update({"organization": self.organization, "invoice": self.get_invoice()})
        return context

    def form_valid(self, form):
        invoice = self.get_invoice()
        try:
            record_payment(invoice.pk, self.organization, form.cleaned_data, self.request.user)
        except ValidationError as error:
            form.add_error(None, error)
            return self.form_invalid(form)
        messages.success(self.request, "Payment recorded and posted to finance.")
        return redirect("business_invoicing:detail", organization_id=self.organization.pk, invoice_id=invoice.pk)


def _pdf_text(value):
    value = str(value or "").encode("latin-1", "replace").decode("latin-1")
    return value.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)").replace("\r", " ").replace("\n", " ")


def _invoice_pdf(invoice):
    """Build a small dependency-free PDF invoice using the standard Helvetica font."""
    lines = [
        invoice.issuer_name or invoice.organization.name,
        invoice.issuer_address,
        invoice.issuer_email,
        invoice.issuer_phone,
        f"Tax identifier: {invoice.issuer_tax_identifier}" if invoice.issuer_tax_identifier else "",
        f"INVOICE {invoice.invoice_number}",
        f"Issue date: {invoice.issue_date or 'Draft'}    Due date: {invoice.due_date}",
        "Bill to: " + invoice.customer_name,
        invoice.customer_email,
        invoice.customer_phone,
        invoice.customer_billing_address,
        " ".join(part for part in [invoice.customer_city, invoice.customer_country] if part),
        "",
        "Description | Qty | Unit price | Discount | Tax | Line total",
    ]
    for item in invoice.items.all():
        subtotal = (item.quantity * item.unit_price).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        discount = (subtotal * item.discount_rate / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        tax = ((subtotal - discount) * item.tax_rate / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) if item.tax_rate is not None else Decimal("0.00")
        total = subtotal - discount + tax
        tax_label = f"{item.tax_rate:.2f}%" if item.tax_rate is not None else "—"
        lines.append(
            f"{item.description[:32]} | {item.quantity} | {item.unit_price:.2f} | {discount:.2f} | {tax_label} | {total:.2f}"
        )
    lines.extend([
        "",
        f"Subtotal: {invoice.currency_code} {invoice.subtotal:.2f}",
        f"Discount: {invoice.currency_code} {invoice.discount_total:.2f}",
        f"Tax: {invoice.currency_code} {invoice.tax_total:.2f}",
        f"Total: {invoice.currency_code} {invoice.total_amount:.2f}",
        f"Paid: {invoice.currency_code} {invoice.total_amount - invoice.balance_due:.2f}",
        f"Balance due: {invoice.currency_code} {invoice.balance_due:.2f}",
    ])
    if invoice.notes:
        lines.extend(["", "Notes: " + invoice.notes])
    page_lines = [lines[index:index + 48] for index in range(0, len(lines), 48)] or [[]]
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b""]
    page_refs = []
    for page_index, page_lines_chunk in enumerate(page_lines):
        page_obj_id = 3 + page_index * 2
        stream_obj_id = page_obj_id + 1
        page_refs.append(f"{page_obj_id} 0 R")
        commands = ["BT", "/F1 10 Tf", "50 790 Td", "14 TL"]
        for line in page_lines_chunk:
            commands.append(f"({_pdf_text(line)}) Tj")
            commands.append("T*")
        commands.append("ET")
        stream = "\n".join(commands).encode("latin-1")
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 842] /Resources << /Font << /F1 {3 + len(page_lines) * 2} 0 R >> >> /Contents {stream_obj_id} 0 R >>".encode("ascii")
        )
        objects.append(b"<< /Length " + str(len(stream)).encode("ascii") + b" >>\nstream\n" + stream + b"\nendstream")
    objects[1] = f"<< /Type /Pages /Kids [{' '.join(page_refs)}] /Count {len(page_refs)} >>".encode("ascii")
    font_obj_id = 3 + len(page_lines) * 2
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    output = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for index, obj in enumerate(objects, start=1):
        offsets.append(len(output))
        output.extend(f"{index} 0 obj\n".encode("ascii"))
        output.extend(obj)
        output.extend(b"\nendobj\n")
    xref_offset = len(output)
    output.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode("ascii"))
    for offset in offsets[1:]:
        output.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    output.extend(f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_offset}\n%%EOF".encode("ascii"))
    return bytes(output)


class InvoicePdfView(InvoiceOrganizationMixin, View):
    permission_required = "business.invoicing.view"

    def get(self, request, *args, **kwargs):
        invoice = get_object_or_404(
            Invoice.objects.filter(organization=self.organization).prefetch_related("items"),
            pk=kwargs["invoice_id"],
        )
        response = HttpResponse(_invoice_pdf(invoice), content_type="application/pdf")
        response["Content-Disposition"] = f'attachment; filename="invoice-{invoice.invoice_number}.pdf"'
        return response
