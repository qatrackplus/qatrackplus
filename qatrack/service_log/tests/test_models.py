import datetime
import unittest
from zoneinfo import ZoneInfo

import recurrence
from django.conf import settings
from django.db import connection, transaction
from django.db.models import ProtectedError
from django.db.utils import IntegrityError
from django.test import TestCase
from django.utils import timezone

from qatrack.accounts.tests.utils import create_group, create_user
from qatrack.qa.models import Frequency
from qatrack.qa.tests import utils as qa_utils
from qatrack.service_log import models as sl_models
from qatrack.service_log.tests import utils as sl_utils


class TestUnitServiceArea(TestCase):

    def setUp(self):

        self.u = qa_utils.create_unit()
        self.sa = sl_utils.create_service_area()

    @unittest.skipIf(connection.vendor == 'microsoft', "mssql-django does not raise IntegrityError for FK-only unique_together constraints")
    def test_unique_together(self):

        sl_utils.create_unit_service_area(unit=self.u, service_area=self.sa)

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                sl_models.UnitServiceArea.objects.create(unit=self.u, service_area=self.sa)

    def test_str(self):
        usa = sl_utils.create_unit_service_area(unit=self.u, service_area=self.sa)
        self.assertTrue(self.u.name in str(usa) and self.sa.name in str(usa))


class TestServiceEventStatus(TestCase):

    def setUp(self):
        self.ses = sl_utils.create_service_event_status()

    def test_name_unique(self):

        ses_01 = sl_models.ServiceEventStatus.objects.first()
        ses_01_name = ses_01.name

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                sl_models.ServiceEventStatus.objects.create(name=ses_01_name)

    def test_default(self):

        ses_01 = sl_models.ServiceEventStatus.objects.get()
        ses_01.is_default = True
        ses_01.save()
        ses_01_name = ses_01.name

        self.assertEqual(ses_01_name, sl_models.ServiceEventStatus.get_default().name)

        ses_02 = sl_models.ServiceEventStatus.objects.create(is_default=True)

        self.assertEqual(ses_02.name, sl_models.ServiceEventStatus.get_default().name)
        self.assertFalse(sl_models.ServiceEventStatus.objects.get(name=ses_01_name).is_default)

    def test_colours(self):

        ses_01 = sl_utils.create_service_event_status(colour=settings.DEFAULT_COLOURS[1])
        ses_02 = sl_utils.create_service_event_status(colour=settings.DEFAULT_COLOURS[2])

        colours = sl_models.ServiceEventStatus.get_colour_dict()

        self.assertEqual(colours[ses_01.id], settings.DEFAULT_COLOURS[1])
        self.assertEqual(colours[ses_02.id], settings.DEFAULT_COLOURS[2])

    def test_str(self):
        self.assertTrue(self.ses.name in str(self.ses))


class TestThirdParty(TestCase):

    @unittest.skipIf(connection.vendor == 'microsoft', "mssql-django does not raise IntegrityError for FK-only unique_together constraints")
    def test_unique_together(self):

        v_01 = qa_utils.create_vendor()
        tp_01 = sl_utils.create_third_party(vendor=v_01)
        tp_01_first_name = tp_01.first_name
        tp_01_last_name = tp_01.last_name

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                sl_models.ThirdParty.objects.create(vendor=v_01, first_name=tp_01_first_name, last_name=tp_01_last_name)

    def test_get_full_name(self):
        tp = sl_utils.create_third_party()
        self.assertTrue(tp.first_name in tp.get_full_name() and tp.last_name in tp.get_full_name())
        self.assertTrue(tp.vendor.name in tp.get_full_name())


class TestServiceEventAndRelated(TestCase):

    def setUp(self):
        self.se = sl_utils.create_service_event()

    @unittest.skipIf(connection.vendor == 'microsoft', "mssql-django does not raise IntegrityError for FK-only unique_together constraints")
    def test_hours_unique_together(self):

        se = sl_models.ServiceEvent.objects.first()
        tp = sl_utils.create_third_party()

        sl_utils.create_hours(service_event=se, third_party=tp, user=None)

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                sl_models.Hours.objects.create(
                    service_event=se, third_party=tp, user=None, time=timezone.timedelta(hours=1)
                )

    def test_third_party_and_hours(self):

        se = sl_models.ServiceEvent.objects.first()
        tp = sl_utils.create_third_party()

        h_01 = sl_utils.create_hours(service_event=se, third_party=tp, user=None)

        u_02 = create_user(is_superuser=False, uname='user_02')
        h_02 = sl_utils.create_hours(service_event=se, user=u_02)

        # Test user_or_third_party
        self.assertEqual((tp.__class__, tp.id), (h_01.user_or_thirdparty().__class__, h_01.user_or_thirdparty().id))
        self.assertEqual((u_02.__class__, u_02.id), (h_02.user_or_thirdparty().__class__, h_02.user_or_thirdparty().id))

    @unittest.skipIf(connection.vendor == 'microsoft', "mssql-django does not raise IntegrityError for FK-only unique_together constraints")
    def test_group_linkers_unique_together(self):

        se = sl_models.ServiceEvent.objects.first()
        g_01 = create_group()

        gl_01 = sl_utils.create_group_linker(group=g_01)
        gl_01_name = gl_01.name

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                sl_models.GroupLinker.objects.create(name=gl_01_name, group=g_01)

        sl_utils.create_group_linker_instance(group_linker=gl_01, service_event=se)

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                sl_models.GroupLinkerInstance.objects.create(group_linker=gl_01, service_event=se)

    def test_group_linkers(self):

        se = sl_models.ServiceEvent.objects.first()
        g_01 = create_group()
        g_02 = create_group()

        gl_01 = sl_utils.create_group_linker(group=g_01)
        gl_01_name = gl_01.name

        gl_02 = sl_utils.create_group_linker(group=g_02)
        sl_utils.create_group_linker_instance(group_linker=gl_01, service_event=se)
        sl_utils.create_group_linker_instance(group_linker=gl_02, service_event=se)

        self.assertEqual(2, len(se.grouplinkerinstance_set.all()))

        self.assertTrue(gl_01_name in str(gl_01))

    def test_str(self):
        self.assertTrue(str(self.se.id) in str(self.se))


class TestDeletions(TestCase):

    def test_delete_grouplinkerinstance_variables(self):

        # group_linker  > Protect
        # user          > Protect
        # service_event > Cascade

        gli = sl_utils.create_group_linker_instance()
        u = gli.user
        gl = gli.group_linker
        se = gli.service_event
        gli_id = gli.id

        with self.assertRaises(ProtectedError):
            with transaction.atomic():
                u.delete()

        with self.assertRaises(ProtectedError):
            with transaction.atomic():
                gl.delete()

        se.delete()
        self.assertFalse(sl_models.GroupLinkerInstance.objects.filter(id=gli_id).exists())

    def test_delete_grouplinker_variables(self):

        # group > Cascade

        gl = sl_utils.create_group_linker()
        g = gl.group
        gl_id = gl.id

        g.delete()
        self.assertFalse(sl_models.GroupLinker.objects.filter(id=gl_id).exists())

    def test_delete_returntoserviceqa_variables(self):

        # unit_test_collection  > Cascade
        # test_list_instance    > Set Null
        # user_assigned_by      > Protect
        # service_event         > Cascade

        sl_utils.create_service_event_status(is_default=True)
        rtsqa = sl_utils.create_return_to_service_qa()
        utc = rtsqa.unit_test_collection
        rtsqa_id = rtsqa.id

        utc.delete()
        self.assertFalse(sl_models.ReturnToServiceQA.objects.filter(id=rtsqa_id).exists())

        rtsqa = sl_utils.create_return_to_service_qa(add_test_list_instance=True)
        tli = rtsqa.test_list_instance
        u = rtsqa.user_assigned_by
        se = rtsqa.service_event
        rtsqa_id = rtsqa.id

        with self.assertRaises(ProtectedError):
            with transaction.atomic():
                u.delete()

        tli.delete()
        rtsqa = sl_models.ReturnToServiceQA.objects.get(id=rtsqa_id)
        self.assertEqual(None, rtsqa.test_list_instance)

        se.delete()
        self.assertFalse(sl_models.ReturnToServiceQA.objects.filter(id=rtsqa_id).exists())

    def test_delete_hours_variables(self):

        # service_event > Cascade
        # third_party   > Protect
        # user          > Protect

        tp = sl_utils.create_third_party()
        h = sl_utils.create_hours(third_party=tp)
        se = h.service_event
        h_id = h.id

        with self.assertRaises(ProtectedError):
            with transaction.atomic():
                tp.delete()

        se.delete()
        self.assertFalse(sl_models.Hours.objects.filter(id=h_id).exists())

        u = create_user()
        h = sl_utils.create_hours(user=u)

        with self.assertRaises(ProtectedError):
            with transaction.atomic():
                u.delete()

    def test_delete_thirdparty_variables(self):

        # vendor > Protect

        tp = sl_utils.create_third_party()
        v = tp.vendor

        with self.assertRaises(ProtectedError):
            with transaction.atomic():
                v.delete()

    def test_delete_serviceevent_variables(self):

        # unit_service_area                 > Protect
        # service_type                      > Protect
        # service_status                    > Protect
        # user_status_changed_by            > Protect
        # user_created_by                   > Protect
        # user_modified_by                  > Protect
        # test_list_instance_initiated_by   > Set Null

        sl_utils.create_service_event_status(is_default=True)
        ses = sl_utils.create_service_event_status()
        se = sl_utils.create_service_event(add_test_list_instance_initiated_by=True, service_status=ses)
        se.user_status_changed_by = create_user()
        se.user_modified_by = create_user()
        se.save()
        se_id = se.id

        usa = se.unit_service_area
        st = se.service_type
        u_scb = se.user_status_changed_by
        u_cb = se.user_created_by
        u_mb = se.user_modified_by
        tli = se.test_list_instance_initiated_by

        with self.assertRaises(ProtectedError):
            with transaction.atomic():
                usa.delete()

        with self.assertRaises(ProtectedError):
            with transaction.atomic():
                st.delete()

        with self.assertRaises(ProtectedError):
            with transaction.atomic():
                ses.delete()

        with self.assertRaises(ProtectedError):
            with transaction.atomic():
                u_scb.delete()

        with self.assertRaises(ProtectedError):
            with transaction.atomic():
                u_cb.delete()

        with self.assertRaises(ProtectedError):
            with transaction.atomic():
                u_mb.delete()

        tli.delete()
        se = sl_models.ServiceEvent.objects.get(id=se_id)
        self.assertEqual(None, se.test_list_instance_initiated_by)

    def test_delete_unit_service_area_variables(self):

        # unit          > Cascade
        # service_area  > Cascade

        usa = sl_utils.create_unit_service_area()
        u = usa.unit
        usa_id = usa.id

        u.delete()
        self.assertFalse(sl_models.UnitServiceArea.objects.filter(id=usa_id).exists())

        usa = sl_utils.create_unit_service_area()
        sa = usa.service_area
        usa_id = usa.id

        sa.delete()
        self.assertFalse(sl_models.UnitServiceArea.objects.filter(id=usa_id).exists())


class TestServiceAreaStr(TestCase):
    """A ServiceArea must render as its own name.

    `__str__` returned `str(_l('service area'))` - the model's *verbose name* -
    so every service area rendered identically: in the admin changelist, in every
    dropdown that lists them, and anywhere a template interpolated one. With more
    than one area configured there was no way to tell them apart on screen.

    It arrived with `3ed30bf9`, "Additions for Localization", which wrapped
    strings in `gettext_lazy` throughout; `self.name` was replaced by the verbose
    name in the process. The neighbouring `UnitServiceArea.__str__` was left
    correct, which is why this was not obvious from the file.
    """

    def test_it_renders_its_own_name(self):
        area = sl_utils.create_service_area(name='Linac Vault 2')
        assert str(area) == 'Linac Vault 2'

    def test_two_areas_do_not_render_identically(self):
        """The symptom, stated directly: they were indistinguishable on screen."""
        first = sl_utils.create_service_area(name='Linac Vault 2')
        second = sl_utils.create_service_area(name='CT Simulator')
        assert str(first) != str(second)

    def test_it_is_not_the_verbose_name(self):
        """Guards the specific regression rather than just 'some string'."""
        area = sl_utils.create_service_area(name='Linac Vault 2')
        assert str(area) != str(sl_models.ServiceArea._meta.verbose_name)


class TestServiceEventScheduleRunsOut(TestCase):
    """A service event schedule whose Frequency has no dates left"""

    def test_no_due_date_after_last_specific_date_with_start_interval(self):
        tz = ZoneInfo(settings.TIME_ZONE)

        def dt(month, day, hour=9):
            return timezone.datetime(2026, month, day, hour).replace(tzinfo=tz)

        frequency = Frequency.objects.create(
            name="Specific dates",
            slug="specific-dates",
            recurrences=recurrence.Recurrence(rdates=[dt(3, 1, 0), dt(6, 1, 0), dt(9, 1, 0)]),
            window_start=7,
            window_end=7,
        )
        ses = sl_utils.create_service_event_schedule(frequency=frequency)
        due_dates = []
        for serviced in (dt(2, 27), dt(6, 1), dt(9, 2)):
            se = sl_utils.create_service_event(unit_service_area=ses.unit_service_area, datetime_service=serviced)
            se.service_event_schedule = ses
            # saving the last one used to raise TypeError
            se.save()
            ses.refresh_from_db()
            due_dates.append(ses.due_date and timezone.localtime(ses.due_date).date())
        assert due_dates == [datetime.date(2026, 3, 1), datetime.date(2026, 9, 1), None]
