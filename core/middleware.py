from django.utils import timezone
from .models import AuditLog, ActiveSession
from django.contrib.sessions.models import Session
from django.utils.cache import patch_cache_control

def get_client_ip(request):
    """Get client IP address from request"""
    x_forwarded_for = request.META.get('HTTP_X_FORWARDED_FOR')
    if x_forwarded_for:
        ip = x_forwarded_for.split(',')[0]
    else:
        ip = request.META.get('REMOTE_ADDR')
    return ip

class AuditLoggingMiddleware:
    """Middleware to automatically log user actions"""
    
    def __init__(self, get_response):
        self.get_response = get_response
        # Actions to log
        self.logged_methods = ['POST', 'PUT', 'DELETE', 'PATCH']
        self.excluded_paths = [
            '/admin/jsi18n/',
            '/static/',
            '/media/',
            '/api/metrics/',
        ]
    
    def __call__(self, request):
        # Skip logging for excluded paths
        if any(request.path.startswith(path) for path in self.excluded_paths):
            return self.get_response(request)
        
        # Log POST/PUT/DELETE actions
        if request.method in self.logged_methods and request.user.is_authenticated:
            try:
                action_type = self._determine_action_type(request)
                description = self._generate_description(request)
                
                AuditLog.objects.create(
                    user=request.user,
                    action_type=action_type,
                    description=description,
                    ip_address=get_client_ip(request),
                    user_agent=request.META.get('HTTP_USER_AGENT', '')[:500],
                )
            except Exception as e:
                # Don't break the request if logging fails
                pass
        
        # Update active session
        if request.user.is_authenticated:
            try:
                session_key = request.session.session_key
                if session_key:
                    ActiveSession.objects.update_or_create(
                        user=request.user,
                        session_key=session_key,
                        defaults={
                            'ip_address': get_client_ip(request),
                            'user_agent': request.META.get('HTTP_USER_AGENT', '')[:500],
                            'is_active': True,
                        }
                    )
            except Exception:
                pass
        
        response = self.get_response(request)
        return response
    
    def _determine_action_type(self, request):
        """Determine action type from request"""
        path = request.path.lower()
        
        if 'create' in path or request.method == 'POST':
            return 'create'
        elif 'update' in path or 'edit' in path or request.method == 'PUT' or request.method == 'PATCH':
            return 'update'
        elif 'delete' in path or request.method == 'DELETE':
            return 'delete'
        elif 'backup' in path:
            return 'backup'
        elif 'restore' in path:
            return 'restore'
        else:
            return 'update'  # Default
    
    def _generate_description(self, request):
        """Generate description from request"""
        path = request.path
        method = request.method
        
        # Try to get model name from path
        parts = [p for p in path.split('/') if p]
        if len(parts) >= 2:
            model_name = parts[-2].replace('_', ' ').title()
            action = parts[-1].replace('_', ' ').title()
            return f"{method} {action} on {model_name}"
        
        return f"{method} {path}"


class NoStoreAuthenticatedPagesMiddleware:
    """
    Ensure authenticated HTML pages are always revalidated.
    This keeps browser refresh behavior consistent without logging users out.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)

        content_type = (response.get('Content-Type') or '').lower()
        is_html = 'text/html' in content_type
        is_safe_method = request.method in ('GET', 'HEAD')
        is_authenticated = bool(getattr(request, 'user', None) and request.user.is_authenticated)

        if is_authenticated and is_html and is_safe_method:
            patch_cache_control(
                response,
                no_cache=True,
                no_store=True,
                must_revalidate=True,
                private=True,
            )
            response['Pragma'] = 'no-cache'
            response['Expires'] = '0'

        return response
