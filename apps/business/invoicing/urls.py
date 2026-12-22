from django.urls import path

from . import views

app_name = "business_invoicing"

urlpatterns = [
    path("", views.InvoiceListView.as_view(), name="list"),
    path("new/", views.InvoiceEditorView.as_view(), name="create"),
    path("<uuid:invoice_id>/", views.InvoiceDetailView.as_view(), name="detail"),
    path("<uuid:invoice_id>/edit/", views.InvoiceEditView.as_view(), name="edit"),
    path("<uuid:invoice_id>/issue/", views.InvoiceIssueView.as_view(), name="issue"),
    path("<uuid:invoice_id>/payments/new/", views.PaymentCreateView.as_view(), name="payment_create"),
    path("<uuid:invoice_id>/pdf/", views.InvoicePdfView.as_view(), name="pdf"),
]
