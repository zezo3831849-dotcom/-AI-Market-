"""Security middleware: response headers (CSP etc.) and a guard for the admin site."""
import logging

from django.conf import settings
from django.http import HttpResponseForbidden

from .security import is_throttled, record_failed_attempt, clear_attempts, client_ip

security_log = logging.getLogger('security')

CSP = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
    "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://fonts.googleapis.com; "
    "font-src 'self' data: https://cdn.jsdelivr.net https://fonts.gstatic.com; "
    "img-src 'self' data: blob:; "
    "connect-src 'self'; "
    "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
)


class SecurityHeadersMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        response.setdefault('Content-Security-Policy', CSP)
        response.setdefault('Permissions-Policy', 'camera=(self), microphone=(), geolocation=(), payment=()')
        response.setdefault('X-Permitted-Cross-Domain-Policies', 'none')
        # Pages and APIs behind login must not be cached by browsers/proxies (static files keep their own caching)
        path = request.path
        if not path.startswith(settings.STATIC_URL) and 'Cache-Control' not in response:
            response['Cache-Control'] = 'no-store'
        return response


class AdminGuardMiddleware:
    """Locks down the Django admin: only active staff superusers, throttled login attempts, everything logged."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        prefix = '/' + settings.ADMIN_URL
        if request.path.startswith(prefix):
            ip = client_ip(request)
            if request.method == 'POST' and request.path.rstrip('/').endswith('login'):
                uname = request.POST.get('username', '')
                if is_throttled('admin', request, uname):
                    security_log.warning('admin login throttled ip=%s user=%s', ip, uname[:40])
                    return HttpResponseForbidden('Too many attempts. Try again later.')
                response = self.get_response(request)
                if response.status_code == 200:  # login form re-rendered = failed attempt
                    record_failed_attempt('admin', request, uname)
                    security_log.warning('admin login failed ip=%s user=%s', ip, uname[:40])
                else:
                    clear_attempts('admin', request, uname)
                return response
            user = getattr(request, 'user', None)
            if user is not None and user.is_authenticated and not (user.is_active and user.is_superuser):
                security_log.warning('admin access denied user=%s ip=%s path=%s', user.get_username(), ip, request.path[:80])
                return HttpResponseForbidden('Admin area is restricted.')
        return self.get_response(request)
