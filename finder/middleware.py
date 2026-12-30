from urllib.parse import urlparse

from django.http import JsonResponse

APP_HEADER = 'HTTP_X_PLATE_APP'


class AppWriteGuardMiddleware:
    """
    Protects every write (POST to /api/) without cookies: the request must carry the
    X-Plate-App header, which the page's own script adds and another website cannot send
    without a CORS preflight that is never approved, and any Origin must be this host.
    (There is no sign-in, so there is no session for a cookie-based CSRF token to protect.)
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.method not in ('GET', 'HEAD', 'OPTIONS') and request.path.startswith('/api/'):
            origin = request.META.get('HTTP_ORIGIN')
            if request.META.get(APP_HEADER) != '1' or (origin and urlparse(origin).netloc != request.get_host()):
                return JsonResponse({'error': 'Request refused: it did not come from the Plate page.'}, status=403)
        return self.get_response(request)
