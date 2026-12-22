"""Validated product and stock ledger forms."""
from decimal import Decimal

from django import forms

from apps.accounts.forms import BootstrapFormMixin
from apps.business.suppliers.models import Supplier

from .models import Product, ProductCategory, StockMovement


class ProductCategoryForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = ProductCategory
        fields = ["name", "description"]

    def __init__(self, *args, organization, **kwargs):
        super().__init__(*args, **kwargs)
        self.organization = organization
        self._style_fields()

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        matches = ProductCategory.objects.filter(organization=self.organization, name__iexact=name)
        if self.instance.pk:
            matches = matches.exclude(pk=self.instance.pk)
        if matches.exists():
            raise forms.ValidationError("A category with this name already exists.")
        return name


class ProductForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Product
        fields = ["sku", "name", "category", "preferred_supplier", "description", "unit", "reorder_level", "is_active"]
        widgets = {"description": forms.Textarea(attrs={"rows": 4})}

    def __init__(self, *args, organization, **kwargs):
        super().__init__(*args, **kwargs)
        self.organization = organization
        self.fields["category"].queryset = ProductCategory.objects.filter(
            organization=organization
        ).order_by("name")
        self.fields["preferred_supplier"].queryset = Supplier.objects.filter(
            organization=organization, status=Supplier.Status.ACTIVE
        ).order_by("name")
        self.fields["category"].required = False
        self.fields["preferred_supplier"].required = False
        self.fields["sku"].required = False
        self.fields["reorder_level"].widget.attrs.update({"min": "0", "step": "0.001"})
        self._style_fields()

    def clean_sku(self):
        sku = self.cleaned_data["sku"].strip().upper()
        matches = Product.objects.filter(organization=self.organization, sku__iexact=sku)
        if sku and self.instance.pk:
            matches = matches.exclude(pk=self.instance.pk)
        if sku and matches.exists():
            raise forms.ValidationError("This SKU is already used in this organization.")
        return sku


class StockMovementForm(BootstrapFormMixin, forms.ModelForm):
    quantity = forms.DecimalField(
        min_value=Decimal("0.001"), max_digits=14, decimal_places=3,
        widget=forms.NumberInput(attrs={"min": "0.001", "step": "0.001"}),
    )

    class Meta:
        model = StockMovement
        fields = ["kind", "quantity", "reference", "notes"]
        widgets = {"notes": forms.Textarea(attrs={"rows": 3, "maxlength": 400})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["reference"].required = False
        self.fields["notes"].required = False
        self._style_fields()
