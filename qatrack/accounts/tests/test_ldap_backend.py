"""The Active Directory and Windows Integrated Authentication sign-in fixes, driven against a stand-in directory.

See ``ldap_fake.py`` for what the stand-in does and does not prove.
"""

import pytest

# python-ldap comes with the `ldap` and `mssql` extras, so these skip without it.
ldap = pytest.importorskip("ldap")

from django.conf import settings as django_settings  # noqa: E402
from django.contrib.auth.models import User  # noqa: E402
from django.test import TestCase  # noqa: E402
from django.test.utils import override_settings  # noqa: E402

from qatrack.accounts import backends  # noqa: E402
from qatrack.accounts.backends import (  # noqa: E402
    ActiveDirectoryGroupMembershipSSLBackend as ADBackend,
)
from qatrack.accounts.tests.ldap_fake import FakeDirectory, FakeUser  # noqa: E402


@override_settings(
    AD_NT4_DOMAIN="EXAMPLE",
    AD_SEARCH_DN="DC=example,DC=com",
    AD_LDAP_URL="ldap://ad.example.com:389",
    AD_CLEAN_USERNAME=None,
    AD_CLEAN_USERNAME_STRING="",
    CLEAN_USERNAME_STRING="",
    AD_CERT_FILE="",
    AD_MIRROR_GROUPS=False,
)
class ADTestCase(TestCase):
    """Shared fixtures and the one-attempt helper.

    The settings above are pinned rather than inherited because the shipped
    defaults are all empty strings - with AD_NT4_DOMAIN unset the bind DN comes
    out as "jdoe@", which proves nothing about what a configured site sends.
    """

    def setUp(self):
        self.jdoe = FakeUser(
            "jdoe",
            "s3cret",
            email="jdoe@example.com",
            surname="Doe",
            given_name="Jane",
            groups=["Physics"],
        )

    def attempt(self, username, password, users=None, **directory_kwargs):
        """One sign-in attempt. Returns ``(user_or_None, directory)``.

        The backend is constructed *inside* the patch, because its ``__init__``
        is where ``ldap.set_option`` is called - that is the only place
        AD_CERT_FILE is read, so a backend built outside the patch would make
        that setting untestable.
        """
        directory = FakeDirectory(
            users if users is not None else [self.jdoe],
            # The lazy settings object, so each FakeUser attribute lookup reads
            # whatever override_settings has in force at that moment.
            settings=django_settings,
            **directory_kwargs,
        )
        with directory.patch():
            backend = ADBackend()
            user = backend.authenticate(None, username=username, password=password)
        return user, directory


class TestADSessionUser(TestCase):
    """``get_user`` is what keeps a session signed in on every later request."""

    def test_an_active_user_keeps_their_session(self):
        user = User.objects.create(username="jdoe")
        assert backends.ActiveDirectoryGroupMembershipSSLBackend().get_user(user.pk) == user

    def test_a_deactivated_user_loses_their_session(self):
        user = User.objects.create(username="jdoe", is_active=False)
        assert backends.ActiveDirectoryGroupMembershipSSLBackend().get_user(user.pk) is None

    @override_settings(AUTHENTICATION_BACKENDS=["qatrack.accounts.backends.ActiveDirectoryGroupMembershipSSLBackend"])
    def test_deactivating_a_signed_in_user_signs_them_out(self):
        user = User.objects.create(username="jdoe")
        self.client.force_login(user, backend="qatrack.accounts.backends.ActiveDirectoryGroupMembershipSSLBackend")
        User.objects.filter(pk=user.pk).update(is_active=False)

        response = self.client.get("/")

        assert not response.wsgi_request.user.is_authenticated, "a deactivated AD user stayed signed in"


class TestSearchFilterEscaping(ADTestCase):

    def test_filter_characters_in_the_username_are_escaped_in_the_search(self):
        """The username is escaped, so it cannot change the filter.

        ``*`` unescaped is a wildcard: the search would match other accounts.
        The bind succeeds here, so the search is the one that is reached.
        """
        star = FakeUser("j*", "s3cret")
        _, directory = self.attempt("j*", "s3cret", users=[star])
        assert directory.connection.searches[0][2] == r"sAMAccountName=j\2a"


@override_settings(
    AD_NT4_DOMAIN="EXAMPLE",
    AD_SEARCH_DN="DC=example,DC=com",
    AD_LDAP_URL="ldap://ad.example.com:389",
    AD_LDAP_USER="qatrack-service",
    AD_LDAP_PW="service-account-value",
    AD_CERT_FILE="",
    AD_CLEAN_USERNAME=None,
    AD_CLEAN_USERNAME_STRING="",
    CLEAN_USERNAME_STRING="",
    AUTHENTICATION_BACKENDS=["qatrack.accounts.backends.WindowsIntegratedAuthenticationBackend"],
)
class TestWindowsIntegratedAuthentication(TestCase):
    """The backend that does not authenticate anybody.

    IIS with Windows Integrated Authentication has already established who the
    person is and hands QATrack+ the username. This backend trusts it - there
    is no password, and no bind on the user's behalf. What it uses LDAP for is
    a *lookup*: a service account binds to fetch the new user's name and email.

    The fake implements ``bind_s`` for it as well as ``simple_bind_s``.
    """

    SERVICE = "qatrack-service"

    def setUp(self):
        self.jdoe = FakeUser(
            "jdoe", "irrelevant",
            email="jdoe@example.com", surname="Doe", given_name="Jane",
            groups=["Physics"],
        )
        # The service account exists in the directory and is what binds.
        self.service = FakeUser(self.SERVICE, "service-account-value")

    def attempt(self, username, users=None, **directory_kwargs):
        directory = FakeDirectory(
            users if users is not None else [self.jdoe, self.service],
            settings=django_settings,
            **directory_kwargs,
        )
        with directory.patch():
            backend = backends.WindowsIntegratedAuthenticationBackend()
            user = backend.authenticate(None, username=username)
        return user, directory

    # --- the happy path -----------------------------------------------------

    def test_a_trusted_username_creates_an_account_with_its_directory_profile(self):
        user, _ = self.attempt("jdoe")

        assert user is not None, "a username the web server vouched for was refused"
        assert user.username == "jdoe"
        assert user.email == "jdoe@example.com"
        assert user.first_name == "Jane"
        assert user.last_name == "Doe"

    def test_the_service_account_connection_is_unbound(self):
        _, directory = self.attempt("jdoe")
        assert directory.connection.unbound, "the lookup left the service-account connection open"

    def test_the_profile_is_text_not_bytes(self):
        """LDAP returns bytes; undecoded, Django saves the text "b'jdoe@...'"."""
        user, _ = self.attempt("jdoe")
        for field in ("email", "first_name", "last_name"):
            value = getattr(user, field)
            assert isinstance(value, str), "%s is %r" % (field, value)
            assert not value.startswith("b'"), "%s kept its bytes repr: %r" % (field, value)

    def test_the_new_account_is_unprivileged_and_has_no_local_password(self):
        """A trusted-header backend must not mint a usable password."""
        user, _ = self.attempt("jdoe")
        assert not user.is_staff and not user.is_superuser
        assert not user.has_usable_password()

    def test_the_lookup_binds_as_the_service_account_not_as_the_user(self):
        """The whole point: nobody supplied the user's password.

        If this ever bound as the person signing in it would need a credential
        it does not have, and the bind would fail for every user.
        """
        _, directory = self.attempt("jdoe")
        bound_as = [who for who, _cred in directory.connection.binds]
        assert bound_as == ["%s@EXAMPLE" % self.SERVICE], bound_as

    def test_the_search_is_for_the_supplied_username(self):
        _, directory = self.attempt("jdoe")
        base, _scope, filterstr, _attrs = directory.connection.searches[0]
        assert base == "DC=example,DC=com"
        assert filterstr == "%s=jdoe" % django_settings.AD_LU_ACCOUNT_NAME

    def test_filter_characters_in_the_username_are_escaped_in_the_search(self):
        """The web server's username is escaped before it reaches the filter."""
        _, directory = self.attempt("j*)(cn=*")
        _base, _scope, filterstr, _attrs = directory.connection.searches[0]
        assert filterstr == r"%s=j\2a\29\28cn=\2a" % django_settings.AD_LU_ACCOUNT_NAME

    def test_a_directory_user_with_no_mail_or_names_gets_an_account(self):
        """A real directory leaves out attributes a user does not have.

        Service accounts and users without a mailbox are the usual cases. A
        missing attribute used to be stored as None, and the save raised a
        NOT NULL error: a server error, and an account with no profile.
        """
        bare = FakeUser("svc-scanner", "irrelevant", email=None, surname=None, given_name=None)
        user, _ = self.attempt("svc-scanner", users=[bare, self.service])

        assert user is not None, "a directory user with no mail was refused"
        assert (user.email, user.first_name, user.last_name) == ("", "", "")

    # --- an existing account does not touch the directory -------------------

    def test_an_existing_account_is_returned_without_a_directory_lookup(self):
        """`configure_user` runs only on creation, so a returning user is cheap."""
        User.objects.create(username="jdoe")
        user, directory = self.attempt("jdoe")

        assert user is not None and user.username == "jdoe"
        assert directory.initialize_calls == [], (
            "the directory was consulted for a user who already existed"
        )

    # --- what happens when the lookup fails, asserted as found --------------

    def test_a_failed_lookup_refuses_the_first_sign_in_but_leaves_the_account(self):
        """Asserted as found, not as it ought to be.

        `configure_user` wraps everything in `except Exception: return None`,
        and `authenticate` does `user = self.configure_user(user)`. So when the
        directory cannot be reached the *first* sign-in returns None - the
        person is refused - even though `get_or_create` has already committed
        the row.

        The practical shape, which an administrator meets as "it failed once
        and then worked": refused now, admitted next time, with no name and no
        email. Changing that is a decision about existing sites; this test is
        here so the decision is visible rather than discovered.
        """
        user, _ = self.attempt("jdoe", server_down=True)

        assert user is None, "a failed directory lookup still signed the user in"
        assert User.objects.filter(username="jdoe").exists(), (
            "the row get_or_create committed is gone - this test's premise has changed"
        )

    def test_the_second_attempt_succeeds_with_an_empty_profile(self):
        """The other half of the behaviour above."""
        self.attempt("jdoe", server_down=True)
        user, directory = self.attempt("jdoe", server_down=True)

        assert user is not None, "the account created by the refused attempt is unusable"
        assert user.email == "" and user.first_name == "" and user.last_name == ""
        assert directory.initialize_calls == [], "it looked the user up again"

    def test_a_missing_service_account_is_the_same_shape(self):
        """A wrong AD_LDAP_USER or AD_LDAP_PW fails the bind, not the search."""
        user, directory = self.attempt("jdoe", users=[self.jdoe])

        assert user is None
        assert directory.connection.binds, "the bind was never attempted"
        assert directory.connection.searches == [], "it searched after a failed bind"

    # --- the trivial guards -------------------------------------------------

    def test_no_username_is_refused_without_touching_the_directory(self):
        for empty in (None, ""):
            with self.subTest(username=empty):
                user, directory = self.attempt(empty)
                assert user is None
                assert directory.initialize_calls == []
                assert not User.objects.filter(username__in=(empty, "")).exists()

    @override_settings(AD_CLEAN_USERNAME_STRING="EXAMPLE\\")
    def test_the_username_is_cleaned_before_it_becomes_an_account(self):
        """IIS hands over DOMAIN\\user; the account should not be called that."""
        user, directory = self.attempt("EXAMPLE\\jdoe")

        assert user is not None and user.username == "jdoe", (
            "the domain prefix reached the Django username"
        )
        _base, _scope, filterstr, _attrs = directory.connection.searches[0]
        assert filterstr.endswith("=jdoe"), "the directory was searched for the uncleaned name"
