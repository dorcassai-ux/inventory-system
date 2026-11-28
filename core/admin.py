from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.contrib.auth.models import User
from .models import UserProfile

class UserProfileInline(admin.StackedInline):
    model = UserProfile
    can_delete = False
    verbose_name_plural = 'Profile'
    fk_name = 'user'

class CustomUserAdmin(BaseUserAdmin):
    inlines = (UserProfileInline,)
    list_display = ('username', 'email', 'first_name', 'last_name', 'is_staff', 'is_active', 'get_role')
    list_filter = ('is_staff', 'is_active', 'userprofile__role')
    
    def get_role(self, obj):
        if hasattr(obj, 'userprofile'):
            return obj.userprofile.get_role_display()
        return 'N/A'
    get_role.short_description = 'Role'
    
    def get_inline_instances(self, request, obj=None):
        if not obj:
            return list()
        return super().get_inline_instances(request, obj)

@admin.register(UserProfile)
class UserProfileAdmin(admin.ModelAdmin):
    list_display = ['user', 'role', 'phone', 'can_approve_credit', 'can_manage_users', 'can_view_reports', 'can_manage_inventory']
    list_filter = ['role', 'can_approve_credit', 'can_manage_users', 'can_view_reports', 'can_manage_inventory']
    search_fields = ['user__username', 'user__email', 'phone']
    fieldsets = (
        ('User Information', {
            'fields': ('user', 'role', 'phone')
        }),
        ('Permissions', {
            'fields': ('can_approve_credit', 'can_manage_users', 'can_view_reports', 'can_manage_inventory')
        }),
    )

# Re-register UserAdmin
admin.site.unregister(User)
admin.site.register(User, CustomUserAdmin)
