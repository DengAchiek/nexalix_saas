"""Purchase order numbering, issue, cancel, and receipt operations."""
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import F
from django.utils import timezone

from apps.audit.services import record_audit_event
from apps.business.inventory.services import record_stock_movement

from .models import PurchaseOrder, PurchaseOrderItem, PurchaseOrderSequence


@transaction.atomic
def create_purchase_order(organization, values, actor):
    sequence, _ = PurchaseOrderSequence.objects.get_or_create(organization=organization)
    sequence = PurchaseOrderSequence.objects.select_for_update().get(organization=organization)
    number = sequence.next_number
    sequence.next_number = number + 1
    sequence.save(update_fields=["next_number"])
    order = PurchaseOrder.objects.create(
        organization=organization,
        supplier=values["supplier"],
        order_number=f"PO-{timezone.localdate().year}-{number:05d}",
        currency_code=values["currency_code"],
        order_date=values["order_date"],
        expected_date=values.get("expected_date"),
        notes=values.get("notes", ""),
        created_by=actor,
    )
    record_audit_event(
        organization=organization, actor=actor, action="suppliers.purchase_order.created",
        resource_type="suppliers.purchase_order", resource_id=order.pk,
        summary=f"Purchase order {order.order_number} draft created",
        metadata={"currency": order.currency_code},
    )
    return order


@transaction.atomic
def issue_purchase_order(organization, purchase_order_id, actor):
    order = PurchaseOrder.objects.select_for_update().filter(
        organization=organization, pk=purchase_order_id
    ).first()
    if order is None:
        raise PurchaseOrder.DoesNotExist
    if order.status != PurchaseOrder.Status.DRAFT:
        raise ValidationError("Only draft purchase orders can be issued.")
    if not order.items.exists():
        raise ValidationError("Add at least one item before issuing this purchase order.")
    order.status = PurchaseOrder.Status.ORDERED
    order.ordered_at = timezone.now()
    order.save(update_fields=["status", "ordered_at", "updated_at"])
    record_audit_event(
        organization=organization, actor=actor, action="suppliers.purchase_order.issued",
        resource_type="suppliers.purchase_order", resource_id=order.pk,
        summary=f"Purchase order {order.order_number} issued",
    )
    return order


@transaction.atomic
def cancel_purchase_order(organization, purchase_order_id, actor):
    order = PurchaseOrder.objects.select_for_update().filter(
        organization=organization, pk=purchase_order_id
    ).first()
    if order is None:
        raise PurchaseOrder.DoesNotExist
    if order.status not in {PurchaseOrder.Status.DRAFT, PurchaseOrder.Status.ORDERED}:
        raise ValidationError("Only draft or unreceived purchase orders can be cancelled.")
    if order.items.filter(quantity_received__gt=0).exists():
        raise ValidationError("A purchase order with received items cannot be cancelled.")
    order.status = PurchaseOrder.Status.CANCELLED
    order.save(update_fields=["status", "updated_at"])
    record_audit_event(
        organization=organization, actor=actor, action="suppliers.purchase_order.cancelled",
        resource_type="suppliers.purchase_order", resource_id=order.pk,
        summary=f"Purchase order {order.order_number} cancelled",
    )
    return order


@transaction.atomic
def receive_purchase_order_item(*, organization, purchase_order_id, item_id, quantity, actor):
    order = PurchaseOrder.objects.select_for_update().filter(
        organization=organization, pk=purchase_order_id
    ).first()
    if order is None:
        raise PurchaseOrder.DoesNotExist
    if order.status not in {PurchaseOrder.Status.ORDERED, PurchaseOrder.Status.PARTIAL}:
        raise ValidationError("This purchase order is not open for receipt.")
    item = PurchaseOrderItem.objects.select_for_update().filter(
        purchase_order=order, pk=item_id
    ).first()
    if item is None:
        raise PurchaseOrderItem.DoesNotExist
    if quantity <= Decimal("0") or quantity > item.outstanding_quantity:
        raise ValidationError(f"Enter a quantity up to {item.outstanding_quantity} {item.product.unit}.")

    record_stock_movement(
        organization=organization,
        product_id=item.product_id,
        kind="received",
        quantity=quantity,
        actor=actor,
        reference=order.order_number,
        notes=f"Purchase order receipt for {order.order_number}",
    )
    item.quantity_received += quantity
    item.save(update_fields=["quantity_received"])
    if not order.items.filter(quantity_received__lt=F("quantity")).exists():
        order.status = PurchaseOrder.Status.RECEIVED
    else:
        order.status = PurchaseOrder.Status.PARTIAL
    order.save(update_fields=["status", "updated_at"])
    record_audit_event(
        organization=organization, actor=actor, action="suppliers.purchase_order.received",
        resource_type="suppliers.purchase_order", resource_id=order.pk,
        summary=f"Delivery received for purchase order {order.order_number}",
        metadata={"item_id": item.pk, "quantity": quantity},
    )
    return order
