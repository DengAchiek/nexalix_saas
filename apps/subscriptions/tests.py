from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.memberships.models import OrganizationMembership
from apps.organizations.models import Organization
from apps.permissions.services import assign_membership_role, ensure_default_roles

from .models import Subscription, SubscriptionHistory, SubscriptionPlan
from .services import (
    organization_can_add_member,
    organization_has_feature,
    organization_within_storage_limit,
    request_plan_change,
    start_subscription,
)

User = get_user_model()
PASSWORD = "A-strong-Passphrase-42"


class SubscriptionServiceTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(email="owner@example.com", password=PASSWORD)
        self.organization = self.make_organization("First organization", self.owner)
        self.other_organization = self.make_organization("Second organization", self.owner)
        self.trial = SubscriptionPlan.objects.get(slug="free-trial")
        self.starter = SubscriptionPlan.objects.get(slug="starter")
        self.professional = SubscriptionPlan.objects.get(slug="professional")

    @staticmethod
    def make_organization(name, user):
        organization = Organization.objects.create(
            created_by=user,
            name=name,
            organization_type=Organization.Type.SME,
        )
        roles = ensure_default_roles(organization)
        membership = OrganizationMembership.objects.create(organization=organization, user=user)
        assign_membership_role(membership, roles["owner"])
        return organization

    def test_catalog_has_named_plans_without_invented_commercial_terms(self):
        self.assertEqual(
            set(SubscriptionPlan.objects.values_list("name", flat=True)),
            {"Free trial", "Starter", "Professional", "Business", "Enterprise"},
        )
        self.assertIsNone(self.starter.monthly_price)
        self.assertIsNone(self.starter.annual_price)
        self.assertIsNone(self.trial.trial_duration_days)

    def test_paid_selection_is_pending_and_does_not_grant_features(self):
        self.starter.features = ["business.analytics.view"]
        self.starter.save(update_fields=["features", "updated_at"])
        subscription = start_subscription(
            self.organization,
            self.starter,
            Subscription.BillingCycle.MONTHLY,
            actor=self.owner,
        )
        self.assertEqual(subscription.status, Subscription.Status.PENDING)
        self.assertFalse(organization_has_feature(self.organization, "business.analytics.view"))
        event = subscription.history.get()
        self.assertEqual(event.event_type, SubscriptionHistory.EventType.CREATED)
        self.assertEqual(event.new_plan, self.starter)

    def test_trial_requires_configuration_and_expires_for_entitlement_checks(self):
        with self.assertRaisesMessage(ValidationError, "duration has not been configured"):
            start_subscription(
                self.organization,
                self.trial,
                Subscription.BillingCycle.TRIAL,
                actor=self.owner,
            )

        self.trial.trial_duration_days = 14
        self.trial.features = ["business.analytics.view"]
        self.trial.user_limit = 3
        self.trial.storage_limit_mb = 2048
        self.trial.save()
        subscription = start_subscription(
            self.organization,
            self.trial,
            Subscription.BillingCycle.TRIAL,
            actor=self.owner,
        )
        self.assertEqual(subscription.status, Subscription.Status.TRIALING)
        self.assertAlmostEqual(
            (subscription.trial_expires_at - subscription.trial_started_at).total_seconds(),
            timedelta(days=14).total_seconds(),
            delta=2,
        )
        self.assertTrue(organization_has_feature(self.organization, "business.analytics.view"))
        self.assertFalse(organization_has_feature(self.other_organization, "business.analytics.view"))
        self.assertFalse(organization_can_add_member(self.organization, active_member_count=3))
        self.assertTrue(organization_within_storage_limit(self.organization, 2048))
        self.assertFalse(organization_within_storage_limit(self.organization, 2049))
        self.assertFalse(organization_has_feature(
            self.organization,
            "business.analytics.view",
            at=subscription.trial_expires_at + timedelta(seconds=1),
        ))

    def test_plan_change_is_recorded_without_changing_the_active_plan(self):
        subscription = start_subscription(
            self.organization,
            self.starter,
            Subscription.BillingCycle.MONTHLY,
            actor=self.owner,
        )
        subscription.status = Subscription.Status.ACTIVE
        subscription.current_period_ends_at = timezone.now() + timedelta(days=30)
        subscription.save(update_fields=["status", "current_period_ends_at", "updated_at"])

        request_plan_change(
            subscription,
            self.professional,
            Subscription.BillingCycle.ANNUAL,
            actor=self.owner,
        )
        subscription.refresh_from_db()
        self.assertEqual(subscription.plan, self.starter)
        self.assertEqual(subscription.pending_plan, self.professional)
        self.assertEqual(subscription.pending_billing_cycle, Subscription.BillingCycle.ANNUAL)
        event = subscription.history.order_by("-created_at").first()
        self.assertEqual(event.event_type, SubscriptionHistory.EventType.PLAN_CHANGE_REQUESTED)
        self.assertEqual(event.metadata["awaiting_payment_integration"], True)


class SubscriptionViewTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(email="owner@example.com", password=PASSWORD)
        self.organization = Organization.objects.create(
            created_by=self.owner,
            name="First organization",
            organization_type=Organization.Type.SME,
        )
        roles = ensure_default_roles(self.organization)
        membership = OrganizationMembership.objects.create(
            organization=self.organization,
            user=self.owner,
        )
        assign_membership_role(membership, roles["owner"])
        self.starter = SubscriptionPlan.objects.get(slug="starter")
        self.client.force_login(self.owner)
        self.current_url = reverse(
            "subscriptions:current", kwargs={"organization_id": self.organization.pk}
        )

    def test_subscription_page_scopes_by_membership_and_permissions(self):
        response = self.client.get(self.current_url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "No subscription has been assigned")

        stranger = User.objects.create_user(email="stranger@example.com", password=PASSWORD)
        self.client.force_login(stranger)
        stranger_url = reverse(
            "subscriptions:current", kwargs={"organization_id": self.organization.pk}
        )
        self.assertEqual(self.client.get(stranger_url).status_code, 404)

    def test_owner_can_choose_paid_plan_and_view_pending_state(self):
        response = self.client.post(
            reverse("subscriptions:start", kwargs={"organization_id": self.organization.pk}),
            {"plan": str(self.starter.pk), "billing_cycle": Subscription.BillingCycle.MONTHLY},
        )
        self.assertRedirects(response, self.current_url)
        subscription = Subscription.objects.get(organization=self.organization)
        self.assertEqual(subscription.status, Subscription.Status.PENDING)
        self.assertContains(self.client.get(self.current_url), "awaits payment setup")

    def test_viewer_can_view_but_cannot_manage_subscription(self):
        viewer = User.objects.create_user(email="viewer@example.com", password=PASSWORD)
        roles = ensure_default_roles(self.organization)
        membership = OrganizationMembership.objects.create(
            organization=self.organization,
            user=viewer,
        )
        assign_membership_role(membership, roles["viewer"])
        self.client.force_login(viewer)
        self.assertEqual(self.client.get(self.current_url).status_code, 200)
        response = self.client.post(
            reverse("subscriptions:start", kwargs={"organization_id": self.organization.pk}),
            {"plan": str(self.starter.pk), "billing_cycle": Subscription.BillingCycle.MONTHLY},
        )
        self.assertEqual(response.status_code, 403)

    def test_configured_user_limit_rejects_an_invitation_beyond_the_seat_cap(self):
        trial = SubscriptionPlan.objects.get(slug="free-trial")
        trial.trial_duration_days = 14
        trial.user_limit = 1
        trial.save()
        start_subscription(
            self.organization,
            trial,
            Subscription.BillingCycle.TRIAL,
            actor=self.owner,
        )
        response = self.client.post(
            reverse("memberships:invite_member", kwargs={"organization_id": self.organization.pk}),
            {
                "email": "new-member@example.com",
                "role": str(self.organization.roles.get(key="staff").pk),
            },
        )
        self.assertEqual(response.status_code, 400)
        self.assertContains(response, "user limit", status_code=400)
