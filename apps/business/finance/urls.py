from django.urls import path

from . import views

app_name = "business_finance"

urlpatterns = [
    path("", views.TransactionListView.as_view(), name="list"),
    path("export.csv", views.TransactionExportView.as_view(), name="export"),
    path("new/", views.TransactionCreateView.as_view(), name="create"),
    path("categories/", views.ExpenseCategoryListView.as_view(), name="categories"),
    path("categories/new/", views.ExpenseCategoryCreateView.as_view(), name="category_create"),
    path(
        "categories/<uuid:category_id>/edit/",
        views.ExpenseCategoryUpdateView.as_view(),
        name="category_update",
    ),
    path("<uuid:transaction_id>/", views.TransactionDetailView.as_view(), name="transaction_detail"),
    path(
        "<uuid:transaction_id>/reverse/",
        views.TransactionReverseView.as_view(),
        name="transaction_reverse",
    ),
]
