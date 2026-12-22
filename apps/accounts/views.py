from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth import get_user_model
from django.contrib.auth import views as auth_views
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse_lazy
from django.utils import timezone
from django.utils.encoding import force_str
from django.utils.http import urlsafe_base64_decode
from django.views import View
from django.views.generic import CreateView, FormView, TemplateView, UpdateView

from apps.core.tenant import set_active_organization
from apps.organizations.access import organizations_for, organizations_with_permission_for
from apps.organizations.models import Organization
from apps.permissions.services import user_has_organization_permission
from apps.subscriptions.models import Subscription

from .emails import send_verification_email
from .forms import LoginForm, RegistrationForm, ResendVerificationForm, UserProfileForm
from .models import PersonalWorkspace, UserProfile
from .tokens import email_verification_token

User = get_user_model()


class LoginView(auth_views.LoginView):
    template_name = "accounts/login.html"
    authentication_form = LoginForm
    redirect_authenticated_user = True


class RegisterView(CreateView):
    template_name = "accounts/register.html"
    form_class = RegistrationForm
    success_url = reverse_lazy("accounts:workspace")

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            return redirect(self.success_url)
        return super().dispatch(request, *args, **kwargs)

    def get_initial(self):
        initial = super().get_initial()
        account_type = self.request.GET.get("account_type")
        if account_type in User.AccountType.values:
            initial["account_type"] = account_type
        return initial

    def form_valid(self, form):
        self.object = form.save(commit=False)
        self.object.is_active = True
        self.object.email_verified_at = None
        with transaction.atomic():
            self.object.save()
            if self.object.account_type == User.AccountType.PERSONAL:
                PersonalWorkspace.objects.get_or_create(
                    user=self.object,
                    defaults={"name": f"{self.object.display_name}'s Personal Workspace"},
                )
        login(self.request, self.object, backend="django.contrib.auth.backends.ModelBackend")
        messages.success(self.request, "Your account is ready. Welcome to Nexalix.")
        return redirect(self.success_url)


class VerificationSentView(TemplateView):
    template_name = "accounts/verification_sent.html"


class ResendVerificationView(FormView):
    template_name = "accounts/resend_verification.html"
    form_class = ResendVerificationForm
    success_url = reverse_lazy("accounts:verification_sent")

    def form_valid(self, form):
        email = form.cleaned_data["email"].strip().lower()
        user = User.objects.filter(
            email__iexact=email,
            is_active=False,
            email_verified_at__isnull=True,
        ).first()
        if user:
            send_verification_email(self.request, user)
        # Use the same response whether or not an eligible account exists.
        messages.success(
            self.request,
            "If that address has an unverified Nexalix account, a new verification link has been sent.",
        )
        return super().form_valid(form)


class VerifyEmailView(View):
    template_name = "accounts/verify_email.html"
    invalid_template_name = "accounts/verification_invalid.html"

    @staticmethod
    def get_user(uidb64):
        try:
            user_id = force_str(urlsafe_base64_decode(uidb64))
            return User.objects.get(pk=user_id)
        except (TypeError, ValueError, OverflowError, User.DoesNotExist):
            return None

    def get(self, request, uidb64, token):
        user = self.get_user(uidb64)
        if not user or not email_verification_token.check_token(user, token):
            return render(request, self.invalid_template_name, status=400)
        if user.email_verified_at:
            return render(request, "accounts/email_already_verified.html")
        return render(request, self.template_name, {"uidb64": uidb64, "token": token})

    def post(self, request, uidb64, token):
        user = self.get_user(uidb64)
        if not user or not email_verification_token.check_token(user, token):
            return render(request, self.invalid_template_name, status=400)
        if user.email_verified_at is None:
            user.email_verified_at = timezone.now()
            user.is_active = True
            user.save(update_fields=["email_verified_at", "is_active", "updated_at"])
        messages.success(request, "Your email address is verified. You can now sign in.")
        return redirect("accounts:login")


class PasswordResetView(auth_views.PasswordResetView):
    template_name = "accounts/password_reset_form.html"
    email_template_name = "accounts/email/password_reset_message.txt"
    subject_template_name = "accounts/email/password_reset_subject.txt"
    success_url = reverse_lazy("accounts:password_reset_done")


class PasswordResetDoneView(auth_views.PasswordResetDoneView):
    template_name = "accounts/password_reset_done.html"


class PasswordResetConfirmView(auth_views.PasswordResetConfirmView):
    template_name = "accounts/password_reset_confirm.html"
    success_url = reverse_lazy("accounts:password_reset_complete")


class PasswordResetCompleteView(auth_views.PasswordResetCompleteView):
    template_name = "accounts/password_reset_complete.html"


class PasswordChangeView(auth_views.PasswordChangeView):
    template_name = "accounts/password_change_form.html"
    success_url = reverse_lazy("accounts:password_change_done")


class PasswordChangeDoneView(auth_views.PasswordChangeDoneView):
    template_name = "accounts/password_change_done.html"


class ProfileUpdateView(LoginRequiredMixin, UpdateView):
    template_name = "accounts/profile.html"
    form_class = UserProfileForm
    success_url = reverse_lazy("accounts:profile")

    def get_object(self, queryset=None):
        profile, _ = UserProfile.objects.get_or_create(user=self.request.user)
        return profile

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user
        if self.request.method == "POST" and self.object:
            self._previous_avatar_name = self.object.avatar.name if self.object.avatar else ""
            self._previous_avatar_storage = self.object.avatar.storage
        return kwargs

    def form_valid(self, form):
        response = super().form_valid(form)
        current_avatar_name = self.object.avatar.name if self.object.avatar else ""
        previous_avatar_name = getattr(self, "_previous_avatar_name", "")
        if previous_avatar_name and previous_avatar_name != current_avatar_name:
            self._previous_avatar_storage.delete(previous_avatar_name)
        messages.success(self.request, "Your profile has been updated.")
        return response


class WorkspaceView(LoginRequiredMixin, TemplateView):
    """Let a member choose a tenant and open its matching client dashboard."""

    template_name = "accounts/workspace.html"

    def get(self, request, *args, **kwargs):
        if request.user.account_type == User.AccountType.PERSONAL:
            return redirect("accounts:personal_workspace")
        if request.user.account_type not in Organization.Type.values:
            raise Http404
        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        organizations = organizations_for(self.request.user).filter(
            status=Organization.Status.ACTIVE
        ).select_related("created_by")

        query = self.request.GET.get("q", "").strip()[:100]
        if query:
            organizations = organizations.filter(
                name__icontains=query
            )
        organizations = organizations.order_by("-updated_at", "name")
        matching_organization_count = organizations.count()
        organization_ids = organizations.values_list("pk", flat=True)
        business_dashboard_ids = set(
            organizations_with_permission_for(
                self.request.user, "business.dashboard.view"
            ).filter(pk__in=organization_ids).values_list("pk", flat=True)
        )
        impact_dashboard_ids = set(
            organizations_with_permission_for(
                self.request.user, "impact.dashboard.view"
            ).filter(pk__in=organization_ids).values_list("pk", flat=True)
        )
        organization_rows = list(organizations)
        for organization in organization_rows:
            allowed_ids = (
                business_dashboard_ids
                if organization.organization_type == Organization.Type.SME
                else impact_dashboard_ids
            )
            organization.can_open_dashboard = organization.pk in allowed_ids
            organization.dashboard_label = (
                "Open SME dashboard"
                if organization.organization_type == Organization.Type.SME
                else "Open NGO dashboard"
            )
        context.update({
            "organizations": organization_rows,
            "matching_organization_count": matching_organization_count,
            "query": query,
            "has_search_results": bool(organization_rows) if query else True,
        })
        return context


class PersonalWorkspaceView(LoginRequiredMixin, TemplateView):
    """Open the personal workspace belonging only to the signed-in user."""

    template_name = "accounts/personal_workspace.html"

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return super().dispatch(request, *args, **kwargs)
        if request.user.account_type != User.AccountType.PERSONAL:
            raise Http404
        from apps.subscriptions.services import usable_personal_subscription_for

        if usable_personal_subscription_for(request.user) is None:
            return redirect("subscriptions:personal")
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        workspace, _ = PersonalWorkspace.objects.get_or_create(
            user=self.request.user,
            defaults={
                "name": f"{self.request.user.display_name}'s Personal Workspace"
            },
        )
        context["personal_workspace"] = workspace
        from apps.subscriptions.services import usable_personal_subscription_for

        context["subscription"] = usable_personal_subscription_for(self.request.user)
        return context


class OrganizationDashboardRedirectView(LoginRequiredMixin, View):
    """Resolve a member's tenant type and send them to the matching product dashboard."""

    def get(self, request, organization_id):
        organization = organizations_for(request.user).filter(
            pk=organization_id,
            status=Organization.Status.ACTIVE,
        ).first()
        if organization is None:
            raise Http404

        if organization.organization_type == Organization.Type.SME:
            permission = "business.dashboard.view"
            route_name = "business_dashboard:home"
        else:
            permission = "impact.dashboard.view"
            route_name = "impact_dashboard:home"

        if not user_has_organization_permission(request.user, organization, permission):
            raise PermissionDenied
        set_active_organization(request, organization)
        return redirect(route_name, organization_id=organization.pk)


class PlatformDashboardView(LoginRequiredMixin, UserPassesTestMixin, TemplateView):
    """Global SaaS health overview, available only to platform staff."""

    template_name = "platform/dashboard.html"

    def test_func(self):
        return self.request.user.is_staff

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        organizations = Organization.objects.all()
        current_subscriptions = Subscription.objects.filter(status__in=[
            Subscription.Status.PENDING,
            Subscription.Status.TRIALING,
            Subscription.Status.ACTIVE,
            Subscription.Status.PAST_DUE,
        ])
        context.update({
            "organization_count": organizations.count(),
            "active_organization_count": organizations.filter(
                status=Organization.Status.ACTIVE
            ).count(),
            "active_user_count": User.objects.filter(is_active=True).count(),
            "current_subscription_count": current_subscriptions.count(),
            "trial_count": current_subscriptions.filter(
                status=Subscription.Status.TRIALING
            ).count(),
            "recent_organizations": organizations.select_related("created_by").order_by(
                "-created_at"
            )[:8],
        })
        return context
