from django.shortcuts import redirect
from django.urls import reverse


class ForcePasswordChangeMiddleware:
    """Redirect flagged users to password-change until they update password."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.user.is_authenticated:
            profile = getattr(request.user, "userprofile", None)
            if profile and getattr(profile, "force_password_change", False):
                allowed = {
                    reverse("password_change"),
                    reverse("password_change_done"),
                    reverse("logout"),
                }
                current = request.path
                if current not in allowed and not current.startswith("/static/") and not current.startswith("/media/"):
                    return redirect("password_change")
        return self.get_response(request)

