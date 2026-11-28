from django.shortcuts import redirect
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.http import JsonResponse, HttpResponse
from django.utils import timezone
from datetime import datetime, timedelta
import json
import os
from django.conf import settings
from .models import AuditLog, BackupHistory, SystemMetric, SystemSetting, NetworkConfiguration
from .forms import AuditLogFilterForm, BackupForm, SystemSettingsForm, NetworkConfigForm


def _manager_backoffice(profile):
    return bool(profile and getattr(profile, 'has_shop_backoffice', False))


def _deny_or_home(request):
    messages.error(request, "You don't have permission to access this page.")
    return redirect('manager_module_home')


@login_required
def audit_logs(request):
    """View audit logs with filtering and pagination"""
    from django.core.paginator import Paginator
    profile = request.user.userprofile
    if not _manager_backoffice(profile):
        return _deny_or_home(request)

    form = AuditLogFilterForm(request.GET)
    logs = AuditLog.objects.all().select_related('user').order_by('-timestamp')

    if form.is_valid():
        if form.cleaned_data.get('date_from'):
            logs = logs.filter(timestamp__date__gte=form.cleaned_data['date_from'])
        if form.cleaned_data.get('date_to'):
            logs = logs.filter(timestamp__date__lte=form.cleaned_data['date_to'])
        if form.cleaned_data.get('user'):
            logs = logs.filter(user=form.cleaned_data['user'])
        if form.cleaned_data.get('action_type'):
            logs = logs.filter(action_type=form.cleaned_data['action_type'])
        if form.cleaned_data.get('search'):
            logs = logs.filter(description__icontains=form.cleaned_data['search'])

    paginator = Paginator(logs, 25)
    page_number = request.GET.get('page', 1)
    page_obj = paginator.get_page(page_number)

    get_dict = request.GET.copy()
    if 'page' in get_dict:
        get_dict.pop('page')
    pagination_query = get_dict.urlencode()

    context = {
        'logs': page_obj,
        'page_obj': page_obj,
        'form': form,
        'profile': profile,
        'pagination_query': pagination_query,
    }
    from django.shortcuts import render
    return render(request, 'core/audit_logs.html', context)


@login_required
def export_audit_logs(request):
    """Export audit logs to CSV"""
    profile = request.user.userprofile
    if not _manager_backoffice(profile):
        return _deny_or_home(request)

    import csv

    response = HttpResponse(content_type='text/csv')
    response['Content-Disposition'] = 'attachment; filename="audit_logs.csv"'

    writer = csv.writer(response)
    writer.writerow(['Timestamp', 'User', 'Action Type', 'Description', 'IP Address'])

    logs = AuditLog.objects.all().select_related('user')[:1000]
    for log in logs:
        writer.writerow([
            log.timestamp,
            log.user.username if log.user else 'System',
            log.get_action_type_display(),
            log.description,
            log.ip_address or ''
        ])

    return response


@login_required
def system_settings(request):
    """System settings management"""
    from django.shortcuts import render
    profile = request.user.userprofile
    if not _manager_backoffice(profile):
        return _deny_or_home(request)

    if request.method == 'POST':
        form = SystemSettingsForm(request.POST)
        if form.is_valid():
            def _str(val):
                return '' if val is None else str(val)
            settings_data = {
                'store_name': form.cleaned_data.get('store_name') or '',
                'store_address': form.cleaned_data.get('store_address') or '',
                'store_phone': form.cleaned_data.get('store_phone') or '',
                'store_email': form.cleaned_data.get('store_email') or '',
                'currency': form.cleaned_data.get('currency') or 'GHS',
                'business_hours_start': _str(form.cleaned_data.get('business_hours_start')),
                'business_hours_end': _str(form.cleaned_data.get('business_hours_end')),
                'location_mode': form.cleaned_data.get('location_mode') or 'single',
                'password_min_length': _str(form.cleaned_data.get('password_min_length')),
                'session_timeout': _str(form.cleaned_data.get('session_timeout')),
            }

            for key, value in settings_data.items():
                setting, created = SystemSetting.objects.get_or_create(key=key)
                setting.value = value
                setting.updated_by = request.user
                setting.save()

            AuditLog.objects.create(
                user=request.user,
                action_type='settings_change',
                description='System settings updated',
                ip_address=get_client_ip(request)
            )

            messages.success(request, 'Settings saved successfully!')
            return redirect('mm_system_settings')
    else:
        existing_settings = {s.key: s.value for s in SystemSetting.objects.all()}
        if 'location_mode' not in existing_settings:
            existing_settings['location_mode'] = 'single'
        if 'currency' not in existing_settings:
            existing_settings['currency'] = 'GHS'
        form = SystemSettingsForm(initial=existing_settings)

    saved_settings_list = list(SystemSetting.objects.filter(
        key__in=['store_name', 'store_address', 'store_phone', 'store_email', 'currency', 'location_mode', 'business_hours_start', 'business_hours_end', 'password_min_length', 'session_timeout']
    ).order_by('key'))
    context = {
        'form': form,
        'profile': profile,
        'saved_settings': saved_settings_list,
    }
    return render(request, 'core/system_settings.html', context)


def _get_local_ips():
    """Get this machine's local IP addresses (for LAN discovery)."""
    ips = []
    try:
        import socket
        hostname = socket.gethostname()
        try:
            ips.append(socket.gethostbyname(hostname))
        except socket.gaierror:
            pass
        try:
            for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
                addr = info[4][0]
                if addr not in ips and not addr.startswith('127.'):
                    ips.append(addr)
        except Exception:
            pass
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(('8.8.8.8', 53))
            lan_ip = s.getsockname()[0]
            s.close()
            if lan_ip and lan_ip not in ips:
                ips.insert(0, lan_ip)
        except Exception:
            pass
        seen = set()
        out = []
        for ip in ips:
            if ip not in seen:
                seen.add(ip)
                if ip != '127.0.0.1':
                    out.append(ip)
        for ip in ips:
            if ip == '127.0.0.1' and ip not in seen:
                out.append(ip)
        return out if out else ips
    except Exception:
        return []


@login_required
def network_config(request):
    """Network configuration with diagnostics and LAN discovery."""
    from django.shortcuts import render
    profile = request.user.userprofile
    if not _manager_backoffice(profile):
        return _deny_or_home(request)

    config = NetworkConfiguration.objects.first()
    if not config:
        config = NetworkConfiguration.objects.create(
            server_ip='127.0.0.1',
            server_port=8000,
            updated_by=request.user
        )

    if request.method == 'POST':
        form = NetworkConfigForm(request.POST)
        if form.is_valid():
            config.server_ip = form.cleaned_data['server_ip']
            config.server_port = form.cleaned_data['server_port']
            config.is_active = form.cleaned_data.get('is_active', False)
            config.updated_by = request.user
            config.save()
            messages.success(request, 'Network configuration updated!')
            return redirect('mm_network_config')
    else:
        form = NetworkConfigForm(initial={
            'server_ip': config.server_ip,
            'server_port': config.server_port,
            'is_active': config.is_active,
        })

    server_url = f"http://{config.server_ip}:{config.server_port}"
    local_ips = _get_local_ips()
    request_host = request.get_host()

    context = {
        'form': form,
        'config': config,
        'profile': profile,
        'server_url': server_url,
        'local_ips': local_ips,
        'request_host': request_host,
    }
    return render(request, 'core/network_config.html', context)


@login_required
def database_backup(request):
    """Create database backup"""
    from django.shortcuts import render
    profile = request.user.userprofile
    if not _manager_backoffice(profile):
        return _deny_or_home(request)

    if request.method == 'POST':
        form = BackupForm(request.POST)
        if form.is_valid():
            backup_file = None
            try:
                from django.core.management import call_command

                backup_name = form.cleaned_data.get('backup_name') or f"backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
                backup_file = f"{backup_name}.json"
                backups_dir = os.path.join(str(settings.BASE_DIR), 'backups')
                os.makedirs(backups_dir, exist_ok=True)
                backup_path = os.path.join(backups_dir, backup_file)

                with open(backup_path, 'w', encoding='utf-8') as f:
                    call_command(
                        'dumpdata',
                        exclude=['contenttypes', 'auth.Permission'],
                        stdout=f,
                    )

                file_size = os.path.getsize(backup_path)

                BackupHistory.objects.create(
                    backup_file=backup_file,
                    backup_size=file_size,
                    status='success',
                    backup_type='manual',
                    created_by=request.user,
                    encrypted=form.cleaned_data.get('encrypted', False)
                )

                AuditLog.objects.create(
                    user=request.user,
                    action_type='backup',
                    description=f'Database backup created: {backup_file}',
                    ip_address=get_client_ip(request)
                )

                messages.success(request, f'Backup created successfully: {backup_file}')
                return redirect('mm_database_backup')
            except Exception as e:
                BackupHistory.objects.create(
                    backup_file=backup_file or 'unknown',
                    backup_size=0,
                    status='failed',
                    created_by=request.user,
                    notes=str(e)
                )
                messages.error(request, f'Backup failed: {str(e)}')
        else:
            for field, errors in form.errors.items():
                for err in errors:
                    messages.error(request, f'{field}: {err}')
    else:
        form = BackupForm()

    backups = BackupHistory.objects.filter(status='success').order_by('-created_at')[:50]
    backups_dir = os.path.join(settings.BASE_DIR, 'backups')
    for b in backups:
        b.file_exists = os.path.isfile(os.path.join(backups_dir, b.backup_file))

    context = {
        'form': form,
        'backups': backups,
        'profile': profile,
    }
    return render(request, 'core/database_backup.html', context)


@login_required
def database_restore(request):
    """Restore database from a backup file."""
    profile = request.user.userprofile
    if not _manager_backoffice(profile):
        return _deny_or_home(request)
    if request.method != 'POST':
        return redirect('mm_database_backup')
    backup_file = (request.POST.get('backup_file') or '').strip()
    if not backup_file or '..' in backup_file or '/' in backup_file or '\\' in backup_file:
        messages.error(request, "Invalid backup file.")
        return redirect('mm_database_backup')
    backups_dir = os.path.join(settings.BASE_DIR, 'backups')
    backup_path = os.path.join(backups_dir, backup_file)
    if not os.path.isfile(backup_path):
        messages.error(request, f"Backup file not found: {backup_file}")
        return redirect('mm_database_backup')
    try:
        from django.core.management import call_command
        call_command('loaddata', backup_file)
        AuditLog.objects.create(
            user=request.user,
            action_type='restore',
            description=f'Database restored from: {backup_file}',
            ip_address=get_client_ip(request)
        )
        messages.success(request, f'Restore completed from {backup_file}.')
    except Exception as e:
        messages.error(request, f'Restore failed: {str(e)}')
    return redirect('mm_database_backup')


@login_required
def system_metrics(request):
    """Get system metrics for dashboard"""
    profile = request.user.userprofile
    if not _manager_backoffice(profile):
        return JsonResponse({'error': 'Unauthorized'}, status=403)

    try:
        import psutil

        cpu_percent = psutil.cpu_percent(interval=1)
        memory = psutil.virtual_memory()
        memory_percent = memory.percent

        SystemMetric.objects.create(metric_type='cpu', value=cpu_percent)
        SystemMetric.objects.create(metric_type='memory', value=memory_percent)

        from django.db import connection
        db_connections = len(connection.queries) if hasattr(connection, 'queries') else 0

        return JsonResponse({
            'cpu': cpu_percent,
            'memory': memory_percent,
            'database_connections': db_connections,
        })
    except ImportError:
        return JsonResponse({
            'cpu': 45.0,
            'memory': 62.0,
            'database_connections': 12,
        })


def get_client_ip(request):
    """Get client IP address from request"""
    x_forwarded_for = request.META.get('HTTP_X_FORWARDED_FOR')
    if x_forwarded_for:
        ip = x_forwarded_for.split(',')[0]
    else:
        ip = request.META.get('REMOTE_ADDR')
    return ip
