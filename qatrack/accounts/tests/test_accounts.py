from unittest import mock

import pytest
from django.contrib.auth.models import Group, User
from django.core.exceptions import PermissionDenied
from django.test import TestCase
from django.test.utils import override_settings
from django_auth_adfs.backend import AdfsAuthCodeBackend

from qatrack.accounts import models
from qatrack.accounts.admin import AdminFilter
from qatrack.accounts.backends import ActiveDirectoryGroupMembershipSSLBackend as ADBack
from qatrack.accounts.backends import (
    QATrackAccountBackend,
    QATrackAdfsAuthCodeBackend,
    WindowsIntegratedAuthenticationBackend,
    differs_only_in_case,
    find_existing_user,
)
from qatrack.qa.tests import utils


class TestCleanUsername:

    def test_no_clean(self):
        ldap = pytest.importorskip("ldap")  # noqa:F841,F811
        backend = ADBack()
        assert backend.clean_username("foo") == "foo"

    @override_settings(AD_CLEAN_USERNAME=lambda x: x.lower())
    def test_clean(self):
        ldap = pytest.importorskip("ldap")  # noqa:F841,F811
        backend = ADBack()
        assert backend.clean_username("Foo") == "foo"

    @override_settings(AD_CLEAN_USERNAME=None, AD_CLEAN_USERNAME_STRING="Foo/")
    def test_replace(self):
        ldap = pytest.importorskip("ldap")  # noqa:F841,F811
        backend = ADBack()
        assert backend.clean_username("Foo/bar") == "bar"

    @override_settings(ACCOUNTS_CLEAN_USERNAME=lambda u: u.lower())
    def test_accounts_clean(self):
        backend = QATrackAccountBackend()
        assert backend.clean_username("UserName") == "username"


class TestExistingUserIsReused(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('jsmith')
        self.windows = WindowsIntegratedAuthenticationBackend()
        self.adfs = QATrackAdfsAuthCodeBackend()
        with mock.patch('qatrack.accounts.backends.ldap', create=True):
            self.ad = ADBack()
        self.attrs = dict(email='', first_name='', last_name='', member_of=[])

    def test_ad_reuses_account_and_updates_attributes(self):
        self.attrs['email'] = 'jsmith@example.org'
        assert self.ad.get_or_create_user('JSmith', self.attrs) == self.user
        self.user.refresh_from_db()
        assert self.user.username == 'jsmith'
        assert self.user.email == self.attrs['email']

    def test_windows_reuses_account_without_configuring(self):
        with mock.patch.object(self.windows, 'configure_user') as configure:
            assert self.windows.authenticate(None, username='JSmith') == self.user
            configure.assert_not_called()

    def test_windows_without_creation(self):
        self.windows.create_unknown_user = False
        assert self.windows.authenticate(None, username='JSmith') == self.user
        assert self.windows.authenticate(None, username='unknown') is None

    def test_adfs_matches_after_cleaning_with_creation_disabled(self):
        from django_auth_adfs.config import settings as adfs_settings

        with mock.patch.object(adfs_settings, 'CREATE_NEW_USERS', False), override_settings(CLEAN_USERNAME_STRING='HQ/'):
            claims = {'winaccountname': 'HQ/JSmith'}
            assert self.adfs.create_user(claims) == self.user
            assert claims['winaccountname'] == 'jsmith'

    def test_exact_match_wins_even_when_seen_last(self):
        other = User(username='JSmith')
        with mock.patch.object(User.objects, 'filter', return_value=[other, self.user]):
            assert find_existing_user('jsmith', self.ad.logger) == self.user

    def test_ambiguous_login_warns_and_creates(self):
        if User.objects.filter(username='JSMITH').exists():
            pytest.skip('Username uniqueness prevents case variants on this database.')
        User.objects.create_user('JSMITH')
        with mock.patch.object(self.ad.logger, 'warning') as warning:
            user = self.ad.get_or_create_user('JSmith', self.attrs)
        warning.assert_called_once()
        assert User.objects.get(username='JSmith') == user
        assert User.objects.filter(username__iexact='jsmith').count() == 3

    def test_unknown_account_is_created(self):
        user = self.ad.get_or_create_user('newuser', self.attrs)
        assert User.objects.get(username='newuser') == user
        assert not user.has_usable_password()

    def test_database_case_folding_is_checked_in_python(self):
        admin = User(username='admin')
        with mock.patch.object(User.objects, 'filter', return_value=[admin]) as query:
            assert find_existing_user('admın', self.ad.logger) is None
            query.assert_called_once_with(username__iexact='admın')

    def test_only_letter_case_is_ignored(self):
        assert differs_only_in_case('Élodie', 'élodie')
        assert not differs_only_in_case('Élodie', 'Elodie')
        assert not differs_only_in_case('admın', 'admin')
        assert not differs_only_in_case('strasse', 'straße')

    def test_exact_fallback_cannot_bypass_python_check(self):
        admin = User(username='admin')
        with mock.patch.object(User.objects, 'get_or_create', return_value=(admin, False)):
            assert self.windows.authenticate(None, username='admın') is None
        with mock.patch.object(AdfsAuthCodeBackend, 'create_user', return_value=admin), pytest.raises(PermissionDenied):
            self.adfs.create_user({'winaccountname': 'admın'})


class TestAdminFilter(TestCase):

    def test_lookups(self):
        assert AdminFilter.lookups(None, None, None) == (('yes', 'Yes'), ('no', 'No'))

    # Each test asks about the pair it creates, so other accounts in the table (the superuser
    # `make test-integration` provisions, for one) can't change the answer.
    OWN_USERS = ["admin-filter-admin", "admin-filter-regular"]

    def create_the_pair(self):
        # Staff but not superuser, so a filter on is_superuser instead of is_staff fails.
        utils.create_user(uname=self.OWN_USERS[0], is_staff=True, is_superuser=False)
        utils.create_user(uname=self.OWN_USERS[1], is_staff=False, is_superuser=False)
        return User.objects.filter(username__in=self.OWN_USERS)

    def test_queryset_yes(self):
        own = self.create_the_pair()
        af = AdminFilter(None, [], None, None)
        af.value = lambda: 'yes'

        assert list(af.queryset(None, own).values_list('username', flat=True)) == [self.OWN_USERS[0]]

    def test_queryset_no(self):
        own = self.create_the_pair()
        af = AdminFilter(None, [], None, None)
        af.value = lambda: 'no'

        assert list(af.queryset(None, own).values_list('username', flat=True)) == [self.OWN_USERS[1]]

    def test_the_filter_narrows_the_queryset_it_is_given(self):
        """An account outside the queryset handed to the filter never appears in its answer.

        That catches a filter that queries `User.objects` instead of using its queryset. It
        doesn't stop the tests above going back to counting the whole table; their own scoped
        assertions are what do that.
        """
        utils.create_user(uname="provisioned-superuser", is_staff=True, is_superuser=True)
        own = self.create_the_pair()
        af = AdminFilter(None, [], None, None)

        af.value = lambda: 'yes'
        assert list(af.queryset(None, own).values_list('username', flat=True)) == [self.OWN_USERS[0]]
        af.value = lambda: 'no'
        assert list(af.queryset(None, own).values_list('username', flat=True)) == [self.OWN_USERS[1]]


class TestADFSBackend(TestCase):

    def setUp(self):
        self.user = User.objects.create_user("user")
        self.group1 = Group.objects.create(name="group1")
        self.group2 = Group.objects.create(name="group2")
        from django_auth_adfs.config import settings as adfs_settings
        adfs_settings.MIRROR_GROUPS = False

    def test_update_user_groups(self):

        be = QATrackAdfsAuthCodeBackend()
        claims = {'group': [self.group1.name, self.group2.name]}

        be.update_user_groups(self.user, claims)
        assert list(sorted(self.user.groups.values_list("pk", flat=True))) == list(
            sorted([self.group1.pk, self.group2.pk]),
        )

    def test_update_user_groups_with_mirror(self):

        claims = {'group': ['mirrored', self.group1.name, self.group2.name]}

        be = QATrackAdfsAuthCodeBackend()
        from django_auth_adfs.config import settings as adfs_settings
        adfs_settings.MIRROR_GROUPS = True
        be.update_user_groups(self.user, claims)
        g = Group.objects.get(name="mirrored")
        assert sorted(self.user.groups.values_list("pk", flat=True)) == sorted([self.group1.pk, self.group2.pk, g.pk])

    def test_update_user_groups_extra_no_mirror(self):

        be = QATrackAdfsAuthCodeBackend()
        claims = {'group': [self.group1.name, self.group2.name, 'donotcreate']}
        be.update_user_groups(self.user, claims)
        assert sorted(self.user.groups.values_list("pk", flat=True)) == sorted([self.group1.pk, self.group2.pk])

    def test_update_user_groups_existing_group(self):

        self.user.groups.add(self.group1)
        be = QATrackAdfsAuthCodeBackend()
        claims = {'group': [self.group2.name]}
        be.update_user_groups(self.user, claims)
        assert list(self.user.groups.order_by("name")) == [self.group1, self.group2]

    def test_update_with_map(self):

        claims = {'group': ['ad group 1']}
        m1 = models.ActiveDirectoryGroupMap.objects.create(ad_group='ad group 1')
        m1.groups.add(self.group1)
        m1.groups.add(self.group2)
        be = QATrackAdfsAuthCodeBackend()
        be.update_user_groups(self.user, claims)
        expected = list(sorted([self.group1.pk, self.group2.pk]))
        assert list(sorted(self.user.groups.values_list("pk", flat=True))) == expected

    def test_update_with_default_map(self):

        claims = {'group': ['ad group 1']}
        m1 = models.ActiveDirectoryGroupMap.objects.create(ad_group='ad group 1')
        m1.groups.add(self.group1)

        models.DefaultGroup.objects.create(group=self.group2)

        be = QATrackAdfsAuthCodeBackend()
        be.update_user_groups(self.user, claims)
        expected = list(sorted([self.group1.pk, self.group2.pk]))
        assert list(sorted(self.user.groups.values_list("pk", flat=True))) == expected


class TestADFSCreateUser(TestCase):

    def setUp(self):
        from django_auth_adfs.config import settings as adfs_settings
        adfs_settings.MIRROR_GROUPS = False
        self.backend = QATrackAdfsAuthCodeBackend()

    def claims(self, **over):
        c = {
            "winaccountname": "jdoe",
            "given_name": "Jane", "family_name": "Doe",
            "email": "jdoe@example.com",
            "group": ["Physicists"],
        }
        c.update(over)
        return c

    def test_no_qualifying_groups_lets_anyone_in(self):
        # No account_qualifier groups defined -> gate is skipped
        user = self.backend.create_user(self.claims())
        assert user.username == "jdoe"

    def test_qualifying_group_match_allowed(self):
        models.ActiveDirectoryGroupMap.objects.create(
            ad_group="Physicists", account_qualifier=True,
        )
        user = self.backend.create_user(self.claims(group=["Physicists"]))
        assert user.username == "jdoe"

    def test_qualifying_group_mismatch_denied(self):
        models.ActiveDirectoryGroupMap.objects.create(
            ad_group="Admins", account_qualifier=True,
        )
        with self.assertRaises(PermissionDenied):
            self.backend.create_user(self.claims(group=["Physicists"]))

    @override_settings(ACCOUNTS_CLEAN_USERNAME=lambda u: u.lower())
    def test_username_cleaned_on_create(self):
        user = self.backend.create_user(self.claims(winaccountname="JDoe"))
        assert user.username == "jdoe"

    def test_claim_mapping_populates_user_attributes(self):
        # CLAIM_MAPPING (first_name/last_name/email) is applied by the parent
        user = self.backend.create_user(self.claims())
        self.backend.update_user_attributes(user, self.claims())
        assert user.first_name == "Jane"
        assert user.last_name == "Doe"
        assert user.email == "jdoe@example.com"

    def test_authenticate_returns_none_on_permission_denied(self):
        # QATrack+ overrides authenticate to swallow PermissionDenied -> None
        with mock.patch.object(AdfsAuthCodeBackend, "authenticate", side_effect=PermissionDenied):
            assert self.backend.authenticate(authorization_code="x") is None
