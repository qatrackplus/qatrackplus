.. _auth_backends:

Authentication Backends
=======================

QATrack+ has a few different methods of authenticating users:

* The built in Django backend. No additional configuration is required but
  users and their group memberships need to be managed manually.
* :ref:`Active Directory <active_directory>`.  Use your hospitals AD system for managing
  users and groups.
* :ref:`Active Directory Federiation Services <auth_adfs>`.  Use your hospitals AD FS system for managing
  users and groups.

.. _active_directory:

Active Directory
----------------

Using an existing Active Directory server to do your user authentication is a
great way to simply the management of users for your QATrack+ system.  It's
especially convenient for your users that they don't have to remember "yet
another password" and can simply use their network logon.  QATrack+ comes with
an Active Directory backend and it's configuration will be described below.

Installation of python-ldap
...........................

Windows
~~~~~~~

There are binaries available on this page: https://github.com/cgohlke/python-ldap-build.
Download the relevant wheel for your Python installation (e.g.
python_ldap-3.4.5-cp312-cp312-win_amd64.whl) and install the file directly into your venv:

.. code-block:: console

    uv pip install C:\path\to\python_ldap-3.4.5-cp312-cp312-win_amd64.whl


To confirm your installation is working, activate your virtual env and verify the import works

.. code-block:: console

    cd C:\deploy\qatrackplus
    .\.venv\Scripts\Activate.ps1
    python -c "import ldap; print(ldap.__version__)"

If that command prints the ldap version then ldap is installed correctly.

Linux
~~~~~


There are some pre-requisistes that need to be installed before python-ldap. 

At the time of writing on Ubuntu this looks like:

.. code-block:: console

    sudo apt-get install build-essential python3-dev python2.7-dev \
        libldap2-dev libsasl2-dev slapd ldap-utils

    source ~/venvs/qatrack3/bin/activate
    pip install python-ldap

See https://www.python-ldap.org/en/latest/installing.html for more details.


Configuring QATrack+ to use your Active Directory Server
........................................................

Copy the following lines to your `local_settings.py` file:

.. code-block:: python

    #-----------------------------------------------------------------------------
    # Authentication backend settings
    AUTHENTICATION_BACKENDS = (
        'django.contrib.auth.backends.ModelBackend',
        'qatrack.accounts.backends.ActiveDirectoryGroupMembershipSSLBackend',
    )

    # active directory settings (not required if only using ModelBackend
    AD_DNS_NAME = 'your.ad.server.yourhospital.com'

    # If using non-SSL use these
    AD_LDAP_PORT = 389
    AD_LDAP_URL = 'ldap://%s:%s' % (AD_DNS_NAME, AD_LDAP_PORT)

    # If using SSL use these:
    # AD_LDAP_PORT=636
    # AD_LDAP_URL='ldaps://%s:%s' % (AD_DNS_NAME,AD_LDAP_PORT)

    AD_CERT_FILE = None  # AD_CERT_FILE='/path/to/your/cert.txt'

    AD_SEARCH_DN = "dc=yourdomain,dc=yourhospital,dc=com"
    AD_NT4_DOMAIN = "YOURDOMAIN"  # Network domain that AD server is part of

    AD_SEARCH_FIELDS = ['mail', 'givenName', 'sn', 'sAMAccountName', 'memberOf']

    AD_DEBUG_FILE = "C:/deploy/qatrackplus/logs/ad_log.txt"
    AD_DEBUG = False # set to True and restart QATrack+ Web Service if you need to debug AD Connection

You will also obviously have to modify `AD_DNS_NAME1, `AD_SEARCH_DN` and
`AD_NT4_DOMAIN` to suit your own Active Directory setup.  The complete set of
Active Directory settings are described here: :ref:`Active Directory Settings
<settings_ad>`.

With SSL (``ldaps``), set ``AD_CERT_FILE`` when your directory server's
certificate comes from your organization's own certificate authority (CA): the
path to that CA's certificate, in PEM format, in a file the user QATrack+ runs
as can read. See ``AD_CERT_FILE`` in :ref:`Active Directory Settings
<settings_ad>`, and if you run QATrack+ with Docker, :ref:`docker_ldaps`.

After you have saved that file, you will need to restart your application
server (or for example your CherryPy service).

.. _auth_adfs:

Active Directory Federation Services (ADFS)
-------------------------------------------

As of version 3.1.0 comes with an ADFS backend for Single Sign On (SSO).  This
can provide a convenient way for your users to log into QATrack+ using their
hospital network login.

There are two backends you can potentially use for using ADFS for SSO.  There
is the raw ``django_auth_adfs.backend.AdfsAuthCodeBackend`` which you can read more
about at https://django-auth-adfs.readthedocs.io/en/latest/settings_ref.html
and there is the `qatrack.accounts.backends.QATrackAdfsAuthCodeBackend` which
is a wrapper around the `AdfsAuthCodeBackend` with some QATrack+ specific
functionality added. In order to enable one of these backends you need to set your
`AUTHENTICATION_BACKENDS` setting like:

.. code:: python

    AUTHENTICATION_BACKENDS = [
        'qatrack.accounts.backends.QATrackAccountBackend',
        'qatrack.accounts.backends.QATrackAdfsAuthCodeBackend',
        # or comment above and uncomment below
        # 'django_auth_adfs.backend.AdfsAuthCodeBackend'
    ]


Configuring your ADFS Server
............................

Please see the following guides to configure your ADFS Server to allow
access for QATrack+:

.. toctree::
    :maxdepth: 1

    adfs_server_2016
    adfs_server_2012


.. _auth_adfs_settings:

Configuring QATrack+ to use ADFS
................................

Copy the following lines to your `local_settings.py` file:

.. code:: python

    AUTHENTICATION_BACKENDS = [
        'qatrack.accounts.backends.QATrackAccountBackend',
        'qatrack.accounts.backends.QATrackAdfsAuthCodeBackend',
    ]

    # AD FS settings.
    AUTH_ADFS = {
        "SERVER": "some.adfs.server.com",
        "CLIENT_ID": "qatrackplus",
        "RELYING_PARTY_ID": "https://your.qatrackserver.com",
        "AUDIENCE": "https://your.qatrackserver.com",
        "CLAIM_MAPPING": {
            "first_name": "given_name",
            "last_name": "family_name",
            "email": "email"
        },
        "USERNAME_CLAIM": "winaccountname",
        "GROUPS_CLAIM": "group",
    }


If you require a different configuration for some reason, more options and settings
are described in https://django-auth-adfs.readthedocs.io/en/latest/settings_ref.html


Moving existing users to Active Directory or ADFS
-------------------------------------------------

Before switching sign-in methods, compare each person's QATrack+ username
with the name the directory will supply. A different account starts with
an empty history, while the person's previous records and permissions
stay with the original account.

How names match
...............

The QATrack+ Active Directory, Windows integrated authentication and ADFS
backends look up the username after cleaning it. An exact match wins.
If the only match for ``JSmith`` is ``jsmith``, QATrack+ uses that account
and preserves its spelling. If both ``jsmith`` and ``JSMITH`` exist, a login
as ``JSmith`` logs a warning and follows the usual new account rules.

QATrack+ checks database matches by comparing the lowercase spellings.
Accents and the dotless ``ı`` matter. For example, ``admın`` and ``admin``
are different usernames. Some databases, including SQLite, only ignore
case for ASCII letters. A domain prefix, an email suffix or a different
spelling can still lead to a new account. Email addresses are never used
to match a sign-in.

Before the switch
.................

1. Ask your directory administrator to confirm the sign-in name. For AD,
   check the account name (usually ``sAMAccountName``) against what the user
   enters. For Windows, check the username the web server passes through.
   For ADFS, check the value of the claim named by
   ``AUTH_ADFS['USERNAME_CLAIM']`` (often ``winaccountname``) on a test login.
2. Check the cleaning settings in ``local_settings.py``. AD and Windows use
   the ``AD_CLEAN_USERNAME`` function if supplied. Otherwise they remove
   ``CLEAN_USERNAME_STRING`` and ``AD_CLEAN_USERNAME_STRING``. The QATrack+
   ADFS backend uses ``ACCOUNTS_CLEAN_USERNAME`` if supplied, otherwise it
   removes ``CLEAN_USERNAME_STRING``. For example, setting
   ``AD_CLEAN_USERNAME_STRING = 'HQ/'`` turns ``HQ/jsmith`` into ``jsmith``.
   Make sure cleaning leaves a distinct username for each person.
3. In the admin Users list, rename each existing account to match the
   cleaned name before enabling directory sign-in. Keep the existing record
   so its history and permissions stay together.
4. For ADFS, set ``"CREATE_NEW_USERS": False`` in ``AUTH_ADFS`` during the
   switch. An unmatched sign-in will fail instead of creating an account.
   The plain ``django_auth_adfs.backend.AdfsAuthCodeBackend`` uses an exact
   lookup. Disabling account creation is its only protection against new
   duplicates. Use ``qatrack.accounts.backends.QATrackAdfsAuthCodeBackend``
   for the case matching described above.

Combining accounts
..................

.. warning::

   Back up the database before merging. Verify that both accounts belong
   to the same person and review the access they will gain. There is no
   automatic undo.

As a superuser, open Users in the admin and choose Find duplicate accounts.
The page lists matches by username or email, ignoring case. People can
share an email address, so check each pair. Choose the account to keep
under Merge into. You can also select any two users in the list and choose
Merge the two selected users. Check the preview and swap the accounts if
needed before confirming.

From the command line, give the username to keep first and the duplicate
second. For example, to move records from ``JSmith`` to ``jsmith``, preview
the changes and then run the command again to confirm.

.. code-block:: console

    python manage.py merge_users jsmith JSmith --dry-run
    python manage.py merge_users jsmith JSmith

Use ``--ids`` for numeric user IDs. The command asks for confirmation
unless you supply ``--no-input``. Keeping an inactive account requires
``--allow-inactive-keep`` and leaves it inactive.

The kept account gains the duplicate's groups and direct permissions.
Its username, password, name, email, staff and superuser flags stay
unchanged. QATrack+ moves references such as QC history and service
records. If a unique entry already exists on the kept account, the
conflicting entry stays with the duplicate. The duplicate's API token
also stays with it so its holder cannot access the kept account.

QATrack+ deactivates the duplicate and gives it a name such as
``JSmith.merged-42``, freeing its former username. If the directory name
differs from the kept username by more than letter case, rename the kept
account to the cleaned directory name before the next sign-in. Confirm
that the user sees their previous history and has the expected access.


Mapping Active Directory Groups to QATrack+ Groups
--------------------------------------------------

You can have your users automatically added to one or more :ref:`QATrack+
groups <auth_groups>` based on their Active Directory Group memberships.  For
more information on configuring this see :ref:`Active Directory Group to
QATrack+ Groups Map <auth_ad_groups>`.


