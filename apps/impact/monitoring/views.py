"""Indicator setup and controlled reporting-period review workflow."""
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Count
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views import View
from django.views.generic import CreateView, DetailView, ListView, UpdateView

from apps.audit.services import record_audit_event
from apps.notifications.services import notify_user
from apps.core.tenant import set_active_organization
from apps.organizations.access import organizations_for
from apps.organizations.models import Organization
from apps.permissions.services import user_has_organization_permission

from .forms import DataSubmissionForm, IndicatorForm, IndicatorPeriodForm, ReviewForm
from .models import DataSubmission, Indicator, IndicatorPeriod, IndicatorResult


class MonitoringOrganizationMixin(LoginRequiredMixin):
    permission_required = "impact.monitoring.view"

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        self.organization = organizations_for(request.user).filter(
            pk=kwargs.get("organization_id"),
            status=Organization.Status.ACTIVE,
            organization_type=Organization.Type.NGO,
        ).first()
        if self.organization is None:
            raise Http404
        if not user_has_organization_permission(
            request.user, self.organization, self.permission_required
        ):
            raise PermissionDenied
        set_active_organization(request, self.organization)
        return super().dispatch(request, *args, **kwargs)

    def indicator_queryset(self):
        return Indicator.objects.filter(organization=self.organization)

    def period_queryset(self):
        return IndicatorPeriod.objects.filter(organization=self.organization)

    def indicator_url(self, indicator):
        return reverse(
            "impact_monitoring:indicator_detail",
            kwargs={"organization_id": self.organization.pk, "indicator_id": indicator.pk},
        )


class IndicatorListView(MonitoringOrganizationMixin, ListView):
    template_name = "impact/monitoring/indicator_list.html"
    context_object_name = "indicators"
    paginate_by = 25

    def get_queryset(self):
        queryset = self.indicator_queryset().select_related("objective__project").annotate(
            period_count=Count("periods")
        )
        query = self.request.GET.get("q", "").strip()
        if query:
            queryset = queryset.filter(name__icontains=query)
        active = self.request.GET.get("active", "")
        if active in {"true", "false"}:
            queryset = queryset.filter(is_active=(active == "true"))
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update({
            "organization": self.organization,
            "query": self.request.GET.get("q", "").strip(),
            "active_filter": self.request.GET.get("active", ""),
            "can_create_indicator": user_has_organization_permission(
                self.request.user, self.organization, "impact.monitoring.create"
            ),
        })
        return context


class IndicatorFormMixin(MonitoringOrganizationMixin):
    form_class = IndicatorForm
    template_name = "impact/monitoring/indicator_form.html"

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["organization"] = self.organization
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["organization"] = self.organization
        return context

    def form_valid(self, form):
        self.object = form.save(commit=False)
        creating = self.object._state.adding
        self.object.organization = self.organization
        self.object.save()
        record_audit_event(
            organization=self.organization, actor=self.request.user,
            action="impact.indicator.created" if creating else "impact.indicator.updated",
            resource_type="impact.indicator", resource_id=self.object.pk,
            summary="Monitoring indicator created" if creating else "Monitoring indicator updated",
        )
        messages.success(self.request, "Indicator saved.")
        return redirect(self.indicator_url(self.object))


class IndicatorCreateView(IndicatorFormMixin, CreateView):
    permission_required = "impact.monitoring.create"


class IndicatorUpdateView(IndicatorFormMixin, UpdateView):
    permission_required = "impact.monitoring.update"
    context_object_name = "indicator"
    pk_url_kwarg = "indicator_id"

    def get_queryset(self):
        return self.indicator_queryset()


class IndicatorDetailView(MonitoringOrganizationMixin, DetailView):
    permission_required = "impact.monitoring.view"
    template_name = "impact/monitoring/indicator_detail.html"
    context_object_name = "indicator"
    pk_url_kwarg = "indicator_id"

    def get_queryset(self):
        return self.indicator_queryset().select_related("objective__project")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        periods = list(self.object.periods.select_related("result").prefetch_related("submissions"))
        context.update({
            "organization": self.organization,
            "periods": periods,
            "pending_period_ids": {
                period.pk for period in periods
                if any(item.status == DataSubmission.Status.PENDING for item in period.submissions.all())
            },
            "can_update_indicator": user_has_organization_permission(
                self.request.user, self.organization, "impact.monitoring.update"
            ),
            "can_create_period": user_has_organization_permission(
                self.request.user, self.organization, "impact.monitoring.create"
            ),
        })
        return context


class IndicatorDeleteView(MonitoringOrganizationMixin, View):
    permission_required = "impact.monitoring.delete"

    def get(self, request, *args, **kwargs):
        indicator = self.indicator_queryset().filter(pk=self.kwargs.get("indicator_id")).first()
        if indicator is None:
            raise Http404
        return render(request, "impact/monitoring/indicator_confirm_delete.html", {
            "organization": self.organization, "indicator": indicator,
        })

    def post(self, request, *args, **kwargs):
        indicator = self.indicator_queryset().filter(pk=self.kwargs.get("indicator_id")).first()
        if indicator is None:
            raise Http404
        indicator.delete()
        messages.success(request, "Indicator and its reporting history deleted.")
        return redirect("impact_monitoring:indicator_list", organization_id=self.organization.pk)


class IndicatorPeriodCreateView(MonitoringOrganizationMixin, CreateView):
    permission_required = "impact.monitoring.create"
    form_class = IndicatorPeriodForm
    template_name = "impact/monitoring/period_form.html"

    def get_indicator(self):
        if not hasattr(self, "indicator"):
            self.indicator = self.indicator_queryset().filter(
                pk=self.kwargs.get("indicator_id")
            ).first()
            if self.indicator is None:
                raise Http404
        return self.indicator

    def form_valid(self, form):
        self.object = form.save(commit=False)
        self.object.organization = self.organization
        self.object.indicator = self.get_indicator()
        if self.object.target_value is None:
            self.object.target_value = self.object.indicator.target_value
        self.object.save()
        messages.success(self.request, "Reporting period created.")
        return redirect(
            "impact_monitoring:period_detail",
            organization_id=self.organization.pk,
            period_id=self.object.pk,
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update({"organization": self.organization, "indicator": self.get_indicator()})
        return context


class IndicatorPeriodDetailView(MonitoringOrganizationMixin, DetailView):
    permission_required = "impact.monitoring.view"
    template_name = "impact/monitoring/period_detail.html"
    context_object_name = "period"
    pk_url_kwarg = "period_id"

    def get_queryset(self):
        return self.period_queryset().select_related("indicator__objective__project", "result")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        latest = self.object.submissions.select_related("submitted_by", "reviewed_by").first()
        has_approved_result = IndicatorResult.objects.filter(
            organization=self.organization, period=self.object
        ).exists()
        can_submit = user_has_organization_permission(
            self.request.user, self.organization, "impact.monitoring.create"
        ) and not has_approved_result and (
            latest is None or latest.status == DataSubmission.Status.REJECTED
        )
        context.update({
            "organization": self.organization,
            "latest_submission": latest,
            "submissions": self.object.submissions.select_related("submitted_by", "reviewed_by"),
            "can_submit_result": can_submit,
            "has_approved_result": has_approved_result,
            "can_review_result": user_has_organization_permission(
                self.request.user, self.organization, "impact.monitoring.update"
            ),
            "review_form": ReviewForm(),
        })
        return context


class DataSubmissionCreateView(MonitoringOrganizationMixin, CreateView):
    permission_required = "impact.monitoring.create"
    form_class = DataSubmissionForm
    template_name = "impact/monitoring/submission_form.html"

    def get_period(self):
        if not hasattr(self, "period"):
            self.period = self.period_queryset().filter(pk=self.kwargs.get("period_id")).first()
            if self.period is None:
                raise Http404
        return self.period

    def form_valid(self, form):
        period = self.get_period()
        if hasattr(period, "result"):
            form.add_error(None, "This period already has an approved result.")
            return self.form_invalid(form)
        if period.submissions.filter(status=DataSubmission.Status.PENDING).exists():
            form.add_error(None, "A result for this period is already waiting for review.")
            return self.form_invalid(form)
        self.object = form.save(commit=False)
        self.object.organization = self.organization
        self.object.period = period
        self.object.submitted_by = self.request.user
        self.object.save()
        record_audit_event(
            organization=self.organization, actor=self.request.user,
            action="impact.result.submitted", resource_type="impact.data_submission",
            resource_id=self.object.pk, summary="Indicator result submitted for review",
            metadata={"period_id": period.pk},
        )
        messages.success(self.request, "Result submitted for review.")
        return redirect(
            "impact_monitoring:period_detail",
            organization_id=self.organization.pk,
            period_id=period.pk,
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update({"organization": self.organization, "period": self.get_period()})
        return context


class DataSubmissionReviewView(MonitoringOrganizationMixin, View):
    permission_required = "impact.monitoring.update"

    def post(self, request, *args, **kwargs):
        form = ReviewForm(request.POST)
        if not form.is_valid():
            messages.error(request, "Choose a review decision and check the note.")
            return redirect(
                "impact_monitoring:period_detail",
                organization_id=self.organization.pk,
                period_id=kwargs.get("period_id"),
            )
        with transaction.atomic():
            period = self.period_queryset().select_for_update().filter(
                pk=kwargs.get("period_id")
            ).first()
            if period is None:
                raise Http404
            submission = period.submissions.select_for_update().filter(
                pk=kwargs.get("submission_id"), status=DataSubmission.Status.PENDING
            ).first()
            if submission is None:
                raise Http404
            decision = form.cleaned_data["decision"]
            submission.status = (
                DataSubmission.Status.APPROVED
                if decision == "approve" else DataSubmission.Status.REJECTED
            )
            submission.reviewed_by = request.user
            submission.reviewed_at = timezone.now()
            submission.review_note = form.cleaned_data["review_note"].strip()
            submission.save()
            if decision == "approve":
                IndicatorResult.objects.create(
                    organization=self.organization,
                    period=period,
                    submission=submission,
                    value=submission.reported_value,
                    approved_by=request.user,
                )
            record_audit_event(
                organization=self.organization, actor=request.user,
                action=f"impact.result.{submission.status}", resource_type="impact.data_submission",
                resource_id=submission.pk,
                summary="Indicator result approved" if decision == "approve" else "Indicator result returned for revision",
                metadata={"period_id": period.pk},
            )
            if submission.submitted_by_id and submission.submitted_by_id != request.user.pk:
                notify_user(
                    recipient=submission.submitted_by, organization=self.organization,
                    actor=request.user, kind=f"impact.result.{submission.status}",
                    title="Your indicator result was reviewed",
                    body="The result was approved." if decision == "approve" else "The result needs a revision. Open the reporting period for details.",
                    link=reverse("impact_monitoring:period_detail", kwargs={
                        "organization_id": self.organization.pk, "period_id": period.pk,
                    }),
                )
        messages.success(
            request,
            "Result approved and recorded." if decision == "approve" else "Revision requested.",
        )
        return redirect(
            "impact_monitoring:period_detail",
            organization_id=self.organization.pk,
            period_id=period.pk,
        )
