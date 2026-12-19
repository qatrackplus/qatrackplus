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


class TestADFSLibraryCallPath(TestCase):
    """The AD FS / Entra backend driven the way django-auth-adfs drives it.

    The library works out the user's groups first (``process_user_groups``, a
    *list* of names, from the token or from Microsoft Graph), then calls
    ``create_user(claims)`` and ``update_user_groups(user, groups)``. The tests
    above call ``update_user_groups`` with the claims *dict*, which the library
    never passes, so they could not see that group mapping never ran on a real
    sign-in. These go through ``process_access_token``, with only the
    token validation replaced.
    """

    def setUp(self):
        from django_auth_adfs.config import settings as adfs_settings
        adfs_settings.MIRROR_GROUPS = False
        self.physics = Group.objects.create(name="Physics")
        self.ad_map = models.ActiveDirectoryGroupMap.objects.create(ad_group="QA Physics AD")
        self.ad_map.groups.add(self.physics)
        self.backend = QATrackAdfsAuthCodeBackend()

    def claims(self, **over):
        c = {
            "winaccountname": "jdoe",
            "given_name": "Jane", "family_name": "Doe",
            "email": "jdoe@example.com",
            "group": ["QA Physics AD"],
        }
        c.update(over)
        return c

    def sign_in(self, claims):
        with mock.patch.object(self.backend, "validate_access_token", return_value=claims):
            return self.backend.process_access_token("an-access-token")

    def make_qualifier(self):
        self.ad_map.account_qualifier = True
        self.ad_map.save()

    def test_a_mapped_ad_group_reaches_the_user(self):
        user = self.sign_in(self.claims())
        assert list(user.groups.all()) == [self.physics]

    def test_a_single_group_sent_as_a_string_is_one_group(self):
        """AD FS sends a one-group claim as a string, not a one-item list."""
        user = self.sign_in(self.claims(group="QA Physics AD"))
        assert list(user.groups.all()) == [self.physics]

    def test_a_qualifying_group_sent_as_a_string_admits_the_user(self):
        """It used to become a set of its characters, so nobody qualified."""
        self.make_qualifier()
        user = self.sign_in(self.claims(group="QA Physics AD"))
        assert user.username == "jdoe"

    def test_no_groups_claim_with_qualifying_groups_is_refused_not_an_error(self):
        """A token with no groups claim used to raise KeyError, a server error."""
        self.make_qualifier()
        claims = self.claims()
        del claims["group"]
        with self.assertRaises(PermissionDenied):
            self.sign_in(claims)
        assert not User.objects.filter(username="jdoe").exists()

    def test_entra_groups_fetched_from_graph_qualify_and_map(self):
        """Entra leaves the groups out of a token for a user in many groups.

        The library then fetches them from Microsoft Graph. The qualifying
        check has to use those, not the token, which has no groups claim.
        """
        from django_auth_adfs.config import settings as adfs_settings
        self.make_qualifier()
        claims = self.claims(_claim_names={"group": "src1"})
        del claims["group"]
        with mock.patch.object(adfs_settings, "TENANT_ID", "an-entra-tenant"), \
                mock.patch.object(self.backend, "get_obo_access_token", return_value="obo"), \
                mock.patch.object(
                    self.backend, "get_group_memberships_from_ms_graph", return_value=["QA Physics AD"],
                ):
            user = self.sign_in(claims)
        assert user.username == "jdoe"
        assert list(user.groups.all()) == [self.physics]
