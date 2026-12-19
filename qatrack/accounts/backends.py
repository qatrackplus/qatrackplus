try:
    import ldap
    import ldap.filter
except ImportError:
    pass

import logging

from django.conf import settings
from django.contrib.auth.backends import ModelBackend
from django.contrib.auth.models import Group, User
from django.core.exceptions import PermissionDenied
from django_auth_adfs.backend import AdfsAuthCodeBackend

from qatrack.accounts.models import ActiveDirectoryGroupMap, DefaultGroup


class QATrackAccountBackend(ModelBackend):

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.logger = logging.getLogger('auth.QATrackAccountBackend')

    def authenticate(self, request, username=None, password=None):
        self.logger.info("Attempting to authenticate %s" % username)
        username = self.clean_username(username)
        self.logger.info("Cleaned username: %s" % username)

        user = super().authenticate(request, username=username, password=password)
        if user:
            self.logger.info("Successfully authenticated user: %s" % username)
            self.update_user_groups(user)
        else:
            self.logger.info("Authentication failed for user: %s" % username)

        return user

    def clean_username(self, username):
        """
        Performs any cleaning on the "username" prior to using it to get or
        create the user object.  Returns the cleaned username.

        By default, returns the username unchanged.
        """
        if settings.ACCOUNTS_CLEAN_USERNAME and callable(settings.ACCOUNTS_CLEAN_USERNAME):
            return settings.ACCOUNTS_CLEAN_USERNAME(username)
        return username.replace(settings.CLEAN_USERNAME_STRING, "")

    def update_user_groups(self, user):
        existing_user_groups = list(user.groups.all())
        default_groups = [dg.group for dg in DefaultGroup.objects.select_related("group")]
        for qat_group in default_groups:
            if qat_group not in existing_user_groups:
                self.logger.debug(f"User added to group '{qat_group.name}'")
                user.groups.add(qat_group)


# stripped down version of http://djangosnippets.org/snippets/901/
class ActiveDirectoryGroupMembershipSSLBackend:

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.logger = logging.getLogger('auth.ActiveDirectoryGroupMembershipSSLBackend')

        ldap.set_option(ldap.OPT_REFERRALS, 0)  # DO NOT TURN THIS OFF OR SEARCH WON'T WORK!
        if settings.AD_CERT_FILE:
            self.logger.debug("Setting TLS CERTFILE %s." % settings.AD_CERT_FILE)
            ldap.set_option(ldap.OPT_X_TLS_CACERTFILE, settings.AD_CERT_FILE)

    def authenticate(self, request, username=None, password=None):

        self.logger.info("Attempting to authenticate %s" % username)
        username = self.clean_username(username)
        self.logger.info("Cleaned username: %s" % username)

        try:
            if len(password) == 0:
                self.logger.info("Failed to authenticate user. No password provided.")
                return None

            self.logger.debug("Initializing with ldap url=%s" % settings.AD_LDAP_URL)
            l = ldap.initialize(settings.AD_LDAP_URL)
            l.set_option(ldap.OPT_PROTOCOL_VERSION, 3)

            binddn = "%s@%s" % (username, settings.AD_NT4_DOMAIN)
            self.logger.debug("Binding with binddn=%s" % binddn)
            l.simple_bind_s(binddn, password)

            user_attrs = self.get_user_attrs(l, username)
            qualified_groups = ActiveDirectoryGroupMap.qualified_ad_group_names()
            if qualified_groups:
                if len(set(qualified_groups) & set(user_attrs['member_of'])) == 0:
                    self.logger.info((
                        "successfully authenticated: %s but they don't belong to a qualified group. "
                        "Qualified Groups: %s AD member_of: %s"
                    ) % (username, ', '.join(qualified_groups), ', '.join(user_attrs['member_of'])))
                    return None

            self.logger.debug("successfully authenticated: %s" % username)

            return self.get_or_create_user(username, user_attrs)

        except ldap.INVALID_CREDENTIALS:
            self.logger.info("Invalid username or password for user: %s" % username)
            return None
        except ldap.SERVER_DOWN:
            self.logger.exception("Unable to contact LDAP server")
        except Exception:
            self.logger.exception("Exception occurred while trying to authenticate %s" % username)
            return None
        finally:
            try:
                l.unbind_s()
            except Exception:
                pass

    def get_user_attrs(self, con, username):

        self.logger.debug("Searching active directory for user attributes with search DN: %s" % settings.AD_SEARCH_DN)

        result = con.search_ext_s(
            settings.AD_SEARCH_DN,
            ldap.SCOPE_SUBTREE,
            "%s=%s" % (settings.AD_LU_ACCOUNT_NAME, ldap.filter.escape_filter_chars(username)),
            settings.AD_SEARCH_FIELDS,
        )[0][1]

        email = result.get(settings.AD_LU_MAIL, [""])[0]
        last_name = result.get(settings.AD_LU_SURNAME, [""])[0]
        first_name = result.get(settings.AD_LU_GIVEN_NAME, [""])[0]
        email = email.decode('utf-8') if isinstance(email, bytes) else email
        last_name = last_name.decode('utf-8') if isinstance(last_name, bytes) else last_name
        first_name = first_name.decode('utf-8') if isinstance(first_name, bytes) else first_name
        attrs = {
            'email': email,
            'last_name': last_name,
            'first_name': first_name,
        }

        memberships = set()

        for member_of in result.get(settings.AD_LU_MEMBER_OF, [""]):
            if isinstance(member_of, bytes):
                member_of = member_of.decode()
            # member of comes in format like CN=TestGroup,CN=Users,DC=foo,DC=example,DC=com
            for m in member_of.split(","):
                if "cn=" not in m.lower():
                    continue
                memberships.add(m.split("=")[1])

        attrs['member_of'] = memberships

        return attrs

    def get_or_create_user(self, username, user_attrs):

        try:
            self.logger.debug("Looking for existing user with username: %s" % username)
            user = User.objects.get(username=username)
            self.logger.debug("Found existing user with username: %s" % username)
        except User.DoesNotExist:
            self.logger.debug("No existing user with username: %s" % username)
            user = User(username=username, is_staff=False, is_superuser=False)
            user.set_unusable_password()
            try:
                user.save()
                self.logger.info("Created user with username: %s" % username)
            except Exception:
                self.logger.info("Creation of user failed")
                return None

        self.update_user_attributes(user, user_attrs)

        return user

    def update_user_attributes(self, user, user_attrs):

        self.logger.info("Updating user info for %s" % user.username)

        # get personal info
        user.email = user_attrs['email'] or user.email
        user.last_name = user_attrs['last_name'] or user.last_name
        user.first_name = user_attrs['first_name'] or user.first_name

        ad_groups = user_attrs['member_of']

        existing_user_groups = list(user.groups.all())

        default_groups = [dg.group for dg in DefaultGroup.objects.select_related("group")]
        for qat_group in default_groups:
            if qat_group not in existing_user_groups:
                self.logger.debug(f"User added to group '{qat_group.name}'")
                user.groups.add(qat_group)

        ad_group_map = ActiveDirectoryGroupMap.group_map()
        for ad_group_name in ad_groups:

            qatrack_groups = ad_group_map.get(ad_group_name, [])

            try:
                if settings.AD_MIRROR_GROUPS and ad_group_name:
                    group, _ = Group.objects.get_or_create(name=ad_group_name)
                    self.logger.debug(f"Created group '{ad_group_name}'")
                else:
                    group = Group.objects.get(name=ad_group_name)

                qatrack_groups.append(group)
            except Group.DoesNotExist:
                pass

            for qat_group in qatrack_groups:
                if qat_group not in existing_user_groups:
                    self.logger.debug(f"User added to group '{qat_group.name}'")
                    user.groups.add(qat_group)

        user.save()

    def get_user(self, user_id):
        try:
            user = User.objects.get(pk=user_id)
        except User.DoesNotExist:
            return None
        # As ModelBackend does: deactivating an account ends its existing sessions.
        return user if user.is_active else None

    def clean_username(self, username):
        """
        Performs any cleaning on the "username" prior to using it to get or
        create the user object.  Returns the cleaned username.

        By default, returns the username unchanged.
        """
        if settings.AD_CLEAN_USERNAME and callable(settings.AD_CLEAN_USERNAME):
            return settings.AD_CLEAN_USERNAME(username)
        return username.replace(settings.CLEAN_USERNAME_STRING, "").replace(settings.AD_CLEAN_USERNAME_STRING, "")


def _decoded(value):
    """python-ldap returns bytes; anything else, `None` included, passes through."""
    if isinstance(value, bytes):
        return value.decode('utf-8', errors='replace')
    return value


class WindowsIntegratedAuthenticationBackend(ModelBackend):

    # Create a User object if not already in the database?
    create_unknown_user = True

    def authenticate(self, request, username=None):
        """
        The username passed is considered trusted.  This
        method simply returns the ``User`` object with the given username,
        creating a new ``User`` object if ``create_unknown_user`` is ``True``.

        Returns None if ``create_unknown_user`` is ``False`` and a ``User``
        object with the given username is not found in the database.
        """
        if not username:
            return
        username = self.clean_username(username)

        # Note that this could be accomplished in one try-except clause, but
        # instead we use get_or_create when creating unknown users since it has
        # built-in safeguards for multiple threads.
        if self.create_unknown_user:
            user, created = User.objects.get_or_create(username=username)
            if created:
                user = self.configure_user(user)
        else:
            try:
                user = User.objects.get(username=username)
            except User.DoesNotExist:
                pass
        return user

    def clean_username(self, username):
        """
        Performs any cleaning on the "username" prior to using it to get or
        create the user object.  Returns the cleaned username.

        By default, returns the username unchanged.
        """
        if settings.AD_CLEAN_USERNAME and callable(settings.AD_CLEAN_USERNAME):
            return settings.AD_CLEAN_USERNAME(username)
        return username.replace(settings.CLEAN_USERNAME_STRING, "").replace(settings.AD_CLEAN_USERNAME_STRING, "")

    def configure_user(self, user):
        """
        Configures a user after creation and returns the updated user.

        By default, returns the user unmodified.
        """
        try:
            ldap.set_option(ldap.OPT_REFERRALS, 0)  # DO NOT TURN THIS OFF OR SEARCH WON'T WORK!

            # initialize
            l = ldap.initialize(settings.AD_LDAP_URL)

            # bind
            binddn = "%s@%s" % (settings.AD_LDAP_USER, settings.AD_NT4_DOMAIN)
            l.bind_s(binddn, settings.AD_LDAP_PW)

            # search
            result = l.search_ext_s(
                settings.AD_SEARCH_DN,
                ldap.SCOPE_SUBTREE,
                "%s=%s" % (settings.AD_LU_ACCOUNT_NAME, ldap.filter.escape_filter_chars(user.username)),
                settings.AD_SEARCH_FIELDS,
            )[0][1]
            l.unbind_s()

            # get personal info (decoded, or Django saves the text "b'...'"). A
            # directory leaves out an attribute the user does not have, and these
            # columns are NOT NULL, so a missing one is stored as "".
            user.email = _decoded(result.get(settings.AD_LU_MAIL, [b""])[0])
            user.last_name = _decoded(result.get(settings.AD_LU_SURNAME, [b""])[0])
            user.first_name = _decoded(result.get(settings.AD_LU_GIVEN_NAME, [b""])[0])

        except Exception:
            return None

        user.is_staff = False
        user.is_superuser = False
        user.set_unusable_password()

        user.save()
        return user


def _adfs_group_names(groups):
    """A list of AD FS / Entra group names.

    django-auth-adfs passes a list. A claims dict (older callers, and the
    unit tests) is read for ``GROUPS_CLAIM``. One group sent as a string is
    one group, not a set of its letters.
    """
    from django_auth_adfs.config import settings as adfs_settings

    if isinstance(groups, dict):
        groups = groups.get(adfs_settings.GROUPS_CLAIM, [])
    if groups is None:
        return []
    if isinstance(groups, str):
        return [groups]
    return list(groups)


class QATrackAdfsAuthCodeBackend(AdfsAuthCodeBackend):
    """Note https://github.com/jobec/django-auth-adfs/issues/31#issuecomment-384034365
    was extremely helpful in getting an Windows Server 2016 ADFS test server set up!"""

    def authenticate(self, request=None, authorization_code=None, **kwargs):
        try:
            return super().authenticate(request=request, authorization_code=authorization_code, **kwargs)
        except PermissionDenied:
            return None

    def create_user(self, claims):

        from django_auth_adfs.backend import logger
        from django_auth_adfs.config import settings as adfs_settings

        username = claims[adfs_settings.USERNAME_CLAIM]

        qualified_groups = ActiveDirectoryGroupMap.qualified_ad_group_names()
        if qualified_groups and adfs_settings.GROUPS_CLAIM:
            # The groups the library worked out just before calling us (see
            # process_user_groups), else the token's own claim.
            claim_groups = self.__dict__.pop('_claim_groups', None)
            if claim_groups is None:
                claim_groups = _adfs_group_names(claims)
            if len(set(qualified_groups) & set(claim_groups)) == 0:
                logger.info(
                    "successfully authenticated: %s but they don't belong to a qualifying group (%s)" %
                    (username, ', '.join(qualified_groups))
                )
                raise PermissionDenied

        username = self.clean_username(username)
        claims[adfs_settings.USERNAME_CLAIM] = username

        return super().create_user(claims)

    def clean_username(self, username):
        """
        Performs any cleaning on the "username" prior to using it to get or
        create the user object.  Returns the cleaned username.

        By default, returns the username unchanged.
        """
        if settings.ACCOUNTS_CLEAN_USERNAME and callable(settings.ACCOUNTS_CLEAN_USERNAME):
            return settings.ACCOUNTS_CLEAN_USERNAME(username)
        return username.replace(settings.CLEAN_USERNAME_STRING, "")

    def process_user_groups(self, claims, access_token):
        """Keep the groups the library worked out, so ``create_user`` can check them.

        django-auth-adfs calls this before ``create_user``. It returns the
        user's groups as a list, taken from the token, or from Microsoft Graph
        when Entra ID leaves them out of a token (a user in many groups).
        """
        groups = super().process_user_groups(claims, access_token)
        self._claim_groups = groups
        return groups

    def update_user_groups(self, user, claim_groups):
        """
        AdfsAuthCodeBackend syncs Django groups and AD FS groups by default.
        That is to say it will remove a user from a group if the group is not
        present in the claims.  Since we rely so heavily on Django group based
        permissions and may be adapting existing QATrack+ installations to use
        AD FS, we will not remove users from groups when using this backend.
        If you want to use the default behaviour (that is always sync groups)
        then you can use the django_adfs.backends.AdfsAuthCodeBackend.

        Args:
            user (django.contrib.auth.models.User): User model instance
            claim_groups (list): The user's group names, as django-auth-adfs
                passes them. A claims dict is also accepted, and read for
                ``GROUPS_CLAIM``.
        """

        from django_auth_adfs.backend import logger
        from django_auth_adfs.config import settings as adfs_settings

        if adfs_settings.GROUPS_CLAIM:

            claim_groups = _adfs_group_names(claim_groups) + [""]

            existing_user_groups = list(user.groups.all())

            default_groups = [dg.group for dg in DefaultGroup.objects.select_related("group")]
            for qat_group in default_groups:
                if qat_group not in existing_user_groups:
                    logger.debug(f"User added to group '{qat_group.name}'")
                    user.groups.add(qat_group)

            ad_group_map = ActiveDirectoryGroupMap.group_map()
            for ad_group_name in claim_groups:

                qatrack_groups = ad_group_map.get(ad_group_name, [])

                try:
                    if adfs_settings.MIRROR_GROUPS and ad_group_name:
                        group, _ = Group.objects.get_or_create(name=ad_group_name)
                        logger.debug(f"Created group '{ad_group_name}'")
                    else:
                        group = Group.objects.get(name=ad_group_name)

                    qatrack_groups.append(group)
                except Group.DoesNotExist:
                    pass

                for qat_group in qatrack_groups:
                    if qat_group not in existing_user_groups:
                        logger.debug(f"User added to group '{qat_group.name}'")
                        user.groups.add(qat_group)
