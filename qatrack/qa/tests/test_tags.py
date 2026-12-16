import datetime
import urllib.parse
from unittest import mock

import recurrence
from django.conf import settings
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from qatrack.qa import models
from qatrack.qa.templatetags import qa_tags
from qatrack.qa.views import forms

from . import utils


class TestTags(TestCase):
    """
    These tests are only testing the tags return valid strings and not
    actually testing functionality.
    """

    def setUp(self):
        self.unit_test_list = utils.create_unit_test_collection()

    def test_qa_value_form(self):
        form = forms.CreateTestInstanceForm()
        perms = {
            'qa': {
                'can_view_history': False,
                'can_view_ref_tol': False,
            }
        }
        user = None
        rendered = qa_tags.qa_value_form(form, self.unit_test_list.tests_object, perms, user)
        self.assertIsInstance(rendered, str)

    def test_due_date(self):
        rendered = qa_tags.as_due_date(self.unit_test_list)
        self.assertIsInstance(rendered, str)

    def test_as_pass_fail_status(self):

        tli = utils.create_test_list_instance(unit_test_collection=self.unit_test_list)
        rendered = qa_tags.as_pass_fail_status(tli)
        self.assertIsInstance(rendered, str)

    def test_as_data_attributes(self):
        rendered = qa_tags.as_data_attributes(self.unit_test_list)
        self.assertIsInstance(rendered, str)

    def test_as_review_status(self):
        tli = utils.create_test_list_instance(unit_test_collection=self.unit_test_list)
        uti = utils.create_unit_test_info(unit=self.unit_test_list.unit, assigned_to=self.unit_test_list.assigned_to)
        ti = utils.create_test_instance(tli, unit_test_info=uti)
        ti.comment = "test"
        ti.test_list_instance = tli
        tli.comment = "comment"
        ti.save()
        qa_tags.as_review_status(tli)


class TestRefTolSpan(TestCase):

    def test_no_ref(self):
        t = models.Test(type=models.BOOLEAN)
        self.assertIn("No Ref", qa_tags.reference_tolerance_span(t, None, None))

    def test_no_ref_no_tol(self):
        t = models.Test(type=models.MULTIPLE_CHOICE)
        self.assertIn("No Tol", qa_tags.reference_tolerance_span(t, None, None))

    def test_bool(self):
        t = models.Test(type=models.BOOLEAN)
        r = models.Reference(value=1)
        self.assertIn("Passing value", qa_tags.reference_tolerance_span(t, r, None))

    def test_no_tol(self):
        t = models.Test(type=models.NUMERICAL)
        r = models.Reference(value=1)
        result = qa_tags.reference_tolerance_span(t, r, None)
        self.assertIn("No Tolerance", result)

    def test_multiple_choice(self):
        t = models.Test(type=models.MULTIPLE_CHOICE, choices="foo,bar,baz")
        tol = models.Tolerance(type=models.MULTIPLE_CHOICE, mc_tol_choices="foo", mc_pass_choices="")
        result = qa_tags.reference_tolerance_span(t, None, tol)
        self.assertIn("Tolerance Values", result)

    def test_absolute(self):
        t = models.Test(type=models.NUMERICAL)
        r = models.Reference(value=1)
        tol = models.Tolerance(
            type=models.ABSOLUTE,
            act_low=-2,
            tol_low=-1,
            tol_high=1,
            act_high=2,
        )
        result = qa_tags.reference_tolerance_span(t, r, tol)
        self.assertIn("%s L" % (settings.TEST_STATUS_DISPLAY_SHORT['action']), result)

    def test_percent(self):
        t = models.Test(type=models.NUMERICAL)
        r = models.Reference(value=1)
        tol = utils.create_tolerance(tol_type=models.PERCENT, act_low=-2, tol_low=-1, tol_high=1, act_high=2)
        result = qa_tags.reference_tolerance_span(t, r, tol)
        self.assertIn("(-2.00%", result)


class TestToleranceForReference(TestCase):

    def test_no_ref(self):
        tol = models.Tolerance(type=models.PERCENT)
        self.assertEqual("", qa_tags.tolerance_for_reference(tol, None))

    def test_bool(self):
        r = models.Reference(value=1, type=models.BOOLEAN)
        self.assertIn("%s: Yes" % (settings.TEST_STATUS_DISPLAY['ok']), qa_tags.tolerance_for_reference(None, r))

    def test_no_tol(self):
        r = models.Reference(value=1)
        self.assertIn("N/A", qa_tags.tolerance_for_reference(None, r))

    def test_multiple_choice(self):
        tol = models.Tolerance(type=models.MULTIPLE_CHOICE, mc_tol_choices="foo", mc_pass_choices="")
        assert "%s: foo" % (settings.TEST_STATUS_DISPLAY['tolerance']) in qa_tags.tolerance_for_reference(tol, None)

    def test_absolute(self):
        r = models.Reference(value=1)
        tol = models.Tolerance(
            type=models.ABSOLUTE,
            act_low=-2,
            tol_low=-1,
            tol_high=1,
            act_high=2,
        )

        self.assertIn("Between 0 &amp; 2", qa_tags.tolerance_for_reference(tol, r))


class TestAsQCWindow:

    @property
    def wed(self):
        """Generate a Wed frequency with a 1 day window_start and 1 day window_end"""
        rule = recurrence.Rule(
            freq=recurrence.WEEKLY,
            byday=[recurrence.WE],
        )
        return models.Frequency(
            name="Wed",
            slug="wed",
            recurrences=recurrence.Recurrence(
                rrules=[rule],
                dtstart=timezone.datetime(2012, 1, 1, tzinfo=datetime.UTC),
            ),
            window_start=1,
            window_end=1,
        )

    def test_start_and_end(self):
        """Window start and end so should show 1 day before and after due date"""
        utc = mock.Mock()
        utc.due_date = timezone.datetime(2018, 11, 29, 2, 0, tzinfo=datetime.UTC)  # 28th in EST
        utc.frequency = self.wed
        window = qa_tags.as_qc_window(utc)
        assert window == "2018-11-27 - 2018-11-29"

    def test_no_start(self):
        """No window_start so window should show as due date to overdue date"""
        utc = mock.Mock()
        utc.due_date = timezone.datetime(2018, 11, 29, 2, 0, tzinfo=datetime.UTC)  # 28th in EST
        utc.frequency = utils.create_frequency(name="w", slug="w", interval=7, window_end=4, save=False)
        window = qa_tags.as_qc_window(utc)
        assert window == "2018-11-28 - 2018-12-02"

    def test_no_due_date(self):
        """No due date so no window available"""
        utc = mock.Mock()
        utc.due_date = None
        utc.frequency = utils.create_frequency(name="w", slug="w", interval=7, window_end=4, save=False)
        window = qa_tags.as_qc_window(utc)
        assert window == ""


class TestHistoryDisplayDateRange(TestCase):
    """The chart link next to a test's history must include the result being viewed (#658)"""

    def setUp(self):
        self.utc = utils.create_unit_test_collection()
        self.test = utils.create_test()
        utils.create_test_list_membership(self.utc.tests_object, self.test)
        self.now = timezone.now()

    def history_for(self, *days_ago):
        """History as TestListInstance.history() gives it: previous instances, newest first"""
        history = []
        for days in sorted(days_ago):
            tli = utils.create_test_list_instance(
                unit_test_collection=self.utc,
                work_completed=self.now - timezone.timedelta(days=days),
            )
            history.append((tli, None))
        return history

    def date_range(self, history):
        return qa_tags.history_date_range(history)

    def test_range_runs_to_today_when_newest_history_is_yesterday(self):
        start, end = self.date_range(self.history_for(1, 10))
        assert end.date() == timezone.localtime(self.now).date()

    def test_range_spans_at_least_a_year(self):
        start, end = self.date_range(self.history_for(1, 10))
        assert end - start >= timezone.timedelta(days=365)

    def test_range_starts_at_oldest_history_when_older_than_a_year(self):
        start, end = self.date_range(self.history_for(1, 500))
        assert start <= self.now - timezone.timedelta(days=500)

    def test_range_includes_future_history(self):
        history = self.history_for(1)
        future = utils.create_test_list_instance(
            unit_test_collection=self.utc,
            work_completed=self.now + timezone.timedelta(days=3),
        )
        start, end = self.date_range([(future, None)] + history)
        assert end >= future.work_completed

    def test_range_includes_current_result_completed_in_the_future(self):
        current = self.now + timezone.timedelta(days=3)
        start, end = qa_tags.history_date_range(self.history_for(1, 10), current)
        assert end >= current
        assert end - start >= timezone.timedelta(days=365)

    def test_pages_pass_the_current_result_to_the_chart_link(self):
        """The review, details and edit pages each cover a result completed after today"""
        status = utils.create_status()
        uti = models.UnitTestInfo.objects.get(unit=self.utc.unit, test=self.test)
        self.history_for(1, 10)
        completed = self.now + timezone.timedelta(days=3)
        tli = utils.create_test_list_instance(unit_test_collection=self.utc, work_completed=completed)
        utils.create_test_instance(tli, unit_test_info=uti, status=status, work_completed=completed)
        self.client.login(username="user", password="password")
        end = urllib.parse.quote(" - %s" % qa_tags.format_as_date(completed))
        for name in ("review_test_list_instance", "view_test_list_instance", "edit_tli"):
            with self.subTest(page=name):
                response = self.client.get(reverse(name, kwargs={"pk": tli.pk}))
                assert end in response.content.decode()

    def test_no_history_is_the_last_year(self):
        start, end = self.date_range([])
        assert end.date() == timezone.localtime(self.now).date()
        assert end - start >= timezone.timedelta(days=365)

    def test_chart_link_includes_today(self):
        html = qa_tags.history_display(
            self.history_for(1, 10), self.utc.unit, self.utc.tests_object, self.test,
        )
        today = qa_tags.format_as_date(self.now)
        assert "date_range=" in html
        assert urllib.parse.quote(" - %s" % today) in html

    @override_settings(USE_TZ=False)
    def test_naive_completion_dates_do_not_raise(self):
        """With USE_TZ off, now() and the completion dates are naive; they must not meet an aware bound"""
        now = timezone.now()
        history = [(mock.Mock(work_completed=now - timezone.timedelta(days=d)), None) for d in (1, 10)]
        start, end = qa_tags.history_date_range(history, now + timezone.timedelta(days=3))
        assert end - start >= timezone.timedelta(days=365)
