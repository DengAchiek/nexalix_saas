from django.urls import path

from . import views

app_name = "business_suppliers"

urlpatterns = [
    path("purchase-orders/", views.PurchaseOrderListView.as_view(), name="purchase_orders"),
    path("purchase-orders/new/", views.PurchaseOrderCreateView.as_view(), name="purchase_order_create"),
    path("purchase-orders/<uuid:order_id>/", views.PurchaseOrderDetailView.as_view(), name="purchase_order_detail"),
    path("purchase-orders/<uuid:order_id>/edit/", views.PurchaseOrderUpdateView.as_view(), name="purchase_order_update"),
    path("purchase-orders/<uuid:order_id>/items/new/", views.PurchaseOrderItemCreateView.as_view(), name="purchase_order_item_create"),
    path("purchase-orders/<uuid:order_id>/items/<uuid:item_id>/edit/", views.PurchaseOrderItemUpdateView.as_view(), name="purchase_order_item_update"),
    path("purchase-orders/<uuid:order_id>/issue/", views.PurchaseOrderIssueView.as_view(), name="purchase_order_issue"),
    path("purchase-orders/<uuid:order_id>/cancel/", views.PurchaseOrderCancelView.as_view(), name="purchase_order_cancel"),
    path("purchase-orders/<uuid:order_id>/items/<uuid:item_id>/receive/", views.PurchaseOrderReceiveView.as_view(), name="purchase_order_receive"),
    path("", views.SupplierListView.as_view(), name="list"),
    path("export.csv", views.SupplierExportView.as_view(), name="export"),
    path("new/", views.SupplierCreateView.as_view(), name="create"),
    path("<uuid:supplier_id>/", views.SupplierDetailView.as_view(), name="detail"),
    path("<uuid:supplier_id>/edit/", views.SupplierUpdateView.as_view(), name="update"),
]
