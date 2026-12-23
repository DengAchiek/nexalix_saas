"""Market-specific mobile-money collections and USD pricing quotes."""
import base64
import calendar
import json
from datetime import datetime, timedelta, timezone as datetime_timezone
from decimal import Decimal, ROUND_HALF_UP
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.audit.services import record_audit_event
from apps.accounts.models import User

from .models import MobileMoneyPayment, Subscription, SubscriptionHistory, SubscriptionPlan
from .services import CURRENT_STATUSES, _owner_filter, _record_history

MARKETS = {
    "KE": {"name": "Kenya", "currency": "KES", "dial_code": "254", "providers": ("mpesa", "airtel")},
    "UG": {"name": "Uganda", "currency": "UGX", "dial_code": "256", "providers": ("airtel", "mtn")},
    "RW": {"name": "Rwanda", "currency": "RWF", "dial_code": "250", "providers": ("airtel", "mtn")},
    "SS": {"name": "South Sudan", "currency": "SSP", "dial_code": "211", "providers": ("mtn",)},
}
PROVIDER_NAMES = {"mpesa": "M-Pesa", "airtel": "Airtel Money", "mtn": "MTN MoMo"}
ACTIVE_PAYMENT_STATUSES = (
    MobileMoneyPayment.Status.INITIATING,
    MobileMoneyPayment.Status.PENDING,
    MobileMoneyPayment.Status.INITIATION_UNKNOWN,
)


class MobileMoneyConfigurationError(Exception):
    """A market does not have the required exchange or merchant setup."""


class MobileMoneyProviderError(Exception):
    """A provider rejected or could not confirm a collection request."""

    def __init__(self, message, *, ambiguous=False):
        super().__init__(message)
        self.ambiguous = ambiguous


def _request_json(method, url, *, payload=None, headers=None):
    request = Request(
        url,
        data=json.dumps(payload).encode("utf-8") if payload is not None else None,
        headers=headers or {},
        method=method,
    )
    try:
        with urlopen(request, timeout=25) as response:
            raw = response.read()
    except HTTPError as error:
        # An HTTP response means the provider received and rejected the request.
        body = error.read()
        detail = ""
        try:
            value = json.loads(body.decode("utf-8"))
            detail = value.get("message") or value.get("error_description") or ""
        except (UnicodeDecodeError, ValueError, AttributeError):
            pass
        raise MobileMoneyProviderError(detail or "The mobile-money provider rejected the request.") from error
    except (URLError, TimeoutError) as error:
        # The request may have reached the provider even though no response came back.
        raise MobileMoneyProviderError(
            "The provider response timed out. Check the payment status before requesting another prompt.",
            ambiguous=True,
        ) from error
    try:
        return json.loads(raw.decode("utf-8")) if raw else {}
    except (UnicodeDecodeError, ValueError) as error:
        raise MobileMoneyProviderError("The mobile-money provider returned an unreadable response.", ambiguous=True) from error


def get_exchange_rate(currency_code):
    """Return the latest published ExchangeRate-API USD conversion rate and date."""
    if currency_code == "USD":
        return Decimal("1"), timezone.now()
    api_key = settings.EXCHANGE_RATE_API_KEY
    if not api_key:
        raise MobileMoneyConfigurationError("Exchange-rate quoting is not configured for this deployment.")
    cache_key = f"nexalix:fx:usd:{currency_code}"
    cached = cache.get(cache_key)
    if cached:
        return cached
    try:
        result = _request_json(
            "GET",
            f"https://v6.exchangerate-api.com/v6/{api_key}/latest/USD",
            headers={"Accept": "application/json"},
        )
    except MobileMoneyProviderError as error:
        raise MobileMoneyConfigurationError("The exchange-rate service is unavailable. Please try again later.") from error
    rate = (result.get("conversion_rates") or {}).get(currency_code)
    if result.get("result") != "success" or rate is None:
        raise MobileMoneyConfigurationError(f"The exchange-rate service did not provide {currency_code}.")
    try:
        rate = Decimal(str(rate))
        updated_at = datetime.fromtimestamp(
            int(result["time_last_update_unix"]), tz=datetime_timezone.utc
        )
    except (KeyError, TypeError, ValueError, OverflowError) as error:
        raise MobileMoneyConfigurationError("The exchange-rate service returned an invalid quote.") from error
    if rate <= 0 or updated_at < timezone.now() - timedelta(days=3):
        raise MobileMoneyConfigurationError("The latest exchange rate is too old to quote a payment safely.")
    value = (rate, updated_at)
    cache.set(cache_key, value, timeout=3600)
    return value


def make_mobile_money_quote(*, plan, country_code, provider, phone_number, actor, organization=None, user=None):
    MobileMoneyPayment.objects.filter(
        status=MobileMoneyPayment.Status.QUOTED,
        created_at__lt=timezone.now() - timedelta(minutes=15),
    ).update(status=MobileMoneyPayment.Status.EXPIRED, phone_number="", updated_at=timezone.now())
    if not plan.is_active or plan.slug == "free-trial" or not plan.monthly_price:
        raise ValidationError("Choose an active monthly paid plan.")
    market = MARKETS.get(country_code)
    if market is None or provider not in market["providers"]:
        raise ValidationError("That mobile-money provider is not available in the selected country.")
    if user is not None and plan.slug == "enterprise":
        raise ValidationError("Enterprise is available to organization workspaces only.")
    if plan.currency_code != "USD":
        raise ValidationError("Mobile-money conversion is currently quoted from USD plans only.")
    _owner_filter(organization=organization, user=user)
    phone_number = "+" + normalize_phone_number(phone_number, country_code)
    rate, rate_at = get_exchange_rate(market["currency"])
    amount = (Decimal(plan.monthly_price) * rate).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    if amount < 1:
        raise ValidationError("The converted plan price is below the provider's supported charge amount.")
    return MobileMoneyPayment.objects.create(
        organization=organization,
        user=user,
        plan=plan,
        provider=provider,
        country_code=country_code,
        currency_code=market["currency"],
        amount=amount,
        usd_amount=plan.monthly_price,
        exchange_rate=rate,
        exchange_rate_as_of=rate_at,
        phone_number=phone_number,
        phone_last_four=phone_number[-4:],
        created_by=actor,
    )


def normalize_phone_number(phone_number, country_code):
    """Require a full international number and return digits only."""
    digits = "".join(character for character in phone_number if character.isdigit())
    if not phone_number.startswith("+") or not 8 <= len(digits) <= 15:
        raise ValidationError("Enter the wallet number in international format, starting with +.")
    if not digits.startswith(MARKETS[country_code]["dial_code"]):
        raise ValidationError("The wallet phone number country code does not match the selected country.")
    return digits


def _mpesa_base_url():
    if settings.MPESA_ENVIRONMENT == "sandbox":
        return "https://sandbox.safaricom.co.ke"
    if settings.MPESA_ENVIRONMENT == "live":
        return "https://api.safaricom.co.ke"
    raise MobileMoneyConfigurationError("MPESA_ENVIRONMENT must be sandbox or live.")


def _airtel_base_url():
    if settings.AIRTEL_ENVIRONMENT == "sandbox":
        return "https://openapiuat.airtel.africa"
    if settings.AIRTEL_ENVIRONMENT == "live":
        return "https://openapi.airtel.africa"
    raise MobileMoneyConfigurationError("AIRTEL_ENVIRONMENT must be sandbox or live.")


def _airtel_token(country_code):
    credentials = settings.AIRTEL_CREDENTIALS.get(country_code, {})
    if not credentials.get("client_id") or not credentials.get("client_secret"):
        raise MobileMoneyConfigurationError(f"Airtel Money is not configured for {MARKETS[country_code]['name']}.")
    cache_key = f"nexalix:airtel:token:{country_code}:{credentials['client_id'][:40]}"
    token = cache.get(cache_key)
    if token:
        return token
    result = _request_json(
        "POST",
        _airtel_base_url() + "/auth/oauth2/token",
        payload={
            "client_id": credentials["client_id"],
            "client_secret": credentials["client_secret"],
            "grant_type": "client_credentials",
        },
        headers={"Content-Type": "application/json", "Accept": "application/json"},
    )
    token = result.get("access_token")
    if not token:
        raise MobileMoneyProviderError("Airtel Money did not return an access token.")
    cache.set(cache_key, token, timeout=max(60, int(result.get("expires_in", 3600)) - 60))
    return token


def _mtn_token(country_code):
    credentials = settings.MTN_MOMO_CREDENTIALS.get(country_code, {})
    if not all(credentials.get(key) for key in ("subscription_key", "api_user", "api_key")):
        raise MobileMoneyConfigurationError(f"MTN MoMo is not configured for {MARKETS[country_code]['name']}.")
    cache_key = f"nexalix:mtn:token:{country_code}:{credentials['api_user'][:40]}"
    token = cache.get(cache_key)
    if token:
        return token
    basic = base64.b64encode(f"{credentials['api_user']}:{credentials['api_key']}".encode()).decode("ascii")
    result = _request_json(
        "POST",
        settings.MTN_MOMO_BASE_URL + "/collection/token/",
        headers={
            "Authorization": f"Basic {basic}",
            "Ocp-Apim-Subscription-Key": credentials["subscription_key"],
            "Cache-Control": "no-cache",
        },
    )
    token = result.get("access_token")
    if not token:
        raise MobileMoneyProviderError("MTN MoMo did not return an access token.")
    cache.set(cache_key, token, timeout=max(60, int(result.get("expires_in", 300)) - 60))
    return token


def _mpesa_token():
    if not all((settings.MPESA_CONSUMER_KEY, settings.MPESA_CONSUMER_SECRET)):
        raise MobileMoneyConfigurationError("M-Pesa is not configured for this deployment.")
    cache_key = "nexalix:mpesa:token:" + settings.MPESA_CONSUMER_KEY[:40]
    token = cache.get(cache_key)
    if token:
        return token
    basic = base64.b64encode(
        f"{settings.MPESA_CONSUMER_KEY}:{settings.MPESA_CONSUMER_SECRET}".encode()
    ).decode("ascii")
    result = _request_json(
        "GET",
        _mpesa_base_url() + "/oauth/v1/generate?grant_type=client_credentials",
        headers={"Authorization": f"Basic {basic}", "Accept": "application/json"},
    )
    token = result.get("access_token")
    if not token:
        raise MobileMoneyProviderError("M-Pesa did not return an access token.")
    cache.set(cache_key, token, timeout=3300)
    return token


def _callback_url(payment, provider):
    if not settings.MOBILE_MONEY_CALLBACK_BASE_URL:
        return ""
    return (
        f"{settings.MOBILE_MONEY_CALLBACK_BASE_URL}/billing/mobile-money/{provider}/callback/"
        f"?payment={payment.pk}"
    )


def _initiate_mpesa(payment, phone_digits):
    if not settings.MPESA_SHORTCODE or not settings.MPESA_PASSKEY:
        raise MobileMoneyConfigurationError("M-Pesa merchant shortcode and passkey are not configured.")
    callback = _callback_url(payment, "mpesa")
    if not callback.startswith("https://"):
        raise MobileMoneyConfigurationError("Set a public HTTPS MOBILE_MONEY_CALLBACK_BASE_URL for M-Pesa.")
    timestamp = timezone.now().strftime("%Y%m%d%H%M%S")
    password = base64.b64encode(
        f"{settings.MPESA_SHORTCODE}{settings.MPESA_PASSKEY}{timestamp}".encode()
    ).decode("ascii")
    result = _request_json(
        "POST",
        _mpesa_base_url() + "/mpesa/stkpush/v1/processrequest",
        payload={
            "BusinessShortCode": settings.MPESA_SHORTCODE,
            "Password": password,
            "Timestamp": timestamp,
            "TransactionType": settings.MPESA_TRANSACTION_TYPE,
            "Amount": int(payment.amount),
            "PartyA": phone_digits,
            "PartyB": settings.MPESA_SHORTCODE,
            "PhoneNumber": phone_digits,
            "CallBackURL": callback,
            "AccountReference": f"Nexalix-{str(payment.pk)[:12]}",
            "TransactionDesc": f"Nexalix {payment.plan.name} monthly plan",
        },
        headers={
            "Authorization": f"Bearer {_mpesa_token()}",
            "Content-Type": "application/json",
        },
    )
    reference = result.get("CheckoutRequestID")
    if result.get("ResponseCode") != "0" or not reference:
        raise MobileMoneyProviderError(result.get("ResponseDescription") or "M-Pesa did not accept the payment request.")
    return reference


def _initiate_airtel(payment, phone_digits):
    market = MARKETS[payment.country_code]
    result = _request_json(
        "POST",
        _airtel_base_url() + "/merchant/v1/payments/",
        payload={
            "reference": f"Nexalix-{str(payment.pk)[:12]}",
            "subscriber": {
                "country": payment.country_code,
                "currency": payment.currency_code,
                "msisdn": phone_digits[len(market["dial_code"]):],
            },
            "transaction": {
                "amount": str(int(payment.amount)),
                "country": payment.country_code,
                "currency": payment.currency_code,
                "id": str(payment.pk),
            },
        },
        headers={
            "Authorization": f"Bearer {_airtel_token(payment.country_code)}",
            "Content-Type": "application/json",
            "Accept": "*/*",
            "X-Country": payment.country_code,
            "X-Currency": payment.currency_code,
        },
    )
    if not (result.get("status") or {}).get("success"):
        message = (result.get("status") or {}).get("message")
        raise MobileMoneyProviderError(message or "Airtel Money did not accept the payment request.")
    return str(payment.pk)


def _initiate_mtn(payment, phone_digits):
    credentials = settings.MTN_MOMO_CREDENTIALS[payment.country_code]
    callback = _callback_url(payment, "mtn")
    reference = str(payment.pk)
    headers = {
        "Authorization": f"Bearer {_mtn_token(payment.country_code)}",
        "X-Reference-Id": reference,
        "X-Target-Environment": settings.MTN_MOMO_TARGET_ENVIRONMENTS[payment.country_code],
        "Ocp-Apim-Subscription-Key": credentials["subscription_key"],
        "Content-Type": "application/json",
        "X-Language": "en",
    }
    if callback.startswith("https://"):
        headers["X-Callback-Url"] = callback
    _request_json(
        "POST",
        settings.MTN_MOMO_BASE_URL + "/collection/v1_0/requesttopay",
        payload={
            "amount": str(int(payment.amount)),
            "currency": payment.currency_code,
            "externalId": str(payment.pk),
            "payer": {"partyIdType": "MSISDN", "partyId": phone_digits},
            "payerMessage": f"Nexalix {payment.plan.name} monthly plan",
            "payeeNote": "Nexalix monthly subscription",
        },
        headers=headers,
    )
    return reference


def _initiate_provider_payment(payment, phone_digits):
    if payment.provider == MobileMoneyPayment.Provider.MPESA:
        return _initiate_mpesa(payment, phone_digits)
    if payment.provider == MobileMoneyPayment.Provider.AIRTEL:
        return _initiate_airtel(payment, phone_digits)
    if payment.provider == MobileMoneyPayment.Provider.MTN:
        return _initiate_mtn(payment, phone_digits)
    raise MobileMoneyConfigurationError("This mobile-money provider is not supported.")


def _owner_row_for_update(payment):
    if payment.organization_id:
        from apps.organizations.models import Organization
        Organization.objects.select_for_update().get(pk=payment.organization_id)
    else:
        User.objects.select_for_update().get(pk=payment.user_id)


def _attach_pending_subscription(payment, *, organization=None, user=None):
    owner = {"organization": organization} if organization is not None else {"user": user}
    subscription = Subscription.objects.select_for_update().filter(
        **owner, status__in=CURRENT_STATUSES,
    ).first()
    now = timezone.now()
    if subscription is not None:
        previous_status = subscription.status
        subscription.plan = payment.plan
        subscription.status = Subscription.Status.PENDING
        subscription.billing_cycle = Subscription.BillingCycle.MONTHLY
        subscription.payment_provider = payment.provider
        subscription.ended_at = None
        subscription.save(update_fields=[
            "plan", "status", "billing_cycle", "payment_provider", "ended_at", "updated_at",
        ])
        if previous_status != Subscription.Status.PENDING:
            _record_history(
                subscription,
                SubscriptionHistory.EventType.STATUS_CHANGED,
                actor=payment.created_by,
                previous_status=previous_status,
                new_status=Subscription.Status.PENDING,
                new_plan=payment.plan,
                new_billing_cycle=Subscription.BillingCycle.MONTHLY,
                metadata={"payment_provider": payment.provider},
            )
    else:
        subscription = Subscription.objects.create(
            organization=organization,
            user=user,
            plan=payment.plan,
            status=Subscription.Status.PENDING,
            billing_cycle=Subscription.BillingCycle.MONTHLY,
            started_at=now,
            payment_provider=payment.provider,
            created_by=payment.created_by,
        )
        _record_history(
            subscription,
            SubscriptionHistory.EventType.CREATED,
            actor=payment.created_by,
            new_plan=payment.plan,
            new_status=Subscription.Status.PENDING,
            new_billing_cycle=Subscription.BillingCycle.MONTHLY,
            metadata={"payment_provider": payment.provider},
        )
    payment.subscription = subscription
    payment.save(update_fields=["subscription", "updated_at"])
    return subscription


def confirm_mobile_money_payment(payment_id, *, organization=None, user=None):
    MobileMoneyPayment.objects.filter(
        status=MobileMoneyPayment.Status.QUOTED,
        created_at__lt=timezone.now() - timedelta(minutes=15),
    ).update(status=MobileMoneyPayment.Status.EXPIRED, phone_number="", updated_at=timezone.now())
    with transaction.atomic():
        payment = MobileMoneyPayment.objects.select_for_update().filter(pk=payment_id).first()
        if payment is None or payment.organization_id != getattr(organization, "pk", None) or payment.user_id != getattr(user, "pk", None):
            raise ValidationError("This mobile-money payment could not be found.")
        _owner_row_for_update(payment)
        if payment.status != MobileMoneyPayment.Status.QUOTED:
            raise ValidationError("This payment quote has already been used or expired.")
        if payment.created_at < timezone.now() - timedelta(minutes=15):
            raise ValidationError("This exchange-rate quote expired. Create a new payment quote.")
        if MobileMoneyPayment.objects.filter(
            organization_id=payment.organization_id,
            user_id=payment.user_id,
            status__in=ACTIVE_PAYMENT_STATUSES,
        ).exclude(pk=payment.pk).exists():
            raise ValidationError("A mobile-money payment is already awaiting a result for this workspace.")
        current_subscription = Subscription.objects.select_for_update().filter(
            **({"organization": organization} if organization is not None else {"user": user}),
            status__in=CURRENT_STATUSES,
        ).first()
        now = timezone.now()
        if current_subscription and current_subscription.status == Subscription.Status.TRIALING:
            if current_subscription.trial_expires_at is None or current_subscription.trial_expires_at > now:
                raise ValidationError("Your free trial is still active.")
        elif current_subscription and current_subscription.status == Subscription.Status.ACTIVE:
            if current_subscription.current_period_ends_at is None or current_subscription.current_period_ends_at > now:
                raise ValidationError("Your current paid month has not ended yet.")
        elif current_subscription and current_subscription.status == Subscription.Status.PENDING:
            if current_subscription.payment_provider not in ("", "mpesa", "airtel", "mtn"):
                raise ValidationError("Another subscription checkout is already pending.")
        payment.status = MobileMoneyPayment.Status.INITIATING
        payment.save(update_fields=["status", "updated_at"])

    digits = normalize_phone_number(payment.phone_number, payment.country_code)
    try:
        provider_reference = _initiate_provider_payment(payment, digits)
    except (MobileMoneyConfigurationError, MobileMoneyProviderError) as error:
        payment.status = (
            MobileMoneyPayment.Status.INITIATION_UNKNOWN
            if isinstance(error, MobileMoneyProviderError) and error.ambiguous
            else MobileMoneyPayment.Status.FAILED
        )
        payment.failure_reason = str(error)[:255]
        payment.phone_number = ""
        payment.save(update_fields=["status", "failure_reason", "phone_number", "updated_at"])
        if isinstance(error, MobileMoneyConfigurationError):
            raise ValidationError(str(error)) from error
        if error.ambiguous:
            with transaction.atomic():
                payment = MobileMoneyPayment.objects.select_for_update().get(pk=payment.pk)
                _owner_row_for_update(payment)
                _attach_pending_subscription(payment, organization=organization, user=user)
                if payment.provider in (MobileMoneyPayment.Provider.AIRTEL, MobileMoneyPayment.Provider.MTN):
                    payment.provider_reference = str(payment.pk)
                    payment.save(update_fields=["provider_reference", "updated_at"])
            return payment
        raise ValidationError(str(error)) from error

    with transaction.atomic():
        payment = MobileMoneyPayment.objects.select_for_update().get(pk=payment.pk)
        _owner_row_for_update(payment)
        _attach_pending_subscription(payment, organization=organization, user=user)
        payment.provider_reference = provider_reference
        payment.status = MobileMoneyPayment.Status.PENDING
        payment.phone_number = ""
        payment.save(update_fields=["subscription", "provider_reference", "status", "phone_number", "updated_at"])
        if organization is not None:
            record_audit_event(
                organization=organization,
                actor=payment.created_by,
                action="subscription.mobile_money_checkout_started",
                resource_type="mobile_money_payment",
                resource_id=payment.pk,
                summary="Mobile-money payment request started",
                metadata={
                    "provider": payment.provider,
                    "currency": payment.currency_code,
                    "amount": str(payment.amount),
                },
            )
    return payment


def _provider_status(payment):
    reference = payment.provider_reference or str(payment.pk)
    if payment.provider == MobileMoneyPayment.Provider.MPESA:
        timestamp = timezone.now().strftime("%Y%m%d%H%M%S")
        password = base64.b64encode(
            f"{settings.MPESA_SHORTCODE}{settings.MPESA_PASSKEY}{timestamp}".encode()
        ).decode("ascii")
        result = _request_json(
            "POST",
            _mpesa_base_url() + "/mpesa/stkpushquery/v1/query",
            payload={
                "BusinessShortCode": settings.MPESA_SHORTCODE,
                "Password": password,
                "Timestamp": timestamp,
                "CheckoutRequestID": reference,
            },
            headers={"Authorization": f"Bearer {_mpesa_token()}", "Content-Type": "application/json"},
        )
        result_code = result.get("ResultCode")
        if result_code is None:
            return "pending", ""
        if str(result_code) == "0":
            return "paid", ""
        description = result.get("ResultDesc", "")
        if "not yet" in description.lower() or "still being processed" in description.lower():
            return "pending", ""
        return "failed", description[:255]

    if payment.provider == MobileMoneyPayment.Provider.AIRTEL:
        market = MARKETS[payment.country_code]
        result = _request_json(
            "GET",
            _airtel_base_url() + f"/standard/v1/payments/{reference}",
            headers={
                "Authorization": f"Bearer {_airtel_token(payment.country_code)}",
                "Accept": "application/json",
                "X-Country": payment.country_code,
                "X-Currency": market["currency"],
            },
        )
        status = ((result.get("data") or {}).get("transaction") or {}).get("status", "").upper()
        receipt = ((result.get("data") or {}).get("transaction") or {}).get("airtel_money_id", "")
        if status in ("TS", "SUCCESS", "SUCCESSFUL"):
            return "paid", receipt
        if status in ("TF", "FAILED", "FAILURE"):
            return "failed", "Airtel Money reported a failed payment."
        return "pending", ""

    if payment.provider == MobileMoneyPayment.Provider.MTN:
        credentials = settings.MTN_MOMO_CREDENTIALS[payment.country_code]
        result = _request_json(
            "GET",
            settings.MTN_MOMO_BASE_URL + f"/collection/v1_0/requesttopay/{reference}",
            headers={
                "Authorization": f"Bearer {_mtn_token(payment.country_code)}",
                "X-Target-Environment": settings.MTN_MOMO_TARGET_ENVIRONMENTS[payment.country_code],
                "Ocp-Apim-Subscription-Key": credentials["subscription_key"],
            },
        )
        status = result.get("status", "").upper()
        if status == "SUCCESSFUL":
            return "paid", result.get("financialTransactionId", "")
        if status in ("FAILED", "REJECTED"):
            return "failed", result.get("reason", "MTN MoMo reported a failed payment.")
        return "pending", ""
    raise MobileMoneyConfigurationError("This mobile-money provider is not supported.")


def _add_calendar_month(value):
    month = value.month + 1
    year = value.year + (month - 1) // 12
    month = (month - 1) % 12 + 1
    return value.replace(year=year, month=month, day=min(value.day, calendar.monthrange(year, month)[1]))


@transaction.atomic
def check_mobile_money_payment(payment, *, actor=None):
    payment = MobileMoneyPayment.objects.select_for_update().select_related("subscription", "plan").get(pk=payment.pk)
    if payment.status not in (MobileMoneyPayment.Status.PENDING, MobileMoneyPayment.Status.INITIATION_UNKNOWN):
        return payment
    if not payment.provider_reference:
        return payment
    try:
        result, detail = _provider_status(payment)
    except (MobileMoneyConfigurationError, MobileMoneyProviderError):
        # Provider status endpoints can be temporarily unavailable; don't mark a
        # possibly paid wallet request as failed or permit another collection.
        return payment
    if result == "pending":
        return payment
    if result == "failed":
        payment.status = MobileMoneyPayment.Status.FAILED
        payment.failure_reason = detail[:255]
        payment.completed_at = timezone.now()
        payment.save(update_fields=["status", "failure_reason", "completed_at", "updated_at"])
        return payment
    if payment.subscription_id is None:
        return payment

    _owner_row_for_update(payment)
    subscription = Subscription.objects.select_for_update().get(pk=payment.subscription_id)
    previous_status = subscription.status
    now = timezone.now()
    period_start = subscription.current_period_ends_at
    if period_start is None or period_start <= now:
        period_start = now
    period_end = _add_calendar_month(period_start)
    subscription.plan = payment.plan
    subscription.status = Subscription.Status.ACTIVE
    subscription.billing_cycle = Subscription.BillingCycle.MONTHLY
    subscription.payment_provider = payment.provider
    subscription.current_period_starts_at = period_start
    subscription.current_period_ends_at = period_end
    subscription.ended_at = None
    subscription.save(update_fields=[
        "plan", "status", "billing_cycle", "payment_provider",
        "current_period_starts_at", "current_period_ends_at", "ended_at", "updated_at",
    ])
    payment.status = MobileMoneyPayment.Status.PAID
    payment.provider_receipt = str(detail or "")[:255]
    payment.completed_at = now
    payment.save(update_fields=["status", "provider_receipt", "completed_at", "updated_at"])
    _record_history(
        subscription,
        SubscriptionHistory.EventType.STATUS_CHANGED,
        actor=actor,
        previous_status=previous_status,
        new_status=Subscription.Status.ACTIVE,
        new_plan=payment.plan,
        new_billing_cycle=Subscription.BillingCycle.MONTHLY,
        metadata={
            "payment_provider": payment.provider,
            "payment_id": str(payment.pk),
            "amount": str(payment.amount),
            "currency": payment.currency_code,
        },
    )
    if subscription.organization_id:
        record_audit_event(
            organization=subscription.organization,
            actor=actor,
            action="subscription.mobile_money_payment_confirmed",
            resource_type="mobile_money_payment",
            resource_id=payment.pk,
            summary="Mobile-money subscription payment confirmed",
            metadata={
                "provider": payment.provider,
                "currency": payment.currency_code,
                "amount": str(payment.amount),
                "period_end": period_end.isoformat(),
            },
        )
    return payment


def payment_summary(payment):
    return {
        "id": str(payment.pk),
        "status": payment.status,
        "provider": payment.provider,
        "country": payment.country_code,
        "currency": payment.currency_code,
        "amount": str(payment.amount),
        "plan": payment.plan.name,
        "receipt": payment.provider_receipt,
    }
