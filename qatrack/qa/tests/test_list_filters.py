"""Column filters on the QC lists match names with accented letters (issue #713).

The lists are django-listable tables. When someone picks a value in a column's
filter dropdown, the browser sends it the way the old JavaScript ``escape()``
function writes it: "Hôpital X" becomes ``H%F4pital%20X``, with ``ô`` as the
single Latin-1 byte ``%F4``. These tests send exactly that, as the page does.
"""

from urllib.parse import quote

from django.test import TestCase
from django.urls import reverse

from qatrack.qa.tests import utils
from qatrack.units.models import Site


def js_escape(text):
    """Python's version of JavaScript's ``escape()`` for the characters used here."""
    out = []
    for ch in text:
        if ch.isascii() and (ch.isalnum() or ch in '@*_+-./'):
            out.append(ch)
        elif ord(ch) < 256:
            out.append('%%%02X' % ord(ch))
        else:
            out.append('%%u%04X' % ord(ch))
    return ''.join(out)


class TestSiteFilterWithAccents(TestCase):
    def setUp(self):
        utils.create_user(is_superuser=True, uname='user', pwd='pwd')
        self.client.login(username='user', password='pwd')

        self.accented = Site.objects.create(name='Hôpital X', slug='hopital-x')
        self.plain = Site.objects.create(name='Clinic Y', slug='clinic-y')
        self.utc_accented = utils.create_unit_test_collection(unit=utils.create_unit(site=self.accented))
        self.utc_plain = utils.create_unit_test_collection(unit=utils.create_unit(site=self.plain))

        self.url = reverse('all_lists')

    def _filter_on_site(self, *names):
        """Ask the list for rows whose Site is one of ``names``, as the multi-select filter does."""
        # The page is rendered once to learn which column the Site filter is.
        page = self.client.get(self.url)
        fields = list(page.context['view'].get_fields(page.wsgi_request))
        col = fields.index('unit__site__name')

        search = '^(%s)$' % '`|`'.join(js_escape(n) for n in names)
        params = {
            'sEcho': '1',
            'iColumns': str(len(fields)),
            'iDisplayStart': '0',
            'iDisplayLength': '100',
            'sSearch_%d' % col: search,
            'bRegex_%d' % col: 'true',
        }
        resp = self.client.get(self.url, params, headers={'x-requested-with': 'XMLHttpRequest'})
        assert resp.status_code == 200
        return resp.json()['iTotalDisplayRecords']

    def test_js_escape_matches_the_browser(self):
        """Pin the helper to what a browser's escape() produces."""
        assert js_escape('Hôpital X') == 'H%F4pital%20X'
        assert quote('ô', encoding='latin-1') == '%F4'

    def test_plain_name(self):
        assert self._filter_on_site('Clinic Y') == 1

    def test_accented_name(self):
        assert self._filter_on_site('Hôpital X') == 1

    def test_both(self):
        assert self._filter_on_site('Hôpital X', 'Clinic Y') == 2
