"""Atomic stock ledger operations."""
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Case, DecimalField, F, Sum, Value, When
from django.db.models.functions import Coalesce

from apps.audit.services import record_audit_event

from .models import Product, StockMovement


INBOUND_KINDS = (
    StockMovement.Kind.RECEIVED,
    StockMovement.Kind.CUSTOMER_RETURN,
    StockMovement.Kind.MANUAL_IN,
)


def stock_on_hand(product):
    total = product.movements.aggregate(
        total=Sum(Case(
            When(kind__in=INBOUND_KINDS, then=F("quantity")),
            default=-F("quantity"),
            output_field=DecimalField(max_digits=16, decimal_places=3),
        ))
    )["total"]
    return total if total is not None else Decimal("0.000")


def products_with_stock(organization):
    return Product.objects.filter(organization=organization, is_active=True).annotate(
        stock_on_hand=Coalesce(
            Sum(Case(
                When(movements__kind__in=INBOUND_KINDS, then=F("movements__quantity")),
                default=-F("movements__quantity"),
                output_field=DecimalField(max_digits=16, decimal_places=3),
            )),
            Value(Decimal("0.000"), output_field=DecimalField(max_digits=16, decimal_places=3)),
            output_field=DecimalField(max_digits=16, decimal_places=3),
        )
    )


@transaction.atomic
def record_stock_movement(*, organization, product_id, kind, quantity, actor, reference="", notes=""):
    product = Product.objects.select_for_update().filter(
        organization=organization, pk=product_id, is_active=True
    ).first()
    if product is None:
        raise Product.DoesNotExist
    if kind in {StockMovement.Kind.SALE, StockMovement.Kind.MANUAL_OUT}:
        available = stock_on_hand(product)
        if quantity > available:
            raise ValidationError(f"Only {available} {product.unit} are currently in stock.")
    movement = StockMovement.objects.create(
        organization=organization,
        product=product,
        kind=kind,
        quantity=quantity,
        actor=actor,
        reference=reference,
        notes=notes,
    )
    record_audit_event(
        organization=organization, actor=actor, action=f"inventory.stock.{kind}",
        resource_type="inventory.product", resource_id=product.pk,
        summary="Inventory stock movement recorded",
        metadata={"movement_id": movement.pk, "kind": kind, "quantity": quantity},
    )
    return movement
