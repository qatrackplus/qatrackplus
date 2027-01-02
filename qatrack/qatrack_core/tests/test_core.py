import datetime
import json
import re
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pytest
from django.contrib.sites.models import Site
from django.core import mail, serializers
from django.core.management import call_command
from django.db import connection
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from qatrack.qa.models import AutoSave
from qatrack.qa.tests import utils
from qatrack.qatrack_core.serializers import QATrackJSONEncoder
from qatrack.qatrack_core.utils import end_of_day, relative_dates, start_of_day
from qatrack.service_log.models import CHANGED_RTSQA, ServiceLog
from qatrack.service_log.tests import utils as sl_utils


class TestLoginViews(TestCase):

    def test_password_reset(self):
        """Test full cycle of password reset process"""
        Site.objects.all().update(domain="")
        u = utils.create_user()
        self.client.post(reverse("password_reset"), {'email': u.email})
        assert "Password reset" in mail.outbox[0].subject

        url = re.search(r"(?P<url>https?://[^\s]+)", mail.outbox[0].body).group("url")
        resp = self.client.get(url)
        resp = self.client.post(
            resp.url, {
                'new_password1': '8P0Cut!v6XUr',
                'new_password2': '8P0Cut!v6XUr',
            }, follow=True
        )
        assert "/accounts/reset/done/" in resp.redirect_chain[0]


class TestJSONEncoder:

    def test_np_int(self):
        enc = QATrackJSONEncoder()
        assert enc.default(np.int8(1)) == 1

    def test_np_array(self):
        enc = QATrackJSONEncoder()
        assert enc.default(np.array(range(3))) == [0, 1, 2]

    def test_range(self):
        enc = QATrackJSONEncoder()
        assert enc.default(range(3)) == [0, 1, 2]

    def test_zip(self):
        enc = QATrackJSONEncoder()
        assert enc.default(zip(range(3), range(3))) == [(0, 0), (1, 1), (2, 2)]

    def test_set(self):
        enc = QATrackJSONEncoder()
        assert set(enc.default(set(range(3)))) == set(range(3))

    def test_pd_df(self):
        enc = QATrackJSONEncoder()
        d = {'col1': [1, 2], 'col2': [3, 4]}
        df = pd.DataFrame(data=d)
        expected = {'col1': {0: 1, 1: 2}, 'col2': {0: 3, 1: 4}}
        assert enc.default(df) == expected

    def test_datetime(self):
        enc = QATrackJSONEncoder()
        tz = ZoneInfo("America/Toronto")
        dt = timezone.datetime(2020, 2, 29, 12, 34, 56, tzinfo=tz)
        assert enc.default(dt) == "29 Feb 2020 12:34:56"

    def test_date(self):
        enc = QATrackJSONEncoder()
        dt = datetime.date(2020, 2, 29)
        assert enc.default(dt) == "29 Feb 2020"


class TestJSONField:
    """``AutoSave.data`` is one of the fields still using QATrack+'s own
    JSONField rather than Django's, so it is the one these use."""

    def test_value_to_string_is_json_text(self):
        """Not ``str(dict)``, which is a Python repr no JSON parser reads back."""
        obj = AutoSave(data={"foo": "bar"})
        as_text = obj._meta.get_field("data").value_to_string(obj)
        assert as_text == '{"foo": "bar"}'
        assert json.loads(as_text) == {"foo": "bar"}

    def test_a_json_dump_round_trips(self):
        """What the fixture is actually for: dump it, load it, get a dict back."""
        dumped = serializers.serialize("json", [AutoSave(data={"foo": "bar", "n": 1})])
        assert list(serializers.deserialize("json", dumped))[0].object.data == {
            "foo": "bar", "n": 1,
        }

    def test_an_xml_dump_round_trips(self):
        """The format that a dictionary broke.

        Django's XML serializer writes `value_to_string`'s result as character
        data, and encodes a dict only for a field reporting
        ``get_internal_type() == "JSONField"``. This field reports TextField, so
        a dict reached the XML writer and `dumpdata --format=xml` failed for any
        populated AutoSave.

        The apostrophe is deliberate: it is the character that made the repr
        form unparseable in the first place.
        """
        dumped = serializers.serialize("xml", [AutoSave(data={"foo": "o'clock"})])
        assert list(serializers.deserialize("xml", dumped))[0].object.data == {
            "foo": "o'clock",
        }

    def test_an_empty_value_stays_empty(self):
        """None is passed through rather than dumped as the text 'null'."""
        obj = AutoSave(data=None)
        assert obj._meta.get_field("data").value_to_string(obj) is None


@pytest.mark.django_db
@pytest.mark.parametrize("fmt", ["json", "xml"])
@pytest.mark.parametrize("extra_info", [
    [{"state": "tli_reviewed", "details": "Daily"}],
    {"status_change": {"old": "New", "new": "Approved"}},
], ids=["list", "dict"])
def test_a_service_log_survives_dumpdata_and_loaddata(tmp_path, fmt, extra_info):
    """A return-to-service log holds a list. loaddata read it back as one and
    the save failed, which stopped the whole restore."""
    log = ServiceLog.objects.create(
        user=utils.create_user(),
        service_event=sl_utils.create_service_event(),
        log_type=CHANGED_RTSQA,
        extra_info=json.dumps(extra_info),
    )
    backup = tmp_path / f"backup.{fmt}"
    call_command("dumpdata", "service_log.servicelog", format=fmt, output=str(backup))
    ServiceLog.objects.all().delete()

    call_command("loaddata", str(backup), verbosity=0)

    restored = ServiceLog.objects.get(pk=log.pk)
    assert restored.extra_info == extra_info
    assert json.loads(_stored_extra_info(log.pk)) == extra_info
    restored.save()
    assert ServiceLog.objects.get(pk=log.pk).extra_info == extra_info


@pytest.mark.django_db
@pytest.mark.parametrize("fmt", ["json", "xml"])
@pytest.mark.parametrize("stored", ["{'old': 'New', 'new': 'Approved'}", "['Daily']", None],
                         ids=["repr-dict", "repr-list", "none"])
def test_an_older_service_log_survives_dumpdata_and_loaddata(tmp_path, fmt, stored):
    """A log written before 4.0 may hold a Python repr, or nothing; a restore keeps it exactly."""
    log = ServiceLog.objects.create(
        user=utils.create_user(),
        service_event=sl_utils.create_service_event(),
        log_type=CHANGED_RTSQA,
        extra_info=stored,
    )
    backup = tmp_path / f"backup.{fmt}"
    call_command("dumpdata", "service_log.servicelog", format=fmt, output=str(backup))
    ServiceLog.objects.all().delete()

    call_command("loaddata", str(backup), verbosity=0)

    assert ServiceLog.objects.get(pk=log.pk).extra_info == stored
    assert _stored_extra_info(log.pk) == stored


def _stored_extra_info(pk):
    """The column's text as the database holds it, before the field decodes it."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT extra_info FROM service_log_servicelog WHERE id = %s", [pk])
        return cursor.fetchone()[0]


class TestRelativeDates:

    def setup_class(self):
        self.tz = ZoneInfo("America/Toronto")
        self.now = timezone.datetime(2020, 1, 2, 11, 38, tzinfo=self.tz)
        self.day_start = start_of_day(self.now)

    def test_next_7_days(self):
        r = relative_dates("next 7 days", self.now)
        end = end_of_day(timezone.datetime(2020, 1, 9, tzinfo=self.tz))
        assert r.start() == self.day_start
        assert r.end() == end

    def test_next_30_days(self):
        end = end_of_day(timezone.datetime(2020, 2, 1, tzinfo=self.tz))
        r = relative_dates("next 30 days", self.now)
        assert r.start() == self.day_start
        assert r.end() == end

    def test_next_365_days(self):
        end = end_of_day(timezone.datetime(2021, 1, 1, tzinfo=self.tz))
        r = relative_dates("next 365 days", self.now)
        assert r.start() == self.day_start
        assert r.end() == end

    def test_next_week(self):
        start = start_of_day(timezone.datetime(2020, 1, 5, 11, 38, tzinfo=ZoneInfo("America/Toronto")))
        end = end_of_day(timezone.datetime(2020, 1, 11, tzinfo=ZoneInfo("America/Toronto")))
        r = relative_dates("next week", self.now)
        assert r.start() == start
        assert r.end() == end

    def test_next_week_sat(self):
        pivot = timezone.datetime(2020, 1, 11, 11, 38, tzinfo=ZoneInfo("America/Toronto"))
        start = start_of_day(timezone.datetime(2020, 1, 12, 11, 38, tzinfo=ZoneInfo("America/Toronto")))
        end = end_of_day(timezone.datetime(2020, 1, 18, tzinfo=ZoneInfo("America/Toronto")))
        r = relative_dates("next week", pivot)
        assert r.start() == start
        assert r.end() == end

    def test_next_week_sun(self):
        pivot = timezone.datetime(2020, 1, 12, 11, 38, tzinfo=ZoneInfo("America/Toronto"))
        start = start_of_day(timezone.datetime(2020, 1, 19, 11, 38, tzinfo=ZoneInfo("America/Toronto")))
        end = end_of_day(timezone.datetime(2020, 1, 25, tzinfo=ZoneInfo("America/Toronto")))
        r = relative_dates("next week", pivot)
        assert r.start() == start
        assert r.end() == end

    def test_next_month(self):
        start = start_of_day(timezone.datetime(2020, 2, 1, 11, 38, tzinfo=ZoneInfo("America/Toronto")))
        end = end_of_day(timezone.datetime(2020, 2, 29, tzinfo=ZoneInfo("America/Toronto")))
        r = relative_dates("next month", self.now)
        assert r.start() == start
        assert r.end() == end

    def test_next_month_first_day(self):
        pivot = timezone.datetime(2020, 1, 1, 11, 38, tzinfo=ZoneInfo("America/Toronto"))
        start = start_of_day(timezone.datetime(2020, 2, 1, 11, 38, tzinfo=ZoneInfo("America/Toronto")))
        end = end_of_day(timezone.datetime(2020, 2, 29, tzinfo=ZoneInfo("America/Toronto")))
        r = relative_dates("next month", pivot)
        assert r.start() == start
        assert r.end() == end

    def test_next_month_last_day(self):
        pivot = timezone.datetime(2020, 1, 31, 11, 38, tzinfo=ZoneInfo("America/Toronto"))
        start = start_of_day(timezone.datetime(2020, 2, 1, 11, 38, tzinfo=ZoneInfo("America/Toronto")))
        end = end_of_day(timezone.datetime(2020, 2, 29, tzinfo=ZoneInfo("America/Toronto")))
        r = relative_dates("next month", pivot)
        assert r.start() == start
        assert r.end() == end

    def test_next_year(self):
        start = start_of_day(timezone.datetime(2021, 1, 1, 11, 38, tzinfo=ZoneInfo("America/Toronto")))
        end = end_of_day(timezone.datetime(2021, 12, 31, tzinfo=ZoneInfo("America/Toronto")))
        r = relative_dates("next year", self.now)
        assert r.start() == start
        assert r.end() == end

    def test_this_week(self):
        start = start_of_day(timezone.datetime(2019, 12, 29, 11, 38, tzinfo=ZoneInfo("America/Toronto")))
        end = end_of_day(timezone.datetime(2020, 1, 4, tzinfo=ZoneInfo("America/Toronto")))
        r = relative_dates("this week", self.now)
        assert r.start() == start
        assert r.end() == end

    def test_this_week_sat(self):
        pivot = timezone.datetime(2020, 1, 11, 11, 38, tzinfo=ZoneInfo("America/Toronto"))
        start = start_of_day(timezone.datetime(2020, 1, 5, 11, 38, tzinfo=ZoneInfo("America/Toronto")))
        end = end_of_day(timezone.datetime(2020, 1, 11, tzinfo=ZoneInfo("America/Toronto")))
        r = relative_dates("this week", pivot)
        assert r.start() == start
        assert r.end() == end

    def test_this_week_sun(self):
        pivot = timezone.datetime(2020, 1, 5, 11, 38, tzinfo=ZoneInfo("America/Toronto"))
        start = start_of_day(timezone.datetime(2020, 1, 5, 11, 38, tzinfo=ZoneInfo("America/Toronto")))
        end = end_of_day(timezone.datetime(2020, 1, 11, tzinfo=ZoneInfo("America/Toronto")))
        r = relative_dates("this week", pivot)
        assert r.start() == start
        assert r.end() == end

    def test_this_year(self):
        start = start_of_day(timezone.datetime(2020, 1, 1, 11, 38, tzinfo=ZoneInfo("America/Toronto")))
        end = end_of_day(timezone.datetime(2020, 12, 31, tzinfo=ZoneInfo("America/Toronto")))
        r = relative_dates("this year", self.now)
        assert r.start() == start
        assert r.end() == end

    def test_this_year_jan_1(self):
        pivot = timezone.datetime(2020, 1, 1, 11, 38, tzinfo=ZoneInfo("America/Toronto"))
        start = start_of_day(timezone.datetime(2020, 1, 1, 11, 38, tzinfo=ZoneInfo("America/Toronto")))
        end = end_of_day(timezone.datetime(2020, 12, 31, tzinfo=ZoneInfo("America/Toronto")))
        r = relative_dates("this year", pivot)
        assert r.start() == start
        assert r.end() == end

    def test_this_year_dec_31(self):
        pivot = timezone.datetime(2020, 12, 31, 11, 38, tzinfo=ZoneInfo("America/Toronto"))
        start = start_of_day(timezone.datetime(2020, 1, 1, 11, 38, tzinfo=ZoneInfo("America/Toronto")))
        end = end_of_day(timezone.datetime(2020, 12, 31, tzinfo=ZoneInfo("America/Toronto")))
        r = relative_dates("this year", pivot)
        assert r.start() == start
        assert r.end() == end

    def test_last_7_days(self):
        start = start_of_day(timezone.datetime(2019, 12, 26, 11, 38, tzinfo=ZoneInfo("America/Toronto")))
        end = end_of_day(timezone.datetime(2020, 1, 2, tzinfo=ZoneInfo("America/Toronto")))
        r = relative_dates("last 7 days", self.now)
        assert r.start() == start
        assert r.end() == end

    def test_last_30_days(self):
        start = start_of_day(timezone.datetime(2019, 12, 3, 11, 38, tzinfo=ZoneInfo("America/Toronto")))
        end = end_of_day(timezone.datetime(2020, 1, 2, tzinfo=ZoneInfo("America/Toronto")))
        r = relative_dates("last 30 days", self.now)
        assert r.start() == start
        assert r.end() == end

    def test_last_365_days(self):
        start = start_of_day(timezone.datetime(2019, 1, 2, 11, 38, tzinfo=ZoneInfo("America/Toronto")))
        end = end_of_day(timezone.datetime(2020, 1, 2, tzinfo=ZoneInfo("America/Toronto")))
        r = relative_dates("last 365 days", self.now)
        assert r.start() == start
        assert r.end() == end

    def test_this_month(self):
        start = start_of_day(timezone.datetime(2020, 1, 1, 11, 38, tzinfo=ZoneInfo("America/Toronto")))
        end = end_of_day(timezone.datetime(2020, 1, 31, tzinfo=ZoneInfo("America/Toronto")))
        r = relative_dates("this month", self.now)
        assert r.start() == start
        assert r.end() == end

    def test_last_week(self):
        start = start_of_day(timezone.datetime(2019, 12, 22, 11, 38, tzinfo=ZoneInfo("America/Toronto")))
        end = end_of_day(timezone.datetime(2019, 12, 28, tzinfo=ZoneInfo("America/Toronto")))
        r = relative_dates("last week", self.now)
        assert r.start() == start
        assert r.end() == end

    def test_last_week_sat(self):
        pivot = timezone.datetime(2020, 1, 4, 11, 38, tzinfo=ZoneInfo("America/Toronto"))
        start = start_of_day(timezone.datetime(2019, 12, 22, 11, 38, tzinfo=ZoneInfo("America/Toronto")))
        end = end_of_day(timezone.datetime(2019, 12, 28, tzinfo=ZoneInfo("America/Toronto")))
        r = relative_dates("last week", pivot)
        assert r.start() == start
        assert r.end() == end

    def test_last_week_sun(self):
        pivot = timezone.datetime(2020, 1, 5, 11, 38, tzinfo=ZoneInfo("America/Toronto"))
        start = start_of_day(timezone.datetime(2019, 12, 29, 11, 38, tzinfo=ZoneInfo("America/Toronto")))
        end = end_of_day(timezone.datetime(2020, 1, 4, tzinfo=ZoneInfo("America/Toronto")))
        r = relative_dates("last week", pivot)
        assert r.start() == start
        assert r.end() == end

    def test_last_month(self):
        start = start_of_day(timezone.datetime(2019, 12, 1, 11, 38, tzinfo=ZoneInfo("America/Toronto")))
        end = end_of_day(timezone.datetime(2019, 12, 31, tzinfo=ZoneInfo("America/Toronto")))
        r = relative_dates("last month", self.now)
        assert r.start() == start
        assert r.end() == end

    def test_last_month_jan1(self):
        pivot = timezone.datetime(2020, 1, 1, 11, 38, tzinfo=ZoneInfo("America/Toronto"))
        start = start_of_day(timezone.datetime(2019, 12, 1, 11, 38, tzinfo=ZoneInfo("America/Toronto")))
        end = end_of_day(timezone.datetime(2019, 12, 31, tzinfo=ZoneInfo("America/Toronto")))
        r = relative_dates("last month", pivot)
        assert r.start() == start
        assert r.end() == end

    def test_last_month_jan31(self):
        pivot = timezone.datetime(2020, 1, 31, 11, 38, tzinfo=ZoneInfo("America/Toronto"))
        start = start_of_day(timezone.datetime(2019, 12, 1, 11, 38, tzinfo=ZoneInfo("America/Toronto")))
        end = end_of_day(timezone.datetime(2019, 12, 31, tzinfo=ZoneInfo("America/Toronto")))
        r = relative_dates("last month", pivot)
        assert r.start() == start
        assert r.end() == end

    def test_last_year(self):
        start = start_of_day(timezone.datetime(2019, 1, 1, 11, 38, tzinfo=ZoneInfo("America/Toronto")))
        end = end_of_day(timezone.datetime(2019, 12, 31, tzinfo=ZoneInfo("America/Toronto")))
        r = relative_dates("last year", self.now)
        assert r.start() == start
        assert r.end() == end

    def test_last_year_jan1(self):
        pivot = timezone.datetime(2020, 1, 1, 11, 38, tzinfo=ZoneInfo("America/Toronto"))
        start = start_of_day(timezone.datetime(2019, 1, 1, 11, 38, tzinfo=ZoneInfo("America/Toronto")))
        end = end_of_day(timezone.datetime(2019, 12, 31, tzinfo=ZoneInfo("America/Toronto")))
        r = relative_dates("last year", pivot)
        assert r.start() == start
        assert r.end() == end

    def test_last_year_dec31(self):
        pivot = timezone.datetime(2020, 12, 31, 11, 38, tzinfo=ZoneInfo("America/Toronto"))
        start = start_of_day(timezone.datetime(2019, 1, 1, 11, 38, tzinfo=ZoneInfo("America/Toronto")))
        end = end_of_day(timezone.datetime(2019, 12, 31, tzinfo=ZoneInfo("America/Toronto")))
        r = relative_dates("last year", pivot)
        assert r.start() == start
        assert r.end() == end

    def test_today(self):

        start = self.day_start
        end = end_of_day(start)
        r = relative_dates("today", self.now)
        assert r.start() == start
        assert r.end() == end
