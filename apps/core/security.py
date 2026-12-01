"""
Lightweight rate-limiting helpers (no external dependencies).

Uses Django's cache framework to throttle repeated failed attempts
per IP + username, for login and chatbot password confirmation.
"""

import logging
from functools import wraps

from django.core.cache import cache
from django.http import JsonResponse

security_log = logging.getLogger('security')

MAX_ATTEMPTS = 5
LOCKOUT_SECONDS = 600  # 10 minutes


def client_ip(request):
    """Client IP. X-Forwarded-For is only trusted for its last hop (added by our own proxy)."""
    xff = request.META.get('HTTP_X_FORWARDED_FOR')
    if xff:
        return xff.split(',')[-1].strip() or request.META.get('REMOTE_ADDR', 'unknown')
    return request.META.get('REMOTE_ADDR', 'unknown')


def _key(prefix, request, username=''):
    ip = client_ip(request)
    return f"throttle:{prefix}:{ip}:{(username or '').strip().lower()}"


def is_throttled(prefix, request, username=''):
    return cache.get(_key(prefix, request, username), 0) >= MAX_ATTEMPTS


def record_failed_attempt(prefix, request, username=''):
    key = _key(prefix, request, username)
    cache.add(key, 0, LOCKOUT_SECONDS)
    try:
        cache.incr(key)
    except ValueError:
        cache.set(key, 1, LOCKOUT_SECONDS)


def clear_attempts(prefix, request, username=''):
    cache.delete(_key(prefix, request, username))


def rate_limit(name, limit, window=60):
    """Decorator: at most `limit` calls per `window` seconds per user (or IP when anonymous).
    Returns HTTP 429 (JSON) and logs the event when exceeded."""
    def deco(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            who = request.user.pk if getattr(request, 'user', None) and request.user.is_authenticated else client_ip(request)
            key = f"rl:{name}:{who}"
            cache.add(key, 0, window)
            try:
                count = cache.incr(key)
            except ValueError:
                cache.set(key, 1, window)
                count = 1
            if count > limit:
                security_log.warning('rate limit hit name=%s who=%s path=%s', name, who, request.path[:80])
                resp = JsonResponse({'success': False, 'message': 'طلبات كتير في وقت قصير، حاول بعد شوية.'}, status=429)
                resp['Retry-After'] = str(window)
                return resp
            return view(request, *args, **kwargs)
        return wrapper
    return deco
