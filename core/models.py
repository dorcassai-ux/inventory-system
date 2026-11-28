from django.db import models
from django.contrib.auth.models import User
from django.db.models.signals import post_save, pre_save
from django.dispatch import receiver
from django.utils import timezone
from django.conf import settings


class Role(models.Model):
    """Roles defined by admin. Used when assigning system access (logins) to staff."""
    name = models.CharField(max_length=80)
    code = models.CharField(max_length=30, unique=True, help_text='Internal code e.g. admin, accountant')
    description = models.CharField(max_length=255, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name


def get_role_choices():
    """Role choices for user forms. Mini-shop mode: manager + sales only."""
    mini = getattr(settings, 'MINI_SHOP_MODE', False)
    allowed = getattr(settings, 'MINI_SHOP_ROLE_CODES', ('manager', 'sales'))
    try:
        qs = Role.objects.filter(is_active=True).order_by('name')
        if qs.exists():
            choices = [(r.code, r.name) for r in qs]
        else:
            choices = [
                ('admin', 'Administrator'),
                ('manager', 'Store Manager'),
                ('accountant', 'Accountant'),
                ('sales', 'Sales Person'),
                ('stock_keeper', 'Stock Keeper'),
            ]
    except Exception:
        choices = [
            ('manager', 'Store Manager'),
            ('sales', 'Sales Person'),
        ]
    if mini:
        choices = [(c, label) for c, label in choices if c in allowed]
        if not choices:
            choices = [('manager', 'Store Manager'), ('sales', 'Sales Person')]
    return choices


class UserProfile(models.Model):
    ROLE_CHOICES = [
        ('admin', 'Administrator'),
        ('manager', 'Store Manager'),
        ('accountant', 'Accountant'),
        ('sales', 'Sales Person'),
        ('stock_keeper', 'Stock Keeper'),
    ]

    user = models.OneToOneField(User, on_delete=models.CASCADE)
    role = models.CharField(max_length=30, choices=ROLE_CHOICES, default='sales')
    phone = models.CharField(max_length=20, blank=True)
    
    # Permission flags
    can_approve_credit = models.BooleanField(default=False)
    can_manage_users = models.BooleanField(default=False)
    can_view_reports = models.BooleanField(default=True)
    can_manage_inventory = models.BooleanField(default=False)
    force_password_change = models.BooleanField(default=False)
    
    def __str__(self):
        return f"{self.user.username} ({self.get_role_display()})"
    
    @property
    def is_admin(self):
        # Superusers must always resolve to admin dashboard/permissions
        # even if profile.role was accidentally left as 'sales'.
        return self.role == 'admin' or bool(getattr(self.user, 'is_superuser', False))
    
    @property
    def is_manager(self):
        return self.role == 'manager'
    
    @property
    def is_accountant(self):
        return self.role == 'accountant'
    
    @property
    def is_sales(self):
        return self.role == 'sales'
    
    @property
    def is_stock_keeper(self):
        return self.role == 'stock_keeper'

    @property
    def has_shop_backoffice(self):
        """Unified back office (admin, manager, accountant absorbed into one interface)."""
        return self.is_manager or self.is_admin or self.is_accountant

    def apply_role_permissions(self):
        """Set permission flags from role (mini-shop: back-office = full access, sales = POS)."""
        if self.role in ('manager', 'admin', 'accountant'):
            self.can_manage_inventory = True
            self.can_manage_users = True
            self.can_approve_credit = True
            self.can_view_reports = True
        elif self.role == 'sales':
            self.can_manage_inventory = False
            self.can_manage_users = False
            self.can_approve_credit = False
            self.can_view_reports = True

@receiver(pre_save, sender=UserProfile)
def userprofile_apply_role_permissions(sender, instance, **kwargs):
    if getattr(settings, 'MINI_SHOP_MODE', False):
        instance.apply_role_permissions()


@receiver(post_save, sender=User)
def create_user_profile(sender, instance, created, **kwargs):
    if created:
        UserProfile.objects.create(user=instance)

@receiver(post_save, sender=User)
def save_user_profile(sender, instance, **kwargs):
    if hasattr(instance, 'userprofile'):
        instance.userprofile.save()

class AuditLog(models.Model):
    ACTION_TYPES = [
        ('login', 'Login'),
        ('logout', 'Logout'),
        ('create', 'Create'),
        ('update', 'Update'),
        ('delete', 'Delete'),
        ('view', 'View'),
        ('export', 'Export'),
        ('backup', 'Backup'),
        ('restore', 'Restore'),
        ('settings_change', 'Settings Change'),
        ('security_alert', 'Security Alert'),
    ]
    
    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True)
    action_type = models.CharField(max_length=50, choices=ACTION_TYPES)
    description = models.TextField()
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.TextField(blank=True)
    timestamp = models.DateTimeField(auto_now_add=True)
    related_object_type = models.CharField(max_length=100, blank=True)
    related_object_id = models.PositiveIntegerField(null=True, blank=True)
    
    class Meta:
        ordering = ['-timestamp']
        indexes = [
            models.Index(fields=['-timestamp']),
            models.Index(fields=['user', '-timestamp']),
            models.Index(fields=['action_type', '-timestamp']),
        ]
    
    def __str__(self):
        return f"{self.user.username if self.user else 'System'} - {self.get_action_type_display()} - {self.timestamp}"

class BackupHistory(models.Model):
    STATUS_CHOICES = [
        ('success', 'Success'),
        ('failed', 'Failed'),
        ('in_progress', 'In Progress'),
    ]
    
    backup_file = models.CharField(max_length=255)
    backup_size = models.BigIntegerField()  # Size in bytes
    status = models.CharField(max_length=20, choices=STATUS_CHOICES)
    backup_type = models.CharField(max_length=50, default='manual')  # manual, scheduled
    schedule_type = models.CharField(max_length=20, blank=True)  # daily, weekly, monthly
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    notes = models.TextField(blank=True)
    encrypted = models.BooleanField(default=False)
    
    class Meta:
        ordering = ['-created_at']
        verbose_name_plural = 'Backup Histories'
    
    def __str__(self):
        return f"Backup {self.backup_file} - {self.get_status_display()} - {self.created_at}"

class SystemMetric(models.Model):
    METRIC_TYPES = [
        ('cpu', 'CPU Usage'),
        ('memory', 'Memory Usage'),
        ('disk', 'Disk Usage'),
        ('database_connections', 'Database Connections'),
        ('active_users', 'Active Users'),
    ]
    
    metric_type = models.CharField(max_length=50, choices=METRIC_TYPES)
    value = models.FloatField()
    timestamp = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        ordering = ['-timestamp']
        indexes = [
            models.Index(fields=['metric_type', '-timestamp']),
        ]
    
    def __str__(self):
        return f"{self.get_metric_type_display()}: {self.value}% at {self.timestamp}"

class SystemSetting(models.Model):
    CATEGORY_CHOICES = [
        ('general', 'General'),
        ('business', 'Business'),
        ('security', 'Security'),
        ('notifications', 'Notifications'),
        ('backup', 'Backup'),
        ('network', 'Network'),
    ]
    
    key = models.CharField(max_length=100, unique=True)
    value = models.TextField()
    category = models.CharField(max_length=50, choices=CATEGORY_CHOICES, default='general')
    description = models.TextField(blank=True)
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True)
    
    class Meta:
        ordering = ['category', 'key']
    
    def __str__(self):
        return f"{self.key} = {self.value}"

class NetworkConfiguration(models.Model):
    server_ip = models.GenericIPAddressField()
    server_port = models.PositiveIntegerField(default=8000)
    is_active = models.BooleanField(default=True)
    last_updated = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True)
    
    class Meta:
        verbose_name_plural = 'Network Configurations'
    
    def __str__(self):
        return f"{self.server_ip}:{self.server_port}"

class ActiveSession(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    session_key = models.CharField(max_length=40)
    ip_address = models.GenericIPAddressField()
    user_agent = models.TextField(blank=True)
    last_activity = models.DateTimeField(auto_now=True)
    is_active = models.BooleanField(default=True)
    
    class Meta:
        ordering = ['-last_activity']
    
    def __str__(self):
        return f"{self.user.username} - {self.last_activity}"

# Business Models
class SalesTarget(models.Model):
    PERIOD_TYPES = [
        ('daily', 'Daily'),
        ('weekly', 'Weekly'),
        ('monthly', 'Monthly'),
        ('quarterly', 'Quarterly'),
        ('yearly', 'Yearly'),
    ]
    
    period_type = models.CharField(max_length=20, choices=PERIOD_TYPES)
    target_date = models.DateField()
    target_amount = models.DecimalField(max_digits=12, decimal_places=2)
    achieved_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        ordering = ['-target_date']
        unique_together = ['period_type', 'target_date']
    
    def __str__(self):
        return f"{self.get_period_type_display()} Target - {self.target_date}: ${self.target_amount}"
    
    @property
    def achievement_percentage(self):
        if self.target_amount > 0:
            return (self.achieved_amount / self.target_amount) * 100
        return 0

class KPIDefinition(models.Model):
    PERIOD_CHOICES = [
        ('daily', 'Daily'),
        ('weekly', 'Weekly'),
        ('monthly', 'Monthly'),
        ('quarterly', 'Quarterly'),
    ]
    
    name = models.CharField(max_length=100)
    calculation_formula = models.TextField()
    target_value = models.FloatField()
    period = models.CharField(max_length=20, choices=PERIOD_CHOICES)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        ordering = ['name']
    
    def __str__(self):
        return f"{self.name} - Target: {self.target_value}"

class Promotion(models.Model):
    PROMOTION_TYPES = [
        ('percentage', 'Percentage Discount'),
        ('fixed', 'Fixed Amount Discount'),
        ('buy_x_get_y', 'Buy X Get Y'),
    ]
    
    name = models.CharField(max_length=200)
    promotion_type = models.CharField(max_length=20, choices=PROMOTION_TYPES)
    value = models.DecimalField(max_digits=10, decimal_places=2)
    start_date = models.DateField()
    end_date = models.DateField()
    is_active = models.BooleanField(default=True)
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        ordering = ['-start_date']
    
    def __str__(self):
        return f"{self.name} - {self.get_promotion_type_display()}"

class StaffSchedule(models.Model):
    staff = models.ForeignKey(User, on_delete=models.CASCADE, related_name='schedules')
    shift_date = models.DateField()
    shift_start = models.TimeField()
    shift_end = models.TimeField()
    role = models.CharField(max_length=100, blank=True)
    notes = models.TextField(blank=True)
    is_confirmed = models.BooleanField(default=False)
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name='schedules_created')
    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        ordering = ['shift_date', 'shift_start']
        unique_together = ['staff', 'shift_date', 'shift_start']
    
    def __str__(self):
        return f"{self.staff.username} - {self.shift_date} {self.shift_start}-{self.shift_end}"

class Attendance(models.Model):
    STATUS_CHOICES = [
        ('present', 'Present'),
        ('absent', 'Absent'),
        ('late', 'Late'),
        ('early_leave', 'Early Leave'),
    ]
    
    staff = models.ForeignKey(User, on_delete=models.CASCADE, related_name='attendances')
    schedule = models.ForeignKey('StaffSchedule', on_delete=models.SET_NULL, null=True, blank=True)
    attendance_date = models.DateField()
    check_in = models.DateTimeField(null=True, blank=True)
    check_out = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='present')
    notes = models.TextField(blank=True)
    
    class Meta:
        ordering = ['-attendance_date']
        unique_together = ['staff', 'attendance_date']
    
    def __str__(self):
        return f"{self.staff.username} - {self.attendance_date} - {self.get_status_display()}"
