from django.urls import path

from . import views

app_name = "business_inventory"

urlpatterns = [
    path("", views.ProductListView.as_view(), name="list"),
    path("new/", views.ProductCreateView.as_view(), name="create"),
    path("categories/new/", views.ProductCategoryCreateView.as_view(), name="category_create"),
    path("<uuid:product_id>/", views.ProductDetailView.as_view(), name="detail"),
    path("<uuid:product_id>/edit/", views.ProductUpdateView.as_view(), name="update"),
    path("<uuid:product_id>/movements/new/", views.StockMovementCreateView.as_view(), name="movement_create"),
]
