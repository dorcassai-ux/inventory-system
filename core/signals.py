from django.contrib.auth.signals import user_logged_in, user_logged_out
from django.dispatch import receiver
from django.utils import timezone
from .models import AuditLog, ActiveSession

def get_client_ip(request):
    """Get client IP address from request"""
    x_forwarded_for = request.META.get('HTTP_X_FORWARDED_FOR')
    if x_forwarded_for:
        ip = x_forwarded_for.split(',')[0]
    else:
        ip = request.META.get('REMOTE_ADDR', '')
    return ip

@receiver(user_logged_in)
def log_user_login(sender, request, user, **kwargs):
    """Log user login action"""
    try:
        ip_address = get_client_ip(request)
        user_agent = request.META.get('HTTP_USER_AGENT', '')[:500]
        session_key = request.session.session_key
        
        # Log login action
        AuditLog.objects.create(
            user=user,
            action_type='login',
            description=f'User {user.username} logged into the system',
            ip_address=ip_address,
            user_agent=user_agent,
        )
        
        # Update active session
        if session_key:
            ActiveSession.objects.update_or_create(
                user=user,
                session_key=session_key,
                defaults={
                    'ip_address': ip_address,
                    'user_agent': user_agent,
                    'is_active': True,
                }
            )
    except Exception:
        # Don't break login if logging fails
        pass
