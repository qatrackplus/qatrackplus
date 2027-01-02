"""The SQL reports pages (django-sql-explorer) render and load their own assets (issue #819).

QATrack+ used to replace the package's templates with copies written for the
old 1.x fork. Those loaded scripts and styles - explorer/js/explorer.js,
explorer/css/codemirror.min.css and others - that the 5.x package no longer
ships, so the pages came up with a dead editor and no working Run button.

These tests run only when ``USE_SQL_REPORTS = True``, since the app is not
installed otherwise.
"""

from unittest import mock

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

        # explorer posts anonymous usage stats to collect.sqlexplorer.io when a query runs; keep tests offline
        stats_off = mock.patch('explorer.app_settings.EXPLORER_ENABLE_ANONYMOUS_STATS', False)
        stats_off.start()
        self.addCleanup(stats_off.stop)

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
        assert 'href="%s"' % reverse('explorer_logs') in html, "django-sql-explorer's navigation bar is missing"
        assert 'href="%s"' % reverse('home') in html, 'no link back to QATrack+'
        for path in STALE_ASSETS:
            assert path not in html, path

    def _assert_ran(self, resp, headers, data):
        """The query ran. A status of 200 does not show that: explorer catches a
        database error and puts it on the normal page."""
        assert resp.context['error'] is None, resp.context['error']
        assert [str(h) for h in resp.context['headers']] == headers
        assert resp.context['data'] == data

    def test_index(self):
        self._assert_package_page(self._get('explorer_index'))

    def test_query_detail(self):
        self._assert_package_page(self._get('query_detail', self.query.pk))

    def test_run_saved_query(self):
        unit = utils.create_unit()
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
        self._assert_ran(resp, ['id', 'name'], [[unit.pk, unit.name]])

    def test_saved_query_with_a_parameter(self):
        """Opening or running a saved query that takes a parameter used to be a server error.

        The old explorer/params.html used {% trans %} without loading i18n, so any
        query with a $$parameter$$ raised TemplateSyntaxError (HTTP 500).
        """
        from explorer.models import Query

        unit = utils.create_unit()
        query = Query.objects.create(
            title='Units from an id',
            sql='SELECT id, name FROM units_unit WHERE id >= $$min_id:0$$',
            database_connection=self.connection,
        )
        html = self._get('query_detail', query.pk)
        self._assert_package_page(html)
        assert unit.name in html, 'the query result is missing'

        resp = self.client.post(
            reverse('query_detail', args=[query.pk]) + '?params=min_id:0',
            {'title': query.title, 'sql': query.sql, 'database_connection': self.connection.pk},
        )
        assert resp.status_code == 200, resp.status_code
        assert unit.name in resp.content.decode(), 'the query result is missing'

    def test_create(self):
        self._assert_package_page(self._get('query_create'))

    def test_playground(self):
        self._assert_package_page(self._get('explorer_playground'))

    def test_playground_run(self):
        resp = self.client.post(
            reverse('explorer_playground'),
            {
                'sql': 'SELECT 1 AS answer',
                'database_connection': self.connection.pk,
            },
        )
        assert resp.status_code == 200, resp.status_code
        self._assert_package_page(resp.content.decode())
        self._assert_ran(resp, ['answer'], [[1]])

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
