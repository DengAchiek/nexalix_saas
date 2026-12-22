from types import SimpleNamespace

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpResponse
from django.test import RequestFactory, TestCase

from apps.core.tenant import (
    ACTIVE_ORGANIZATION_SESSION_KEY,
    organization_permission_required,
    tenant_object_or_404,
    tenant_queryset,
)
from apps.memberships.models import OrganizationMembership
from apps.organizations.models import Organization
from apps.permissions.services import assign_membership_role, ensure_default_roles

User = get_user_model()
PASSWORD = "A-strong-Passphrase-42"


class TenantAccessTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(email="owner@example.com", password=PASSWORD)
        self.member = User.objects.create_user(email="member@example.com", password=PASSWORD)
        self.first = Organization.objects.create(
            created_by=self.owner,
            name="First organization",
            organization_type=Organization.Type.NGO,
        )
        self.second = Organization.objects.create(
            created_by=self.owner,
            name="Second organization",
            organization_type=Organization.Type.SME,
        )
        self.first_roles = ensure_default_roles(self.first)
        self.second_roles = ensure_default_roles(self.second)
        self.first_owner_membership = OrganizationMembership.objects.create(
            organization=self.first,
            user=self.owner,
        )
        self.second_owner_membership = OrganizationMembership.objects.create(
            organization=self.second,
            user=self.owner,
        )
        assign_membership_role(self.first_owner_membership, self.first_roles["owner"])
        assign_membership_role(self.second_owner_membership, self.second_roles["owner"])
        self.first_member = OrganizationMembership.objects.create(
            organization=self.first,
            user=self.member,
        )
        assign_membership_role(self.first_member, self.first_roles["viewer"])
        self.request = SimpleNamespace(
            user=self.member,
            session={ACTIVE_ORGANIZATION_SESSION_KEY: str(self.first.pk)},
        )

    def test_tenant_queryset_only_returns_active_tenant_rows(self):
        rows = tenant_queryset(OrganizationMembership.objects.all(), self.request)

        self.assertEqual(
            set(rows.values_list("organization_id", flat=True)),
            {self.first.pk},
        )
        self.assertNotIn(self.second_owner_membership, rows)

    def test_tenant_object_lookup_cannot_resolve_another_organization_record(self):
        with self.assertRaises(Http404):
            tenant_object_or_404(
                OrganizationMembership.objects.all(),
                self.request,
                self.second_owner_membership.pk,
            )

    def test_missing_or_invalid_active_tenant_fails_closed(self):
        no_tenant_request = SimpleNamespace(user=self.member, session={})
        self.assertFalse(tenant_queryset(OrganizationMembership.objects.all(), no_tenant_request).exists())

        invalid_request = SimpleNamespace(
            user=self.member,
            session={ACTIVE_ORGANIZATION_SESSION_KEY: "not-a-uuid"},
        )
        self.assertFalse(tenant_queryset(OrganizationMembership.objects.all(), invalid_request).exists())
        self.assertNotIn(ACTIVE_ORGANIZATION_SESSION_KEY, invalid_request.session)

    def test_permission_decorator_allows_view_and_denies_update_for_viewer(self):
        @organization_permission_required("business.finance.view")
        def read_view(request):
            return HttpResponse("ok")

        @organization_permission_required("business.finance.update")
        def update_view(request):
            return HttpResponse("updated")

        request = RequestFactory().get("/")
        request.user = self.member
        request.session = {ACTIVE_ORGANIZATION_SESSION_KEY: str(self.first.pk)}
        self.assertEqual(read_view(request).status_code, 200)

        request = RequestFactory().post("/")
        request.user = self.member
        request.session = {ACTIVE_ORGANIZATION_SESSION_KEY: str(self.first.pk)}
        with self.assertRaises(PermissionDenied):
            update_view(request)

