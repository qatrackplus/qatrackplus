from unittest.mock import patch

import pytest
from django.contrib.admin.models import CHANGE, LogEntry
from django.contrib.auth.models import Group, Permission, User
from django.test import Client, TestCase
from django.urls import reverse

from qatrack.accounts.admin import QATrackUserAdmin
from qatrack.accounts.merge import merge_users


def merge_url(keep, duplicate):
    return reverse('admin:auth_user_merge', args=[keep.pk, duplicate.pk])


class TestMergeAdmin(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser('operator')
        cls.staff = User.objects.create_user('staff', is_staff=True)
        cls.staff.user_permissions.add(Permission.objects.get(content_type__app_label='auth', codename='change_user'))
        cls.keep = User.objects.create_user('jsmith', email='j@example.org')
        cls.duplicate = User.objects.create_user('jane', email='J@example.org')
        cls.group = Group.objects.create(name='Reviewers')
        cls.duplicate.groups.add(cls.group)
        cls.changelist = reverse('admin:auth_user_changelist')
        cls.duplicates = reverse('admin:auth_user_duplicates')
        cls.merge = merge_url(cls.keep, cls.duplicate)

    def setUp(self):
        self.client.force_login(self.admin)

    def assert_unchanged(self):
        self.duplicate.refresh_from_db()
        assert self.duplicate.username == 'jane'
        assert self.duplicate.is_active
        assert self.duplicate.groups.filter(pk=self.group.pk).exists()
        assert not self.keep.groups.exists()

    def test_changelist_offers_both_actions(self):
        page = self.client.get(self.changelist)
        self.assertContains(page, self.duplicates)
        self.assertContains(page, 'Merge the two selected users')

    def test_staff_changelist_hides_actions(self):
        self.client.force_login(self.staff)
        page = self.client.get(self.changelist)
        self.assertNotContains(page, self.duplicates)
        self.assertNotContains(page, 'merge_selected')

    def test_anonymous_redirected(self):
        for url in [self.merge, self.duplicates]:
            assert Client().get(url).status_code == 302

    def test_staff_cannot_find_duplicates(self):
        self.client.force_login(self.staff)
        assert self.client.get(self.duplicates).status_code == 403

    def test_staff_cannot_preview(self):
        self.client.force_login(self.staff)
        assert self.client.get(self.merge).status_code == 403

    def test_staff_cannot_merge(self):
        self.client.force_login(self.staff)
        assert self.client.post(self.merge).status_code == 403
        self.assert_unchanged()

    def test_pages_deny_framing(self):
        for url in [self.merge, self.duplicates]:
            assert self.client.get(url)['X-Frame-Options'] == 'DENY'

    def test_email_group_has_both_directions(self):
        page = self.client.get(self.duplicates)
        self.assertContains(page, self.merge)
        self.assertContains(page, merge_url(self.duplicate, self.keep))
        self.assertNotContains(page, merge_url(self.keep, self.keep))

    def test_each_other_account_is_a_target(self):
        third = User.objects.create_user('third', email=self.keep.email)
        page = self.client.get(self.duplicates)
        for source in [self.keep, self.duplicate, third]:
            for target in [self.keep, self.duplicate, third]:
                if target != source:
                    self.assertContains(page, merge_url(target, source))

    def test_unicode_username_groups_use_python_lower(self):
        first = User(pk=101, username='Élodie')
        second = User(pk=102, username='élodie')
        accent = User(pk=103, username='elodie')
        with patch.object(QATrackUserAdmin, 'get_queryset') as query:
            query.return_value.order_by.return_value = [first, second, accent]
            page = self.client.get(self.duplicates)
        self.assertContains(page, merge_url(first, second))
        self.assertNotContains(page, merge_url(first, accent))

    def test_blank_values_and_singletons_ignored(self):
        self.duplicate.email = ''
        self.duplicate.save()
        self.assertContains(self.client.get(self.duplicates), 'No duplicate accounts found.')

    def test_merged_duplicate_excluded_despite_shared_email(self):
        merge_users(self.keep, self.duplicate)
        self.assertContains(self.client.get(self.duplicates), 'No duplicate accounts found.')

    def test_inactive_account_can_only_be_source(self):
        self.duplicate.is_active = False
        self.duplicate.save()
        page = self.client.get(self.duplicates)
        self.assertContains(page, self.merge)
        self.assertNotContains(page, merge_url(self.duplicate, self.keep))
        self.assertNotContains(self.client.get(self.merge), 'Keep the other account instead')

    def test_get_previews_access_and_rename_without_writing(self):
        page = self.client.get(self.merge)
        self.assertContains(page, self.group.name)
        self.assertContains(page, f'jane.merged-{self.duplicate.pk}')
        self.assertContains(page, 'auth.User_groups.user')
        self.assert_unchanged()
        assert not LogEntry.objects.filter(object_id=str(self.keep.pk)).exists()

    def test_swap_link(self):
        self.assertContains(self.client.get(self.merge), merge_url(self.duplicate, self.keep))

    def test_post_merges_and_logs_on_kept_user(self):
        response = self.client.post(self.merge)
        assert response.url == reverse('admin:auth_user_change', args=[self.keep.pk])
        self.duplicate.refresh_from_db()
        assert not self.duplicate.is_active
        assert self.group in self.keep.groups.all()
        log = LogEntry.objects.get(user=self.admin, object_id=str(self.keep.pk), action_flag=CHANGE)
        assert log.get_edited_object() == self.keep
        assert self.duplicate.username in log.change_message

    def test_failed_log_rolls_back(self):
        with patch.object(QATrackUserAdmin, 'log_change', side_effect=RuntimeError), pytest.raises(RuntimeError):
            self.client.post(self.merge)
        self.assert_unchanged()

    def test_post_requires_csrf(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.admin)
        self.assertContains(client.get(self.merge), 'csrfmiddlewaretoken')
        assert client.post(self.merge).status_code == 403
        self.assert_unchanged()

    def test_cannot_merge_into_self(self):
        response = self.client.post(merge_url(self.duplicate, self.duplicate), follow=True)
        self.assertContains(response, 'into itself')
        self.assert_unchanged()

    def test_cannot_merge_away_operator(self):
        assert self.client.post(merge_url(self.keep, self.admin)).status_code == 403
        self.assertNotContains(self.client.get(merge_url(self.admin, self.keep)), 'Keep the other account instead')

    def test_cannot_merge_protected_account_in_either_direction(self):
        internal, _ = User.objects.get_or_create(username='QATrack+ Internal')
        for url in [merge_url(internal, self.duplicate), merge_url(self.keep, internal)]:
            assert self.client.get(url).status_code == self.client.post(url).status_code == 403
        self.assert_unchanged()

    def test_inactive_keeper_refused_after_preview(self):
        self.client.get(self.merge)
        User.objects.filter(pk=self.keep.pk).update(is_active=False)
        self.assertContains(self.client.post(self.merge, follow=True), 'account to keep is inactive')
        self.assert_unchanged()

    def test_second_post_refused(self):
        self.client.post(self.merge)
        self.assertContains(self.client.post(self.merge, follow=True), 'already been merged')
        assert LogEntry.objects.filter(user=self.admin, object_id=str(self.keep.pk)).count() == 1

    def test_missing_account(self):
        self.duplicate.delete()
        assert self.client.get(self.merge).status_code == 404

    def bulk_action(self, *selected):
        return self.client.post(
            self.changelist, {'action': 'merge_selected', '_selected_action': [user.pk for user in selected]}
        )

    def test_bulk_action_opens_preview(self):
        assert self.bulk_action(self.keep, self.duplicate).url == self.merge
        self.assert_unchanged()

    def test_bulk_action_requires_two(self):
        for selected in [(self.keep,), (self.keep, self.duplicate, self.staff)]:
            assert self.bulk_action(*selected).url == self.changelist
        self.assert_unchanged()

    def test_bulk_action_keeps_operator(self):
        self.client.force_login(User.objects.create_superuser('newadmin'))
        operator = User.objects.get(username='newadmin')
        assert self.bulk_action(self.keep, operator).url == merge_url(operator, self.keep)
