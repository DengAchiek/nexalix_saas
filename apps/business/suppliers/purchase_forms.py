"""Purchase order header, line item, and receipt forms."""
from decimal import Decimal

from django import forms

from apps.accounts.forms import BootstrapFormMixin
from apps.business.inventory.models import Product

from .models import PurchaseOrder, PurchaseOrderItem, Supplier


class PurchaseOrderForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = PurchaseOrder
        fields = ["supplier", "currency_code", "order_date", "expected_date", "notes"]
        widgets = {
            "order_date": forms.DateInput(attrs={"type": "date"}),
            "expected_date": forms.DateInput(attrs={"type": "date"}),
            "notes": forms.Textarea(attrs={"rows": 4}),
        }

    def __init__(self, *args, organization, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["supplier"].queryset = Supplier.objects.filter(
            organization=organization, status=Supplier.Status.ACTIVE
        ).order_by("name")
        self.fields["currency_code"].help_text = "Use the currency agreed with this supplier, for example USD or KES."
        self._style_fields()

    def clean_currency_code(self):
        return self.cleaned_data["currency_code"].strip().upper()


class PurchaseOrderItemForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = PurchaseOrderItem
        fields = ["product", "description", "quantity", "unit_cost"]
        widgets = {
            "quantity": forms.NumberInput(attrs={"min": "0.001", "step": "0.001"}),
            "unit_cost": forms.NumberInput(attrs={"min": "0", "step": "0.01"}),
        }

    def __init__(self, *args, organization, purchase_order, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["product"].queryset = Product.objects.filter(
            organization=organization, is_active=True
        ).order_by("name")
        self.fields["description"].required = False
        self._style_fields()

    def clean_description(self):
        description = self.cleaned_data["description"].strip()
        if not description and self.cleaned_data.get("product"):
            return self.cleaned_data["product"].name
        return description


class PurchaseReceiptForm(BootstrapFormMixin, forms.Form):
    quantity = forms.DecimalField(
        min_value=Decimal("0.001"), max_digits=12, decimal_places=3,
        widget=forms.NumberInput(attrs={"min": "0.001", "step": "0.001"}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["quantity"].label = "Quantity received now"
        self._style_fields()
