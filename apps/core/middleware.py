from .tenant import get_active_membership, get_active_organization


class ActiveOrganizationMiddleware:
    """Resolve and validate the active organization after authentication."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.active_organization = get_active_organization(request)
        request.active_membership = get_active_membership(request)
        return self.get_response(request)
