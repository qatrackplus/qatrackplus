"""The SQL reports pages (django-sql-explorer) render and load their own assets (issue #819).

QATrack+ used to replace the package's templates with copies written for the
old 1.x fork. Those loaded scripts and styles - explorer/js/explorer.js,
explorer/css/codemirror.min.css and others - that the 5.x package no longer
ships, so the pages came up with a dead editor and no working Run button.

These tests run only when ``USE_SQL_REPORTS = True``, since the app is not
installed otherwise.
"""

import pytest
from django.conf import settings
from django.test import TestCase
from django.urls import reverse

from qatrack.qa.tests import utils

pytestmark = pytest.mark.skipif(
    'explorer' not in settings.INSTALLED_APPS,
    reason='SQL reports are off (USE_SQL_REPORTS = False)',
)

# Assets the old templates linked to, none of which django-sql-explorer 5.x ships.
STALE_ASSETS = [
    'explorer/css/codemirror.min.css',
    'explorer/css/pivot.min.css',
    'explorer/css/explorer.css',
    'explorer/js/jquery-ui.min.js',
    'explorer/js/jquery.cookie.min.js',
    'explorer/js/explorer.js',
]


class TestSqlExplorerPages(TestCase):
    databases = '__all__'

    def setUp(self):
        from explorer.ee.db_connections.utils import default_db_connection
        from explorer.models import Query

        utils.create_user(is_superuser=True, uname='user', pwd='pwd')
        self.client.login(username='user', password='pwd')
        self.connection = default_db_connection()
        self.query = Query.objects.create(
            title='Units',
            sql='SELECT id, name FROM units_unit',
            database_connection=self.connection,
        )

    def _get(self, name, *args):
        resp = self.client.get(reverse(name, args=args))
        assert resp.status_code == 200, (name, resp.status_code)
        return resp.content.decode()

    def _assert_package_page(self, html):
        """The page is explorer's own, with a way back to QATrack+ and no stale assets."""
        assert 'explorer/main.' in html, "django-sql-explorer's script is missing"
        assert 'href="%s"' % reverse('home') in html, 'no link back to QATrack+'
        for path in STALE_ASSETS:
            assert path not in html, path

    def test_index(self):
        self._assert_package_page(self._get('explorer_index'))

    def test_query_detail(self):
        self._assert_package_page(self._get('query_detail', self.query.pk))

    def test_run_saved_query(self):
        resp = self.client.post(
            reverse('query_detail', args=[self.query.pk]),
            {
                'title': self.query.title,
                'sql': self.query.sql,
                'database_connection': self.connection.pk,
            },
        )
        assert resp.status_code == 200, resp.status_code
        self._assert_package_page(resp.content.decode())

    def test_create(self):
        self._assert_package_page(self._get('query_create'))

    def test_playground(self):
        self._assert_package_page(self._get('explorer_playground'))

    def test_playground_run(self):
        resp = self.client.post(
            reverse('explorer_playground'),
            {
                'sql': 'SELECT 1',
                'database_connection': self.connection.pk,
            },
        )
        assert resp.status_code == 200, resp.status_code
        self._assert_package_page(resp.content.decode())

    def test_logs(self):
        self._assert_package_page(self._get('explorer_logs'))

    def test_favorites(self):
        self._assert_package_page(self._get('query_favorites'))

    def test_delete_confirm(self):
        self._assert_package_page(self._get('query_delete', self.query.pk))

    def test_schema(self):
        """The schema panel opens in a frame beside the editor, so it has no back link."""
        html = self._get('explorer_schema', self.connection.pk)
        for path in STALE_ASSETS:
            assert path not in html, path
