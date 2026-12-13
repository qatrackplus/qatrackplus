from datetime import timedelta
from io import StringIO
from unittest.mock import patch

import pytest
from django.contrib.auth.models import Group, Permission, User
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db.models import UniqueConstraint
from django.test import TestCase
from django.utils import timezone
from django_comments.models import Comment
from rest_framework.authtoken.models import Token

from qatrack.accounts.backends import (
    ActiveDirectoryGroupMembershipSSLBackend,
    QATrackAdfsAuthCodeBackend,
    WindowsIntegratedAuthenticationBackend,
)
from qatrack.accounts.merge import already_merged, merge_users
from qatrack.notifications.common.models import RecipientGroup
from qatrack.qa.tests import utils
from qatrack.reports.models import ReportSchedule, SavedReport
from qatrack.service_log.models import Hours, ReturnToServiceQA
from qatrack.service_log.tests.utils import create_service_event


class AccountPair(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.keep = User.objects.create_user('jsmith', 'j@example.org', 'secret', first_name='Jane', last_name='Smith')
        cls.duplicate = User.objects.create_superuser('jane', 'other@example.org', 'other')
        cls.group = Group.objects.create(name='Physicists')
        cls.permission = Permission.objects.get(content_type__app_label='auth', codename='change_user')
        cls.duplicate.groups.add(cls.group)
        cls.duplicate.user_permissions.add(cls.permission)

    def assert_unchanged(self):
        self.duplicate.refresh_from_db()
        assert self.duplicate.username == 'jane'
        assert self.duplicate.is_active
        assert self.group in self.duplicate.groups.all()
        assert self.permission in self.duplicate.user_permissions.all()
        assert not self.keep.groups.exists()
        assert not self.keep.user_permissions.exists()


class TestMergeUsers(AccountPair):
    def test_moves_test_list_history(self):
        record = utils.create_test_list_instance(created_by=self.duplicate)
        result = merge_users(self.keep, self.duplicate)
        record.refresh_from_db()
        assert record.created_by == record.modified_by == self.keep
        assert result.moved['qa.TestListInstance.created_by'] == 1
        assert result.moved['qa.TestListInstance.modified_by'] == 1

    def test_moves_test_instance_history(self):
        record = utils.create_test_instance(created_by=self.duplicate)
        record.reviewed_by = self.duplicate
        record.save(update_fields=['reviewed_by'])
        merge_users(self.keep, self.duplicate)
        record.refresh_from_db()
        assert record.created_by == record.modified_by == record.reviewed_by == self.keep

    def test_moves_service_event_and_hidden_foreign_key(self):
        event = create_service_event(user_created_by=self.duplicate)
        assignment = ReturnToServiceQA.objects.create(
            service_event=event,
            unit_test_collection=utils.create_unit_test_collection(),
            user_assigned_by=self.duplicate,
            datetime_assigned=timezone.now(),
        )
        merge_users(self.keep, self.duplicate)
        event.refresh_from_db()
        assignment.refresh_from_db()
        assert event.user_created_by == assignment.user_assigned_by == self.keep

    def test_moves_comment_author_and_generic_target(self):
        comment = Comment.objects.create(site_id=1, comment='test', user=self.duplicate, content_object=self.duplicate)
        merge_users(self.keep, self.duplicate)
        comment.refresh_from_db()
        assert comment.user == comment.content_object == self.keep

    def test_generic_targets_scoped_by_content_type(self):
        group = Group.objects.create(pk=self.duplicate.pk + 1000, name='Control')
        other = User.objects.create_user('other', pk=group.pk)
        comment = Comment.objects.create(site_id=1, comment='test', content_object=group)
        merge_users(self.keep, other)
        comment.refresh_from_db()
        assert comment.content_object == group

    def test_moves_recipients(self):
        recipients = RecipientGroup.objects.create(name='Notify')
        recipients.users.add(self.duplicate)
        merge_users(self.keep, self.duplicate)
        assert list(recipients.users.all()) == [self.keep]

    def test_moves_report_schedule(self):
        owners = dict(created_by=self.duplicate, modified_by=self.duplicate)
        report = SavedReport.objects.create(title='Daily', report_type='qc', **owners)
        schedule = ReportSchedule.objects.create(report=report, time='00:00', schedule='RRULE:FREQ=DAILY', **owners)
        schedule.users.add(self.duplicate)
        merge_users(self.keep, self.duplicate)
        schedule.refresh_from_db()
        assert schedule.created_by == schedule.modified_by == self.keep
        assert list(schedule.users.all()) == [self.keep]

    def test_combines_groups_and_direct_permissions(self):
        existing = Group.objects.create(name='Existing')
        self.keep.groups.add(existing)
        result = merge_users(self.keep, self.duplicate)
        assert set(self.keep.groups.all()) == {existing, self.group}
        assert list(self.keep.user_permissions.all()) == [self.permission]
        assert result.groups == ['Physicists']
        assert result.permissions == ['auth.change_user']
        assert not self.duplicate.groups.exists()
        assert not self.duplicate.user_permissions.exists()

    def test_shared_memberships_remain_with_both(self):
        self.keep.groups.add(self.group)
        self.keep.user_permissions.add(self.permission)
        result = merge_users(self.keep, self.duplicate)
        assert result.groups == result.permissions == []
        assert len(result.not_moved) == 2
        for user in [self.keep, self.duplicate]:
            assert list(user.groups.all()) == [self.group]
            assert list(user.user_permissions.all()) == [self.permission]

    def test_unique_together_including_null(self):
        event = create_service_event()
        for user in [self.keep, self.duplicate]:
            Hours.objects.create(service_event=event, user=user, time=timedelta(hours=1))
        result = merge_users(self.keep, self.duplicate)
        assert result.not_moved[0][:2] == ('service_log.Hours.user', 1)
        assert Hours.objects.filter(user=self.duplicate, service_event=event).exists()

    def test_unique_constraint(self):
        self.keep.groups.add(self.group)
        opts = User.groups.through._meta
        constraint = UniqueConstraint(fields=('user', 'group'), name='membership')
        with patch.object(opts, 'unique_together', ()), patch.object(opts, 'constraints', [constraint]):
            result = merge_users(self.keep, self.duplicate)
        assert result.not_moved[0][:2] == ('auth.User_groups.user', 1)

    def test_unique_field(self):
        self.keep.groups.add(Group.objects.create(name='Other'))
        field = User.groups.through._meta.get_field('user')
        with patch.object(field, '_unique', True):
            result = merge_users(self.keep, self.duplicate)
        assert result.not_moved[0][:2] == ('auth.User_groups.user', 1)
        assert self.group in self.duplicate.groups.all()

    def test_never_transfers_or_discloses_api_token(self):
        token = Token.objects.create(user=self.duplicate)
        result = merge_users(self.keep, self.duplicate)
        token.refresh_from_db()
        assert token.user == self.duplicate
        assert result.not_moved[0][:2] == ('authtoken.Token.user', 1)
        assert token.key not in str(result)

    def test_dry_run_matches_real_merge(self):
        preview = merge_users(self.keep, self.duplicate, dry_run=True)
        self.assert_unchanged()
        assert merge_users(self.keep, self.duplicate) == preview

    def test_failure_after_reassignment_rolls_back(self):
        with patch.object(User, 'save', side_effect=RuntimeError), pytest.raises(RuntimeError):
            merge_users(self.keep, self.duplicate)
        self.assert_unchanged()

    def test_keeper_unchanged(self):
        original = User.objects.filter(pk=self.keep.pk).values().get()
        merge_users(self.keep, self.duplicate)
        self.keep.refresh_from_db()
        assert self.keep.check_password('secret')
        assert User.objects.filter(pk=self.keep.pk).values().get() == original

    def test_retires_duplicate_without_deleting(self):
        result = merge_users(self.keep, self.duplicate)
        self.duplicate.refresh_from_db()
        assert not self.duplicate.is_active
        assert self.duplicate.username == result.new_username == f'jane.merged-{self.duplicate.pk}'
        assert result.old_username == 'jane'
        assert already_merged(self.duplicate)

    def test_truncated_name_and_case_insensitive_collision(self):
        limit = User._meta.get_field('username').max_length
        self.duplicate.username = 'é' * limit
        self.duplicate.save()
        suffix = f'.merged-{self.duplicate.pk}'
        User.objects.create_user('É' * (limit - len(suffix)) + suffix.upper())
        result = merge_users(self.keep, self.duplicate)
        assert len(result.new_username) == limit
        assert result.new_username.endswith(suffix + '-1')
        self.duplicate.refresh_from_db()
        assert already_merged(self.duplicate)

    def test_directory_logins_after_merge(self):
        if User.objects.filter(username='JSmith').exists():
            pytest.skip('Username uniqueness prevents case variants on this database.')
        self.duplicate.username = 'JSmith'
        self.duplicate.save()
        merge_users(self.keep, self.duplicate)
        with patch('qatrack.accounts.backends.ldap', create=True):
            ad = ActiveDirectoryGroupMembershipSSLBackend()
        attrs = dict(email='', first_name='', last_name='', member_of=[])
        assert ad.get_or_create_user('JSmith', attrs) == self.keep
        assert WindowsIntegratedAuthenticationBackend().authenticate(None, username='JSmith') == self.keep
        assert QATrackAdfsAuthCodeBackend().create_user({'winaccountname': 'JSmith'}) == self.keep

    def test_self_merge_refused(self):
        with pytest.raises(ValueError, match='itself'):
            merge_users(self.keep, self.keep)
        self.assert_unchanged()

    def test_inactive_keeper_refused(self):
        User.objects.filter(pk=self.keep.pk).update(is_active=False)
        with pytest.raises(ValueError, match='inactive'):
            merge_users(self.keep, self.duplicate)
        self.assert_unchanged()

    def test_allow_inactive_does_not_reactivate(self):
        User.objects.filter(pk=self.keep.pk).update(is_active=False)
        merge_users(self.keep, self.duplicate, allow_inactive_keep=True)
        self.keep.refresh_from_db()
        assert not self.keep.is_active
        assert self.group in self.keep.groups.all()


class TestMergeCommand(AccountPair):
    def command(self, *args):
        output = StringIO()
        call_command('merge_users', *args, stdout=output)
        return output.getvalue()

    def test_preview_reports_changes_and_warnings(self):
        Token.objects.create(user=self.duplicate)
        output = self.command('jsmith', 'jane', '--dry-run')
        for text in [
            'Dry run',
            'KEEP: jsmith',
            'DUPLICATE: jane',
            'active=True',
            'staff=True',
            'superuser=True',
            'Back up',
            'flags are not copied',
            'auth.User_groups.user: 1',
            'Physicists',
            'auth.change_user',
            'Not moved: authtoken.Token.user',
            'jane.merged-',
            'Rename KEEP',
        ]:
            assert text in output
        self.assert_unchanged()

    def test_cancel(self):
        with patch('builtins.input', return_value='no'):
            assert 'Cancelled' in self.command('jsmith', 'jane')
        self.assert_unchanged()

    def test_confirm(self):
        with patch('builtins.input', return_value='yes') as prompt:
            assert 'Merged jane into jsmith' in self.command('jsmith', 'jane')
        prompt.assert_called_once()
        assert self.group in self.keep.groups.all()

    def test_ids_and_no_input(self):
        self.command(str(self.keep.pk), str(self.duplicate.pk), '--ids', '--no-input')
        assert self.permission in self.keep.user_permissions.all()

    def test_repeated_merge_does_nothing(self):
        merge_users(self.keep, self.duplicate)
        assert 'Nothing to do' in self.command(str(self.keep.pk), str(self.duplicate.pk), '--ids')

    def test_unknown_username(self):
        with pytest.raises(CommandError, match='missing'):
            self.command('jsmith', 'missing', '--no-input')

    def test_invalid_id(self):
        with pytest.raises(CommandError, match='ID'):
            self.command('unknown', str(self.duplicate.pk), '--ids')

    def test_self_merge_error(self):
        with pytest.raises(CommandError, match='itself'):
            self.command('jsmith', 'jsmith')

    def test_inactive_without_override(self):
        User.objects.filter(pk=self.keep.pk).update(is_active=False)
        with pytest.raises(CommandError, match='inactive'):
            self.command('jsmith', 'jane', '--no-input')

    def test_inactive_override(self):
        User.objects.filter(pk=self.keep.pk).update(is_active=False)
        self.command('jsmith', 'jane', '--allow-inactive-keep', '--no-input')
        assert self.group in self.keep.groups.all()
