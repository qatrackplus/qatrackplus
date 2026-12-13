from collections import defaultdict

from django import forms
from django.contrib import admin, messages
from django.contrib.auth.admin import GroupAdmin, UserAdmin
from django.contrib.auth.models import Group, User
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect
from django.template.response import TemplateResponse
from django.urls import path
from django.utils.html import escape
from django.utils.safestring import mark_safe
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _l
from django.views.decorators.clickjacking import xframe_options_deny
from django.views.decorators.http import require_http_methods

from qatrack.accounts import models
from qatrack.accounts.backends import differs_only_in_case
from qatrack.accounts.merge import already_merged, merge_users
from qatrack.qatrack_core.admin import BaseQATrackAdmin


class AdminFilter(admin.SimpleListFilter):
    # Replace Staff with Admin

    title = _l('Admin Status')

    parameter_name = 'is_admin'

    def lookups(self, request, model_admin):
        """
        Returns a list of tuples. The first element in each
        tuple is the coded value for the option that will
        appear in the URL query. The second element is the
        human-readable name for the option that will appear
        in the right sidebar.
        """
        return (
            ('yes', _('Yes')),
            ('no', _('No')),
        )

    def queryset(self, request, queryset):

        if self.value() == 'yes':
            return queryset.filter(is_staff=True)

        elif self.value() == 'no':
            return queryset.filter(is_staff=False)

        return queryset


class QATrackUserAdmin(UserAdmin):

    actions = ('merge_selected',)
    list_filter = (AdminFilter, 'is_superuser', 'is_active', 'groups')
    list_display = ('username', 'email', 'first_name', 'last_name', "is_admin")

    def has_change_permission(self, request, obj=None):

        if obj and obj.username == "QATrack+ Internal":
            return False

        return super().has_change_permission(request, obj=obj)

    def get_form(self, request, obj=None, **kwargs):
        form = super().get_form(request, obj=obj, **kwargs)
        if obj and 'is_staff' in form.base_fields:
            form.base_fields['is_staff'].label = _("Admin Status")

        return form

    @admin.display(boolean=True)
    def is_admin(self, obj):
        return obj.is_staff

    def get_urls(self):
        def protected(view, methods):
            return xframe_options_deny(self.admin_site.admin_view(require_http_methods(methods)(view)))

        return [
            path('duplicates/', protected(self.duplicates_view, ['GET']), name='auth_user_duplicates'),
            path(
                'merge/<int:keep_id>/<int:duplicate_id>/',
                protected(self.merge_view, ['GET', 'POST']),
                name='auth_user_merge',
            ),
        ] + super().get_urls()

    def has_merge_permission(self, request):
        return request.user.is_superuser and self.has_change_permission(request)

    @admin.action(permissions=['merge'], description=_l('Merge the two selected users'))
    def merge_selected(self, request, queryset):
        users = list(queryset.order_by('-is_active', 'pk')[:3])
        if len(users) != 2:
            self.message_user(request, _('Select exactly two users to merge.'), messages.ERROR)
            return
        keep, duplicate = users
        if duplicate == request.user:
            keep, duplicate = duplicate, keep
        return redirect('admin:auth_user_merge', keep.pk, duplicate.pk)

    def duplicates_view(self, request):
        if not self.has_merge_permission(request):
            raise PermissionDenied
        groups = defaultdict(list)
        for user in self.get_queryset(request).order_by('username'):
            if already_merged(user) or not self.has_change_permission(request, user):
                continue
            for label, value in [(_('Username'), user.username), (_('Email'), user.email)]:
                if value.strip():
                    groups[label, value.lower()].append(user)

        context = {
            **self.admin_site.each_context(request),
            'opts': self.opts,
            'title': _('Find duplicate accounts'),
            'groups': [(label, value, users) for (label, value), users in groups.items() if len(users) > 1],
        }
        return TemplateResponse(request, 'admin/auth/user/duplicates.html', context)

    @transaction.atomic
    def merge_view(self, request, keep_id, duplicate_id):
        if not self.has_merge_permission(request):
            raise PermissionDenied
        users = self.get_queryset(request)
        keep = get_object_or_404(users, pk=keep_id)
        duplicate = get_object_or_404(users, pk=duplicate_id)
        if not all(self.has_change_permission(request, user) for user in (keep, duplicate)):
            raise PermissionDenied
        if duplicate == request.user:
            raise PermissionDenied(_('You cannot merge away your own account.'))

        preview = request.method == 'GET'
        try:
            result = merge_users(keep, duplicate, dry_run=preview)
        except ValueError as error:
            self.message_user(request, str(error), messages.ERROR)
            return redirect('admin:auth_user_changelist')

        if not preview:
            message = _('Merged %(old)s (ID %(id)s) into %(keep)s. The inactive account is now %(new)s.') % {
                'old': result.old_username,
                'id': duplicate.pk,
                'keep': keep.username,
                'new': result.new_username,
            }
            self.log_change(request, keep, message)
            self.message_user(request, message, messages.SUCCESS)
            return redirect('admin:auth_user_change', keep.pk)

        context = {
            **self.admin_site.each_context(request),
            'opts': self.opts,
            'title': _('Merge accounts'),
            'keep': keep,
            'duplicate': duplicate,
            'result': result,
            'rename_needed': not differs_only_in_case(keep.username, duplicate.username),
        }
        return TemplateResponse(request, 'admin/auth/user/merge.html', context)


class GroupForm(forms.ModelForm):

    default_group = forms.BooleanField(
        label=_l("Default Group"),
        required=False,
        help_text=_l("Should users be added to this group by default"),
    )

    class Meta:
        model = Group
        fields = ("name", "permissions", "default_group")


class QATrackGroupAdmin(GroupAdmin):
    form = GroupForm
    list_display = ("name", "is_default")

    def get_form(self, request, obj=None, change=False, **kwargs):
        form = super().get_form(request, obj=obj, change=change, **kwargs)
        if obj and models.DefaultGroup.objects.filter(group=obj).exists():
            form.base_fields['default_group'].initial = True
        return form

    def save_model(self, request, obj, form, change):

        super().save_model(request, obj, form, change)

        if form.cleaned_data.get("default_group"):
            models.DefaultGroup.objects.get_or_create(group=obj)
        else:
            models.DefaultGroup.objects.filter(group=obj).delete()

    def get_queryset(self, *args, **kwargs):
        return super().get_queryset(*args, **kwargs).prefetch_related("defaultgroup_set")

    @admin.display(boolean=True)
    def is_default(self, obj):
        return bool(obj.defaultgroup_set.all())


class ActiveDirectoryGroupMapAdmin(BaseQATrackAdmin):

    list_display = ("get_ad_group", "get_groups", "account_qualifier")
    list_filter = (
        "groups",
        "account_qualifier",
    )
    search_fields = ("ad_group", "groups__name")

    @admin.display(description=_l("QATrack+ Groups"))
    def get_groups(self, obj):
        return ', '.join(sorted(obj.groups.values_list("name", flat=True)))

    @admin.display(description=_l("Active Directory Group Name"))
    @mark_safe
    def get_ad_group(self, obj):
        if not obj.ad_group:
            return '<em>' + _("Default Groups") + "</em>"
        return escape(obj.ad_group)


admin.site.unregister(User)
admin.site.unregister(Group)
admin.site.register(User, QATrackUserAdmin)
admin.site.register(Group, QATrackGroupAdmin)
admin.site.register(models.ActiveDirectoryGroupMap, ActiveDirectoryGroupMapAdmin)
