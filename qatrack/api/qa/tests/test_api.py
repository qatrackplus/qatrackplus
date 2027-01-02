import base64
import datetime
import json
import os
import time
from zoneinfo import ZoneInfo

from django.conf import settings
from django.contrib.auth.models import Permission
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from qatrack.attachments.models import Attachment
from qatrack.qa import models
from qatrack.qa.tests import utils
from qatrack.service_log.tests import utils as sl_utils


class TestTestListInstanceAPI(APITestCase):

    def setUp(self):

        self.unit = utils.create_unit()
        self.test_list = utils.create_test_list("test list")
        self.t1 = utils.create_test(name="test1")
        self.t2 = utils.create_test(name="test2")
        self.t3 = utils.create_test(name="test3", test_type=models.STRING)
        self.t4 = utils.create_test(name="test4", test_type=models.BOOLEAN)
        self.t5 = utils.create_test(name="test5", test_type=models.MULTIPLE_CHOICE, choices="choice1,choice2,choice3")

        self.tc = utils.create_test(name="testc", test_type=models.COMPOSITE)
        self.tc.calculation_procedure = "result = test1 + test2"
        self.tc.save()

        self.tsc = utils.create_test(name="testsc", test_type=models.STRING_COMPOSITE)
        self.tsc.calculation_procedure = "result = 'hello %s' % test3"
        self.tsc.save()

        self.tdate = utils.create_test(name="testdate", test_type=models.DATE)
        self.tdatetime = utils.create_test(name="testdatetime", test_type=models.DATETIME)

        self.default_tests = [self.t1, self.t2, self.t3, self.t4, self.t5]
        self.ntests = len(self.default_tests)

        for order, t in enumerate(self.default_tests):
            utils.create_test_list_membership(self.test_list, t, order=order)

        frequency = utils.create_frequency(name="daily")
        self.utc = utils.create_unit_test_collection(
            test_collection=self.test_list, unit=self.unit, frequency=frequency
        )

        self.create_url = reverse('testlistinstance-list')
        self.utc_url = reverse("unittestcollection-detail", kwargs={'pk': self.utc.pk})

        self.data = {
            'unit_test_collection': self.utc_url,
            'work_completed': '2019-07-25 10:49:47',
            'work_started': '2019-07-25 10:49:00',
            'tests': {
                'test1': {
                    'value': 1
                },
                'test2': {
                    'value': 2
                },
                'test3': {
                    'value': "test three"
                },
                'test4': {
                    'value': True
                },
                'test5': {
                    'value': "choice2"
                },
            },
        }

        self.client.login(username="user", password="password")
        self.status = utils.create_status()

    def tearDown(self):
        for a in Attachment.objects.all():
            if os.path.isfile(a.attachment.path):
                count = 0
                while True:
                    try:
                        a.attachment.close()
                        os.remove(a.attachment.path)
                        break
                    except PermissionError:

                        if count == 2:
                            break

                        count += 1
                        time.sleep(0.2)

    def test_create(self):
        response = self.client.post(self.create_url, self.data)
        assert response.status_code == status.HTTP_201_CREATED
        assert models.TestListInstance.objects.unreviewed().count() == 1
        assert models.TestInstance.objects.count() == self.ntests
        for t in self.default_tests:
            ti = models.TestInstance.objects.get(unit_test_info__test=t)
            v = ti.value if t.type not in models.STRING_TYPES else ti.string_value
            assert v == self.data['tests'][t.slug]['value']

    def test_create_with_blank_comment(self):
        """A blank comment should not result in a 400"""
        self.data['comment'] = ""
        response = self.client.post(self.create_url, self.data)
        assert response.status_code == status.HTTP_201_CREATED
        tli = models.TestListInstance.objects.latest('pk')
        assert tli.comments.count() == 0

    def test_create_with_null_comment(self):
        """A blank comment should not result in a 400"""
        self.data['comment'] = None
        response = self.client.post(self.create_url, self.data)
        assert response.status_code == status.HTTP_201_CREATED
        tli = models.TestListInstance.objects.latest('pk')
        assert tli.comments.count() == 0

    def test_create_with_valid_comment(self):
        """A blank comment should not result in a 400"""
        self.data['comment'] = "test list comment"
        response = self.client.post(self.create_url, self.data)
        assert response.status_code == status.HTTP_201_CREATED
        tli = models.TestListInstance.objects.latest('pk')
        assert tli.comments.first().comment == "test list comment"

    def test_create_order(self):
        response = self.client.post(self.create_url, self.data)
        assert response.status_code == status.HTTP_201_CREATED
        for tlm in self.test_list.testlistmembership_set.order_by("order"):
            ti = models.TestInstance.objects.get(unit_test_info__test=tlm.test)
            assert ti.order == tlm.order

    def test_create_no_status(self):
        models.TestInstanceStatus.objects.all().delete()
        response = self.client.post(self.create_url, self.data)
        assert response.data == ['No test instance status available']

    def test_create_user_status(self):
        s2 = utils.create_status(name="user status", slug="user_status", is_default=False, requires_review=False)
        s2_url = reverse("testinstancestatus-detail", kwargs={'pk': s2.pk})
        self.data['status'] = s2_url
        response = self.client.post(self.create_url, self.data)
        assert response.status_code == status.HTTP_201_CREATED
        assert models.TestInstance.objects.filter(status=s2).count() == self.ntests
        assert models.TestListInstance.objects.all().count() == 1
        assert models.TestListInstance.objects.unreviewed().count() == 0

    def test_create_with_sublist(self):
        sublist = utils.create_test_list(name="sublist")
        subtest = utils.create_test(name="subtest")
        utils.create_test_list_membership(test_list=sublist, test=subtest)
        models.Sublist.objects.create(parent=self.test_list, child=sublist, order=1)
        self.data['tests']['subtest'] = {'value': 123}
        response = self.client.post(self.create_url, self.data)
        assert response.status_code == status.HTTP_201_CREATED
        assert models.TestListInstance.objects.unreviewed().count() == 1
        assert models.TestInstance.objects.count() == self.ntests + 1
        assert models.TestInstance.objects.get(unit_test_info__test__slug="subtest").value == 123

    def test_create_no_work_completed(self):
        self.data['work_started'] = '2018-01-01 10:49:00'
        self.data.pop("work_completed")
        response = self.client.post(self.create_url, self.data)
        assert response.status_code == status.HTTP_201_CREATED

    def test_create_no_work_started(self):
        self.data.pop("work_started")
        response = self.client.post(self.create_url, self.data)
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_create_with_rtsqa(self):

        sl_utils.create_service_event_status(is_default=True)
        rtsqa = sl_utils.create_return_to_service_qa(unit_test_collection=self.utc)
        rtsqa_url = reverse("returntoserviceqa-detail", kwargs={'pk': rtsqa.pk})
        self.data['return_to_service_qa'] = rtsqa_url
        assert rtsqa.test_list_instance is None
        self.client.post(self.create_url, self.data)
        rtsqa.refresh_from_db()
        assert rtsqa.test_list_instance is not None

    def test_create_missing_test(self):
        self.data['tests'].pop("test1")
        response = self.client.post(self.create_url, self.data)
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_invalid_constant_value(self):
        models.Test.objects.filter(pk=self.t2.pk).update(type=models.CONSTANT, constant_value=99)
        self.data['tests']['test2']['value'] = 100
        response = self.client.post(self.create_url, self.data)
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_create_with_txt_attachments(self):
        self.data['attachments'] = [{'filename': 'test.txt', 'value': 'hello text', 'encoding': 'text'}]
        response = self.client.post(self.create_url, self.data)
        assert response.status_code == status.HTTP_201_CREATED
        tli = models.TestListInstance.objects.first()
        assert tli.attachment_set.count() == 1
        a = tli.attachment_set.first()
        assert a.finalized
        assert "uploads/testlistinstance" in a.attachment.path or "uploads\\testlistinstance" in a.attachment.path

    def test_create_with_b64_attachments(self):
        f = open(os.path.join(settings.PROJECT_ROOT, "qa", "static", "qa", "img", "tux.png"), 'rb')
        b64 = base64.b64encode(f.read()).decode()
        self.data['attachments'] = [{'filename': 'test.txt', 'value': b64, 'encoding': 'base64'}]
        response = self.client.post(self.create_url, self.data)
        assert response.status_code == status.HTTP_201_CREATED
        tli = models.TestListInstance.objects.first()
        assert tli.attachment_set.count() == 1
        a = tli.attachment_set.first()
        assert a.finalized
        assert "uploads/testlistinstance" in a.attachment.path or "uploads\\testlistinstance" in a.attachment.path

    def test_create_with_b64_attachments_invalid(self):
        f = open(os.path.join(settings.PROJECT_ROOT, "qa", "static", "qa", "img", "tux.png"), 'rb')
        b64 = str(base64.b64encode(f.read()))
        self.data['attachments'] = [{'filename': 'test.txt', 'value': b64, 'encoding': 'base64'}]
        response = self.client.post(self.create_url, self.data)
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_create_with_missing_attach_value(self):
        self.data['attachments'] = [{'filename': 'test.txt', 'encoding': 'base64'}]
        response = self.client.post(self.create_url, self.data)
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_create_composite(self):
        """
        Add a composite test to our test list.  Submitting without data
        included should result in it being calculated.
        """

        utils.create_test_list_membership(self.test_list, self.tc)
        response = self.client.post(self.create_url, self.data)
        assert response.status_code == status.HTTP_201_CREATED
        assert models.TestListInstance.objects.count() == 1
        assert models.TestInstance.objects.count() == self.ntests + 1
        tic = models.TestInstance.objects.get(unit_test_info__test=self.tc)
        assert tic.value == self.data['tests']['test1']['value'] + self.data['tests']['test2']['value']

    def test_create_composite_skipped_all_dependencies_comp_not_skipped(self):
        """
        Add a composite test to our test list.  Submitting with its dependencies
        skipped should result in an error and mention it is missing dependencies
        and needs to be skipped
        """

        utils.create_test_list_membership(self.test_list, self.tc)
        self.data['tests']['test1'] = {'value': None, 'skipped': True}
        self.data['tests']['test2'] = {'value': None, 'skipped': True}
        response = self.client.post(self.create_url, self.data)
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "missing dependencies" in response.json()['non_field_errors'][0]

    def test_create_composite_skipped_one_dependency_comp_not_skipped(self):
        """
        Add a composite test to our test list.  Submitting with one dependency
        skipped should result in an error and mention it is missing dependencies
        and needs to be skipped
        """

        utils.create_test_list_membership(self.test_list, self.tc)
        self.data['tests']['test1'] = {'value': None, 'skipped': True}
        response = self.client.post(self.create_url, self.data)
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "missing dependencies" in response.json()['non_field_errors'][0]

    def test_create_composite_skipped_all_dependencies_comp_skipped(self):
        """
        Add a composite test to our test list.  Submitting with one dependency
        skipped should result in an error and mention it is missing dependencies
        and needs to be skipped
        """

        utils.create_test_list_membership(self.test_list, self.tc)
        self.data['tests']['test1'] = {'value': None, 'skipped': True}
        self.data['tests']['test2'] = {'value': None, 'skipped': True}
        self.data['tests']['testc'] = {'skipped': True}
        response = self.client.post(self.create_url, self.data)
        assert response.status_code == status.HTTP_201_CREATED
        assert models.TestListInstance.objects.count() == 1
        assert models.TestInstance.objects.count() == self.ntests + 1
        tic = models.TestInstance.objects.get(unit_test_info__test=self.tc)
        assert tic.pass_fail == models.NOT_DONE

    def test_create_date_composite(self):
        """
        Add a date composite test to our test list.  Submitting without data
        included should result in it being calculated.
        """

        td1 = utils.create_test(name="test_date_1", test_type=models.DATE)
        td2 = utils.create_test(name="test_date_2", test_type=models.DATETIME)
        tcd = utils.create_test(name="test_date_c", test_type=models.COMPOSITE)
        tcd.calculation_procedure = "result = (test_date_2.date() - test_date_1).total_seconds()"
        tcd.save()
        for t in [td1, td2, tcd]:
            utils.create_test_list_membership(self.test_list, t)

        self.data['tests']['test_date_1'] = {'value': "2019-08-01"}
        self.data['tests']['test_date_2'] = {'value': "2019-08-02 23:45:00"}

        response = self.client.post(self.create_url, self.data)
        assert response.status_code == status.HTTP_201_CREATED
        assert models.TestListInstance.objects.count() == 1
        assert models.TestInstance.objects.count() == self.ntests + 3
        tic = models.TestInstance.objects.get(unit_test_info__test=tcd)
        assert tic.value == 86400

    def test_create_composite_invalid_proc(self):
        """
        An invalid calculation procedure should result in an error
        """

        self.tc.calculation_procedure = "1/0"
        self.tc.save()
        utils.create_test_list_membership(self.test_list, self.tc)
        response = self.client.post(self.create_url, self.data)
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_create_composite_non_finite_is_not_saved(self):
        """
        A composite that works out to NaN or infinity must be refused, not saved.

        The API saves composite values without the browser form's number
        check, so the composite calculation is the only thing standing between
        a NaN and the database (issue 929).
        """
        utils.create_test_list_membership(self.test_list, self.tc)
        for procedure in [
            'import numpy\nresult = numpy.float64(numpy.nan) * test1',
            'import numpy\nresult = numpy.log(test1 - 1)',
        ]:
            self.tc.calculation_procedure = procedure
            self.tc.save()
            response = self.client.post(self.create_url, self.data)
            assert response.status_code == status.HTTP_400_BAD_REQUEST, procedure
            assert 'has a result of' in response.content.decode()
            assert models.TestListInstance.objects.count() == 0

    def test_create_composite_with_user_attached(self):
        """
        Add a composite test to our test list.  Submitting without data
        included should result in it being calculated.
        """
        # FAILS on windows:
        #
        #   File "C:\home\code\qatrackplus\qatrack\attachments\models.py", line 50, in move_tmp_file
        #     os.rename(start_path, new_path)
        # PermissionError: [WinError 32] The process cannot access the file because it is being used by another process

        self.tc.calculation_procedure += ";UTILS.write_file('test_user_attached.txt', 'hello user')"
        self.tc.save()

        utils.create_test_list_membership(self.test_list, self.tc)
        response = self.client.post(self.create_url, self.data)
        assert response.status_code == status.HTTP_201_CREATED
        tic = models.TestInstance.objects.get(unit_test_info__test=self.tc)
        assert tic.attachment_set.count() == 1
        assert tic.attachment_set.first().finalized

    def test_create_composite_with_data(self):
        """
        Add a composite test to our test list.  Submitting with data
        that matches the calculated data should not result in error.
        """

        utils.create_test_list_membership(self.test_list, self.tc)
        data = self.data.copy()
        data['tests']['testc'] = {'value': 3}
        response = self.client.post(self.create_url, data)
        assert response.status_code == status.HTTP_201_CREATED
        assert models.TestListInstance.objects.count() == 1
        assert models.TestInstance.objects.count() == self.ntests + 1

    def test_create_composite_with_null_data(self):
        """
        Add a composite test to our test list.  Submitting with null data
        value should not result in error.
        """

        utils.create_test_list_membership(self.test_list, self.tc)
        data = self.data.copy()
        data['tests']['testc'] = {'value': ""}
        response = self.client.post(self.create_url, data)
        assert response.status_code == status.HTTP_201_CREATED
        data['tests']['testc'] = {'value': None}
        response = self.client.post(self.create_url, data)
        assert response.status_code == status.HTTP_201_CREATED

    def test_create_composite_with_comment(self):
        """
        Add a composite test to our test list.  Submitting with comment
        form composite test should result in comment being saved with composite test.
        """

        utils.create_test_list_membership(self.test_list, self.tc)
        data = self.data.copy()
        data['tests']['testc'] = {'comment': "hello testc"}
        response = self.client.post(self.create_url, data)
        assert response.status_code == status.HTTP_201_CREATED
        tic = models.TestInstance.objects.get(unit_test_info__test=self.tc)
        assert tic.value == self.data['tests']['test1']['value'] + self.data['tests']['test2']['value']
        assert tic.comment == "hello testc"

    def test_create_composite_with_invalid_data(self):
        """
        Add a composite test to our test list.  Submitting with data
        that does not match the calculated data should result in error.
        """

        utils.create_test_list_membership(self.test_list, self.tc)
        data = self.data.copy()
        data['tests']['testc'] = {'value': 999}
        response = self.client.post(self.create_url, data)
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert models.TestListInstance.objects.count() == 0
        assert models.TestInstance.objects.count() == 0

    def test_create_composite_invalid(self):
        """
        Add a composite test to our test list.  If composite can't be
        calculated correctly, test list instance should not be created.
        """
        utils.create_test_list_membership(self.test_list, self.tc)
        data = self.data.copy()
        data['tests'].pop('test1')
        response = self.client.post(self.create_url, self.data)
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert models.TestListInstance.objects.count() == 0

    def test_create_composite_with_constant(self):
        """
        Add a composite test which depends on a constant value to our test list.
        Test list instance should be created if constant value not provided.
        """
        models.Test.objects.filter(pk=self.t2.pk).update(type=models.CONSTANT, constant_value=99)

        utils.create_test_list_membership(self.test_list, self.tc)
        self.data['tests'].pop("test2")
        response = self.client.post(self.create_url, self.data)
        assert response.status_code == status.HTTP_201_CREATED
        tic = models.TestInstance.objects.get(unit_test_info__test=self.tc)
        assert tic.value == 1 + 99

    def test_create_composite_with_invalid_constant(self):
        """
        Add a composite test which depends on a constant value to our test list.
        Test list instance should not be created if constant value provided doesn't match expected value.
        """
        models.Test.objects.filter(pk=self.t2.pk).update(type=models.CONSTANT, constant_value=99)

        utils.create_test_list_membership(self.test_list, self.tc)
        self.data['tests']['test2'] = 100
        response = self.client.post(self.create_url, self.data)
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_create_with_date(self):
        """
        Add a date test. Resulting TestInstance should have date_value != None
        """
        utils.create_test_list_membership(self.test_list, self.tdate)
        today = datetime.date(2019, 11, 11)

        self.data['tests']['testdate'] = {'value': today.strftime("%Y-%m-%d")}

        response = self.client.post(self.create_url, self.data)
        assert response.status_code == status.HTTP_201_CREATED
        tic = models.TestInstance.objects.get(unit_test_info__test=self.tdate)
        assert tic.date_value == today

    def test_create_with_datetime(self):
        """
        Add a datetime test. Resulting TestInstance should have datetime_value != None
        """
        utils.create_test_list_membership(self.test_list, self.tdatetime)
        now = timezone.now()
        self.data['tests']['testdatetime'] = {
            'value': now.astimezone(ZoneInfo("America/Toronto")).strftime("%Y-%m-%d %H:%M:%S.%f")
        }
        response = self.client.post(self.create_url, self.data)
        assert response.status_code == status.HTTP_201_CREATED
        tic = models.TestInstance.objects.get(unit_test_info__test=self.tdatetime)
        assert tic.datetime_value == now

    def test_create_with_string_composite(self):
        """
        Add a composite test which depends on a constant value to our test list.
        Test list instance should be created if constant value not provided.
        """
        utils.create_test_list_membership(self.test_list, self.tsc)
        response = self.client.post(self.create_url, self.data)
        assert response.status_code == status.HTTP_201_CREATED
        tic = models.TestInstance.objects.get(unit_test_info__test=self.tsc)
        assert tic.string_value == "hello test three"

    def test_create_composite_of_composite(self):
        """
        Add a composite test which depends on another composite value to our test list.
        """

        tcc = utils.create_test(name="testcc", test_type=models.COMPOSITE)
        tcc.calculation_procedure = "result = 2*testc"
        tcc.save()
        utils.create_test_list_membership(self.test_list, self.tc)
        utils.create_test_list_membership(self.test_list, tcc)

        response = self.client.post(self.create_url, self.data)
        assert response.status_code == status.HTTP_201_CREATED
        assert models.TestListInstance.objects.count() == 1
        assert models.TestInstance.objects.count() == self.ntests + 2
        tic = models.TestInstance.objects.get(unit_test_info__test=self.tc)
        ticc = models.TestInstance.objects.get(unit_test_info__test=tcc)
        assert ticc.value == 2 * tic.value

    def test_create_composite_of_composite_string(self):
        """
        Add a string composite test which depends on another composite value to our test list.
        """

        tscc = utils.create_test(name="testscc", test_type=models.STRING_COMPOSITE)
        tscc.calculation_procedure = "result = 'composite of composite (%s)' % testsc"
        tscc.save()

        utils.create_test_list_membership(self.test_list, self.tsc)
        utils.create_test_list_membership(self.test_list, tscc)
        response = self.client.post(self.create_url, self.data)
        assert response.status_code == status.HTTP_201_CREATED
        tic = models.TestInstance.objects.get(unit_test_info__test=tscc)
        assert tic.string_value == "composite of composite (hello test three)"

    def test_file_upload(self):
        """
        Add a file upload test and ensure we can upload, process and have
        composite tests depend on it being processed correctly.
        """
        # FAILS on windows:
        #
        #   File "C:\home\code\qatrackplus\qatrack\attachments\models.py", line 50, in move_tmp_file
        #     os.rename(start_path, new_path)
        # PermissionError: [WinError 32] The process cannot access the file because it is being used by another process

        self.tsc.calculation_procedure = "result = file_upload['baz']['baz1']"
        self.tsc.save()
        utils.create_test_list_membership(self.test_list, self.tsc)

        upload = utils.create_test(name="file_upload", test_type=models.UPLOAD)
        upload.calculation_procedure = "import json; result=json.load(FILE)"
        upload.save()
        utils.create_test_list_membership(self.test_list, upload)

        upload_data = json.dumps({"foo": 1.2, "bar": [1, 2, 3, 4], "baz": {"baz1": "test"}}).encode()
        self.data['tests']['file_upload'] = {
            'value': base64.b64encode(upload_data),
            'filename': "tmp.json",
            'comment': "test comment",
        }
        response = self.client.post(self.create_url, self.data)
        assert response.status_code == status.HTTP_201_CREATED
        tic = models.TestInstance.objects.get(unit_test_info__test=self.tsc)
        assert tic.string_value == "test"
        tiu = models.TestInstance.objects.get(unit_test_info__test=upload)

        assert tiu.attachment_set.count() == 1
        assert tiu.attachment_set.first().finalized
        assert tiu.comment == "test comment"

    def test_file_upload_txt(self):
        """
        Add a file upload test and ensure we can upload raw text, process and have
        composite tests depend on it being processed correctly.
        """
        self.tsc.calculation_procedure = "result = file_upload['baz']['baz1']"
        self.tsc.save()
        utils.create_test_list_membership(self.test_list, self.tsc)

        upload = utils.create_test(name="file_upload", test_type=models.UPLOAD)
        upload.calculation_procedure = "import json; result=json.load(FILE)"
        upload.save()
        utils.create_test_list_membership(self.test_list, upload)

        upload_data = json.dumps({"foo": 1.2, "bar": [1, 2, 3, 4], "baz": {"baz1": "test"}}).encode()
        self.data['tests']['file_upload'] = {
            'value': upload_data,
            'filename': "tmp.json",
            'encoding': "text",
            'comment': "test comment",
        }
        response = self.client.post(self.create_url, self.data)
        assert response.status_code == status.HTTP_201_CREATED
        tic = models.TestInstance.objects.get(unit_test_info__test=self.tsc)
        assert tic.string_value == "test"
        tiu = models.TestInstance.objects.get(unit_test_info__test=upload)

        assert tiu.attachment_set.count() == 1
        assert tiu.attachment_set.first().finalized
        assert tiu.comment == "test comment"

    def test_file_upload_with_date_in_return(self):
        """
        If an upload test type returns a date object as part of its results,
        for another test to use, there should be no wrong type error returned
        """
        self.tsc.calculation_procedure = "result = file_upload['foo']"
        self.tsc.save()
        utils.create_test_list_membership(self.test_list, self.tsc)

        upload = utils.create_test(name="file_upload", test_type=models.UPLOAD)
        upload.calculation_procedure = "import datetime\nresult = {'foo': datetime.datetime.now()}"
        upload.save()
        utils.create_test_list_membership(self.test_list, upload)

        upload_data = json.dumps({"a": 1}).encode()
        self.data['tests']['file_upload'] = {
            'value': upload_data,
            'filename': "tmp.json",
            'encoding': "text",
            'comment': "test comment",
        }
        response = self.client.post(self.create_url, self.data)
        assert response.status_code == status.HTTP_201_CREATED

    def test_file_upload_no_filename(self):
        """
        Add a file upload test and ensure we can upload, process and have
        composite tests depend on it being processed correctly.
        """
        upload = utils.create_test(name="file_upload", test_type=models.UPLOAD)
        upload.calculation_procedure = "import json; result=json.load(FILE)"
        upload.save()
        utils.create_test_list_membership(self.test_list, upload)

        upload_data = json.dumps({"foo": 1.2, "bar": [1, 2, 3, 4], "baz": {"baz1": "test"}}).encode()
        self.data['tests']['file_upload'] = {
            'value': base64.b64encode(upload_data),
            'comment': "test comment",
        }
        response = self.client.post(self.create_url, self.data)
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_file_upload_not_b64(self):
        """
        A text upload without specifying text encoding should raise an error.
        """
        upload = utils.create_test(name="file_upload", test_type=models.UPLOAD)
        upload.calculation_procedure = "import json; result=json.load(FILE)"
        upload.save()
        utils.create_test_list_membership(self.test_list, upload)

        self.data['tests']['file_upload'] = {
            'filename': "tmp.txt",
            'value': 'not b64 encoded',
        }
        response = self.client.post(self.create_url, self.data)
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_file_upload_invalid_proc(self):
        """
        A text upload without specifying text encoding should raise an error.
        """
        upload = utils.create_test(name="file_upload", test_type=models.UPLOAD)
        upload.calculation_procedure = "1/0"
        upload.save()
        utils.create_test_list_membership(self.test_list, upload)

        self.data['tests']['file_upload'] = {
            'filename': "tmp.txt",
            'encoding': 'text',
            'value': 'text',
        }
        response = self.client.post(self.create_url, self.data)
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_file_upload_with_user_attached(self):
        """
        Add a file upload test and ensure we can upload, process and have
        composite tests depend on it being processed correctly.
        """
        # FAILS on windows:
        #
        #   File "C:\home\code\qatrackplus\qatrack\attachments\models.py", line 50, in move_tmp_file
        #     os.rename(start_path, new_path)
        # PermissionError: [WinError 32] The process cannot access the file because it is being used by another process

        self.tsc.calculation_procedure = "result = file_upload['baz']['baz1']"
        self.tsc.save()
        utils.create_test_list_membership(self.test_list, self.tsc)

        upload = utils.create_test(name="file_upload", test_type=models.UPLOAD)
        upload.calculation_procedure = "import json; result=json.load(FILE);"
        upload.calculation_procedure += "UTILS.write_file('test_user_attached.txt', 'hello user')"
        upload.save()
        utils.create_test_list_membership(self.test_list, upload)

        upload_data = json.dumps({"foo": 1.2, "bar": [1, 2, 3, 4], "baz": {"baz1": "test"}}).encode()
        self.data['tests']['file_upload'] = {
            'value': base64.b64encode(upload_data),
            'filename': "tmp.json",
        }
        response = self.client.post(self.create_url, self.data)
        assert response.status_code == status.HTTP_201_CREATED
        tic = models.TestInstance.objects.get(unit_test_info__test=self.tsc)
        assert tic.string_value == "test"
        tiu = models.TestInstance.objects.get(unit_test_info__test=upload)

        assert tiu.attachment_set.count() == 2
        for a in tiu.attachment_set.all():
            assert a.finalized

    def test_basic_edit(self):
        resp = self.client.post(self.create_url, self.data)
        new_data = {'tests': {'test1': {'value': 99}}}
        edit_resp = self.client.patch(resp.data['url'], new_data)
        assert edit_resp.status_code == 200
        assert models.TestInstance.objects.get(unit_test_info__test__slug="test1").value == 99

    def test_composite_edit(self):
        utils.create_test_list_membership(self.test_list, self.tc)
        resp = self.client.post(self.create_url, self.data)
        assert models.TestInstance.objects.get(unit_test_info__test__slug="testc").value == 3
        new_data = {'tests': {'test1': {'value': 99}, 'test2': {'value': 101}}}
        self.client.patch(resp.data['url'], new_data)
        assert models.TestInstance.objects.get(unit_test_info__test__slug="testc").value == 200

    def test_edit_work_completed(self):
        resp = self.client.post(self.create_url, self.data)
        new_data = {'work_completed': '2020-07-25 10:49:47'}
        edit_resp = self.client.patch(resp.data['url'], new_data)
        assert edit_resp.status_code == 200
        assert models.TestListInstance.objects.first().work_completed.year == 2020

    def test_edit_user_status(self):
        s2 = utils.create_status(name="user status", slug="user_status", is_default=False, requires_review=False)
        s2_url = reverse("testinstancestatus-detail", kwargs={'pk': s2.pk})
        resp = self.client.post(self.create_url, self.data)
        new_data = {'status': s2_url}
        edit_resp = self.client.patch(resp.data['url'], new_data)
        assert edit_resp.status_code == 200
        assert models.TestInstance.objects.filter(status=s2).count() == self.ntests
        assert models.TestListInstance.objects.all().count() == 1
        assert models.TestListInstance.objects.unreviewed().count() == 0

    def test_edit_wc_ws_error(self):
        resp = self.client.post(self.create_url, self.data)
        new_data = {
            'work_completed': '2020-07-25 10:49:47',
            'work_started': '2021-07-25 10:49:47',
        }
        edit_resp = self.client.patch(resp.data['url'], new_data)
        assert edit_resp.status_code == 400

    def test_different_editor(self):
        """
        If a test list is created, and then modified by a different user, the
        modified_by user should be set correctly.
        """

        resp = self.client.post(self.create_url, self.data)
        new_data = {'tests': {'test1': {'value': 99}}}
        self.client.logout()
        user = utils.create_user(uname="user2")
        self.client.force_authenticate(user=user)
        edit_resp = self.client.patch(resp.data['url'], new_data)
        assert edit_resp.status_code == 200
        tli = models.TestListInstance.objects.first()
        assert tli.created_by.username == "user"
        assert tli.modified_by.username == "user2"

    def test_edit_perms(self):
        """
        Check user with editing perms can edit tl
        If user has no edit perms, attempting to edit should return a 403.
        """

        resp = self.client.post(self.create_url, self.data)
        self.client.logout()
        user = utils.create_user(uname="user2", is_staff=False, is_superuser=False)
        user.user_permissions.add(Permission.objects.get(codename="change_testlistinstance"))
        self.client.force_authenticate(user=user)
        new_data = {'tests': {'test1': {'value': 99}}}
        edit_resp = self.client.patch(resp.data['url'], new_data)
        assert edit_resp.status_code == 200

    def test_no_edit_perms(self):
        """
        Check user without editing perms can not edit tl
        """

        resp = self.client.post(self.create_url, self.data)
        self.client.logout()
        user = utils.create_user(uname="user2", is_staff=False, is_superuser=False)
        self.client.force_authenticate(user=user)
        new_data = {'tests': {'test1': {'value': 99}}}
        edit_resp = self.client.patch(resp.data['url'], new_data)
        assert edit_resp.status_code == 403

    def test_tl_comments(self):
        self.data['comment'] = "test list comment"

        # origial comment
        resp = self.client.post(self.create_url, self.data)
        tli = models.TestListInstance.objects.first()
        assert tli.comments.first().comment == "test list comment"

        # add a comment with the edit and preserve  original
        new_data = {'comment': 'edit comment'}
        self.client.patch(resp.data['url'], new_data)
        assert tli.comments.count() == 2
        assert 'edit comment' in tli.comments.values_list("comment", flat=True)

    def test_comment_preserved(self):
        self.data['tests']['test1']['comment'] = 'original comment'
        resp = self.client.post(self.create_url, self.data)
        new_data = {'tests': {'test1': {'value': 99}}}
        edit_resp = self.client.patch(resp.data['url'], new_data)
        assert edit_resp.status_code == 200
        assert models.TestInstance.objects.get(unit_test_info__test__slug="test1").comment == "original comment"

    def test_comment_updated(self):
        self.data['tests']['test1']['comment'] = 'original comment'
        resp = self.client.post(self.create_url, self.data)
        new_data = {'tests': {'test1': {'value': 99, 'comment': 'new comment'}}}
        edit_resp = self.client.patch(resp.data['url'], new_data)
        assert edit_resp.status_code == 200
        assert models.TestInstance.objects.get(unit_test_info__test__slug="test1").comment == "new comment"

    def test_user_key_updated(self):
        self.data['user_key'] = "1234"
        resp = self.client.post(self.create_url, self.data)
        new_data = {'user_key': "5678"}
        edit_resp = self.client.patch(resp.data['url'], new_data)
        assert edit_resp.status_code == 200
        assert models.TestListInstance.objects.latest("pk").user_key == "5678"

    def test_skip_preserved(self):
        self.data['tests']['test1'] = {'skipped': True}
        resp = self.client.post(self.create_url, self.data)
        new_data = {'tests': {'test2': {'value': 99}}}
        self.client.patch(resp.data['url'], new_data)
        assert models.TestInstance.objects.get(unit_test_info__test__slug="test1").skipped

    def test_unskip(self):
        self.data['tests']['test1'] = {'skipped': True}
        resp = self.client.post(self.create_url, self.data)
        new_data = {'tests': {'test1': {'value': 99}}}
        self.client.patch(resp.data['url'], new_data)
        ti = models.TestInstance.objects.get(unit_test_info__test__slug="test1")
        assert not ti.skipped
        assert ti.value == 99

    def test_new_skip(self):
        resp = self.client.post(self.create_url, self.data)
        new_data = {'tests': {'test1': {'skipped': True}}}
        self.client.patch(resp.data['url'], new_data)
        ti = models.TestInstance.objects.get(unit_test_info__test__slug="test1")
        assert ti.skipped
        assert ti.value is None

    def test_complete_in_progress(self):
        self.data['in_progress'] = True
        resp = self.client.post(self.create_url, self.data)
        assert models.TestListInstance.objects.all().first().in_progress
        new_data = {'in_progress': False}
        self.client.patch(resp.data['url'], new_data)
        assert not models.TestListInstance.objects.all().first().in_progress

    # In Progress with blank tests (#661). The web form saves an In Progress
    # test list with blank tests as blank (not skipped) values, and so should
    # the API. Completing it later must still need every value.

    def test_in_progress_missing_test(self):
        self.data['in_progress'] = True
        self.data['tests'].pop("test1")
        response = self.client.post(self.create_url, self.data)
        assert response.status_code == status.HTTP_201_CREATED, response.content
        assert models.TestListInstance.objects.get().in_progress
        ti = models.TestInstance.objects.get(unit_test_info__test=self.t1)
        assert ti.value is None
        assert not ti.skipped
        assert ti.pass_fail == models.NOT_DONE

    def test_in_progress_blank_values(self):
        utils.create_test_list_membership(self.test_list, self.tdate, order=10)
        utils.create_test_list_membership(self.test_list, self.tdatetime, order=11)
        self.data['in_progress'] = True
        self.data['tests']['test1'] = {'value': None, 'comment': "to do"}
        self.data['tests']['test3'] = {'value': ""}
        self.data['tests']['test4'] = {'value': None}
        self.data['tests']['test5'] = {'value': ""}
        self.data['tests']['testdate'] = {'value': ""}
        self.data['tests']['testdatetime'] = {'value': None}
        response = self.client.post(self.create_url, self.data)
        assert response.status_code == status.HTTP_201_CREATED, response.content

        t1 = models.TestInstance.objects.get(unit_test_info__test=self.t1)
        assert t1.value is None and not t1.skipped and t1.comment == "to do"
        for t in (self.t3, self.t5):
            ti = models.TestInstance.objects.get(unit_test_info__test=t)
            assert ti.string_value == "" and not ti.skipped
        t4 = models.TestInstance.objects.get(unit_test_info__test=self.t4)
        assert t4.value is None and not t4.skipped
        tdate = models.TestInstance.objects.get(unit_test_info__test=self.tdate)
        assert tdate.date_value is None and not tdate.skipped
        tdatetime = models.TestInstance.objects.get(unit_test_info__test=self.tdatetime)
        assert tdatetime.datetime_value is None and not tdatetime.skipped
        # the values that were provided are still saved
        assert models.TestInstance.objects.get(unit_test_info__test=self.t2).value == 2

    def test_in_progress_blank_string_reaches_composite_as_empty_string(self):
        # the browser gives a procedure "" for a blank string test, not None,
        # so the result must not change when the test list is completed
        utils.create_test_list_membership(self.test_list, self.tsc)
        self.data['in_progress'] = True
        for blank in ({'value': ""}, None):
            models.TestListInstance.objects.all().delete()
            if blank is None:
                self.data['tests'].pop('test3')
            else:
                self.data['tests']['test3'] = blank
            response = self.client.post(self.create_url, self.data)
            assert response.status_code == status.HTTP_201_CREATED, response.content
            assert models.TestInstance.objects.get(unit_test_info__test=self.tsc).string_value == "hello "

        done = self.client.patch(response.data['url'], {'in_progress': False})
        assert done.status_code == status.HTTP_200_OK, done.content
        assert models.TestInstance.objects.get(unit_test_info__test=self.tsc).string_value == "hello "

    def test_in_progress_composite_with_blank_dependency(self):
        utils.create_test_list_membership(self.test_list, self.tc)
        self.data['in_progress'] = True
        self.data['tests'].pop("test1")
        response = self.client.post(self.create_url, self.data)
        assert response.status_code == status.HTTP_201_CREATED, response.content
        tic = models.TestInstance.objects.get(unit_test_info__test=self.tc)
        assert tic.value is None
        assert not tic.skipped

    # procedures that fail on a blank input in ways the #570 rule shows as errors
    FAILS_ON_BLANK = [
        "assert test1 is not None, 'enter test1'\nresult = test1 + test2",
        "result = test2 / (test1 or 0)",
        "if test1 is None:\n    raise ValueError('test1 is required')\nresult = test1 + test2",
    ]

    def test_in_progress_composite_failing_on_blank_dependency(self):
        """An In Progress save isn't refused because a composite can't cope with a blank input"""
        utils.create_test_list_membership(self.test_list, self.tc)
        self.data['in_progress'] = True
        self.data['tests'].pop("test1")
        for procedure in self.FAILS_ON_BLANK:
            self.tc.calculation_procedure = procedure
            self.tc.save()
            response = self.client.post(self.create_url, self.data)
            assert response.status_code == status.HTTP_201_CREATED, (procedure, response.content)
            tic = models.TestInstance.objects.filter(unit_test_info__test=self.tc).latest("pk")
            assert tic.value is None
            assert not tic.skipped

    def test_skipped_composite_failing_on_skipped_dependency(self):
        """Skipping an input and the composite that needs it is accepted, as it always was"""
        utils.create_test_list_membership(self.test_list, self.tc)
        self.data['tests']['test1'] = {'skipped': True}
        self.data['tests']['testc'] = {'skipped': True}
        for procedure in self.FAILS_ON_BLANK:
            self.tc.calculation_procedure = procedure
            self.tc.save()
            response = self.client.post(self.create_url, self.data)
            assert response.status_code == status.HTTP_201_CREATED, (procedure, response.content)
            tic = models.TestInstance.objects.filter(unit_test_info__test=self.tc).latest("pk")
            assert tic.value is None
            assert tic.skipped

    def test_unskipped_composite_error_with_skipped_dependency_is_returned(self):
        """A composite that isn't skipped gets its real error back, not a hint to skip it (#570)"""
        utils.create_test_list_membership(self.test_list, self.tc)
        self.tc.calculation_procedure = "result = test1 + tset2"
        self.tc.save()
        self.data['tests']['test1'] = {'skipped': True}
        response = self.client.post(self.create_url, self.data)
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "tset2" in response.json()['non_field_errors'][0]
        assert not models.TestListInstance.objects.exists()

    def test_composite_error_without_blank_dependency_still_refused_in_progress(self):
        utils.create_test_list_membership(self.test_list, self.tc)
        self.tc.calculation_procedure = "result = test1 + tset2"
        self.tc.save()
        self.data['in_progress'] = True
        response = self.client.post(self.create_url, self.data)
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "tset2" in response.json()['non_field_errors'][0]

    def test_in_progress_composite_value_still_refused(self):
        """
        A value sent for a composite test is refused whether or not the
        test list is In Progress, even when the composite can't be calculated
        yet: it must not be quietly dropped.
        """
        utils.create_test_list_membership(self.test_list, self.tc)
        self.data['in_progress'] = True
        self.data['tests'].pop("test1")
        self.data['tests']['testc'] = {'value': 5}
        response = self.client.post(self.create_url, self.data)
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "calculated automatically" in response.json()['non_field_errors'][0]
        assert not models.TestListInstance.objects.exists()

    def test_in_progress_blank_upload(self):
        upload = utils.create_test(name="file_upload", test_type=models.UPLOAD)
        upload.calculation_procedure = "import json; result=json.load(FILE)"
        upload.save()
        utils.create_test_list_membership(self.test_list, upload)
        self.data['in_progress'] = True
        response = self.client.post(self.create_url, self.data)
        assert response.status_code == status.HTTP_201_CREATED, response.content
        tiu = models.TestInstance.objects.get(unit_test_info__test=upload)
        assert tiu.attachment_set.count() == 0
        assert not tiu.skipped

        # completing it without the file is refused, not a server error
        edit_resp = self.client.patch(response.data['url'], {'in_progress': False})
        assert edit_resp.status_code == status.HTTP_400_BAD_REQUEST
        assert models.TestListInstance.objects.get().in_progress

    def test_in_progress_blank_upload_filled_in_later(self):
        """A file sent in a later edit is saved: its analysis, and the file itself"""
        self.tsc.calculation_procedure = "result = file_upload['baz']['baz1']"
        self.tsc.save()
        utils.create_test_list_membership(self.test_list, self.tsc)
        upload = utils.create_test(name="file_upload", test_type=models.UPLOAD)
        upload.calculation_procedure = "import json; result=json.load(FILE)"
        upload.save()
        utils.create_test_list_membership(self.test_list, upload)

        self.data['in_progress'] = True
        response = self.client.post(self.create_url, self.data)
        assert response.status_code == status.HTTP_201_CREATED, response.content

        content = {"baz": {"baz1": "test"}}
        new_data = {
            'tests': {
                'file_upload': {
                    'value': base64.b64encode(json.dumps(content).encode()).decode(),
                    'filename': "tmp.json",
                },
            },
        }
        edit_resp = self.client.patch(response.data['url'], new_data)
        assert edit_resp.status_code == status.HTTP_200_OK, edit_resp.content

        tiu = models.TestInstance.objects.get(unit_test_info__test=upload)
        assert tiu.attachment_set.count() == 1
        attachment = tiu.get_value()
        assert attachment.finalized
        assert tiu.string_value == str(attachment.pk)
        assert tiu.json_value == content
        assert models.TestInstance.objects.get(unit_test_info__test=self.tsc).string_value == "test"

        # so the test list can now be completed without sending the file again
        edit_resp = self.client.patch(response.data['url'], {'in_progress': False})
        assert edit_resp.status_code == status.HTTP_200_OK, edit_resp.content
        assert not models.TestListInstance.objects.get().in_progress
        tiu.refresh_from_db()
        assert tiu.attachment_set.count() == 1
        assert tiu.get_value().pk == attachment.pk
        assert tiu.json_value == content

    def test_edit_replaces_file_upload(self):
        """Sending a new file for an upload test replaces the saved file and its analysis"""
        self.tsc.calculation_procedure = "result = file_upload['baz']['baz1']"
        self.tsc.save()
        utils.create_test_list_membership(self.test_list, self.tsc)
        upload = utils.create_test(name="file_upload", test_type=models.UPLOAD)
        upload.calculation_procedure = "import json; result=json.load(FILE)"
        upload.save()
        utils.create_test_list_membership(self.test_list, upload)

        def upload_of(content):
            return {'value': base64.b64encode(json.dumps(content).encode()).decode(), 'filename': "tmp.json"}

        self.data['tests']['file_upload'] = upload_of({"baz": {"baz1": "first"}})
        response = self.client.post(self.create_url, self.data)
        assert response.status_code == status.HTTP_201_CREATED, response.content

        second = {"baz": {"baz1": "second"}}
        edit_resp = self.client.patch(response.data['url'], {'tests': {'file_upload': upload_of(second)}})
        assert edit_resp.status_code == status.HTTP_200_OK, edit_resp.content

        tiu = models.TestInstance.objects.get(unit_test_info__test=upload)
        assert tiu.attachment_set.count() == 1
        attachment = tiu.get_value()
        assert json.loads(attachment.attachment.read()) == second
        assert tiu.string_value == str(attachment.pk)
        assert tiu.json_value == second
        assert models.TestInstance.objects.get(unit_test_info__test=self.tsc).string_value == "second"

    def test_in_progress_empty_string_for_number_and_boolean(self):
        """A number or Boolean sent as "" is a blank while In Progress, as None is"""
        self.data['in_progress'] = True
        self.data['tests']['test1'] = {'value': ""}
        self.data['tests']['test4'] = {'value': ""}
        response = self.client.post(self.create_url, self.data)
        assert response.status_code == status.HTTP_201_CREATED, response.content
        for t in (self.t1, self.t4):
            ti = models.TestInstance.objects.get(unit_test_info__test=t)
            assert ti.value is None and not ti.skipped

    def test_edit_in_progress_clears_values(self):
        """Blanking a string, multiple choice or date test in an edit clears the saved value"""
        utils.create_test_list_membership(self.test_list, self.tdate, order=10)
        self.data['in_progress'] = True
        self.data['tests']['testdate'] = {'value': '2019-11-11'}
        resp = self.client.post(self.create_url, self.data)
        assert resp.status_code == status.HTTP_201_CREATED, resp.content

        blanks = {'test3': {'value': ""}, 'test5': {'value': None}, 'testdate': {'value': ""}}
        edit_resp = self.client.patch(resp.data['url'], {'tests': blanks})
        assert edit_resp.status_code == status.HTTP_200_OK, edit_resp.content
        assert models.TestInstance.objects.get(unit_test_info__test=self.t3).string_value == ""
        assert models.TestInstance.objects.get(unit_test_info__test=self.t5).string_value == ""
        assert models.TestInstance.objects.get(unit_test_info__test=self.tdate).date_value is None

    def test_empty_string_for_number_is_wrong_value_type(self):
        """A number sent as "" when not In Progress gets the usual error, not a composite's"""
        utils.create_test_list_membership(self.test_list, self.tc)
        self.data['tests']['test1'] = {'value': ""}
        response = self.client.post(self.create_url, self.data)
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        error = response.json()['non_field_errors'][0]
        assert "Wrong value type" in error
        assert "TypeError" not in error

    def test_in_progress_still_checks_provided_values(self):
        """A value that is provided must still be the right type"""
        self.data['in_progress'] = True
        self.data['tests']['test1'] = {'value': "not a number"}
        response = self.client.post(self.create_url, self.data)
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "Wrong value type" in response.json()['non_field_errors'][0]

    def test_not_in_progress_missing_test_still_fails(self):
        self.data['tests'].pop("test1")
        response = self.client.post(self.create_url, self.data)
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "Missing data for tests: test1" in response.json()['non_field_errors'][0]

    def test_not_in_progress_blank_value_still_fails(self):
        self.data['tests']['test1'] = {'value': None}
        response = self.client.post(self.create_url, self.data)
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "Wrong value type (number/string) for tests: test1" in response.json()['non_field_errors'][0]

    def test_complete_in_progress_requires_blank_values(self):
        self.data['in_progress'] = True
        self.data['tests'].pop("test1")
        resp = self.client.post(self.create_url, self.data)
        assert resp.status_code == status.HTTP_201_CREATED, resp.content

        edit_resp = self.client.patch(resp.data['url'], {'in_progress': False})
        assert edit_resp.status_code == status.HTTP_400_BAD_REQUEST
        assert models.TestListInstance.objects.get().in_progress

        edit_resp = self.client.patch(resp.data['url'], {'in_progress': False, 'tests': {'test1': {'value': 7}}})
        assert edit_resp.status_code == status.HTTP_200_OK, edit_resp.content
        assert not models.TestListInstance.objects.get().in_progress
        assert models.TestInstance.objects.get(unit_test_info__test=self.t1).value == 7

    def test_blank_boolean_refused_on_create(self):
        """A test list that isn't In Progress needs every Boolean answered or skipped"""
        for with_reference in (False, True):
            if with_reference:
                # this used to crash the pass/fail calculation (500)
                uti = models.UnitTestInfo.objects.get(test=self.t4, unit=self.unit)
                uti.reference = utils.create_reference(value=1, ref_type=models.BOOLEAN)
                uti.save()
            self.data['tests']['test4'] = {'value': None}
            resp = self.client.post(self.create_url, self.data)
            assert resp.status_code == status.HTTP_400_BAD_REQUEST, resp.content
            assert "test4" in str(resp.data)
            assert models.TestListInstance.objects.count() == 0

        self.data['tests']['test4'] = {'skipped': True}
        resp = self.client.post(self.create_url, self.data)
        assert resp.status_code == status.HTTP_201_CREATED, resp.content
        assert models.TestInstance.objects.get(unit_test_info__test=self.t4).skipped

    def test_complete_in_progress_blank_boolean_is_not_no(self):
        """
        A Boolean left blank while In Progress must not turn into "No" when
        the test list is completed without it. Completing is refused until
        the Boolean is answered or skipped, and the test stays blank rather
        than gaining an answer nobody gave.
        """
        self.data['in_progress'] = True
        self.data['tests'].pop("test4")
        resp = self.client.post(self.create_url, self.data)
        assert resp.status_code == status.HTTP_201_CREATED, resp.content

        complete_resp = self.client.patch(resp.data['url'], {'in_progress': False})
        assert complete_resp.status_code == status.HTTP_400_BAD_REQUEST, complete_resp.content
        assert "test4" in str(complete_resp.data)
        assert models.TestInstance.objects.get(unit_test_info__test=self.t4).value is None
        assert models.TestListInstance.objects.get().in_progress

        complete_resp = self.client.patch(resp.data['url'], {'in_progress': False, 'tests': {'test4': {'value': True}}})
        assert complete_resp.status_code == status.HTTP_200_OK, complete_resp.content
        assert models.TestInstance.objects.get(unit_test_info__test=self.t4).value == 1

    def test_complete_in_progress_blank_boolean_with_reference(self):
        """A blank Boolean with a reference used to crash the pass/fail calculation"""
        uti = models.UnitTestInfo.objects.get(test=self.t4, unit=self.unit)
        uti.reference = utils.create_reference(value=1, ref_type=models.BOOLEAN)
        uti.save()
        self.data['in_progress'] = True
        self.data['tests'].pop("test4")
        resp = self.client.post(self.create_url, self.data)
        assert resp.status_code == status.HTTP_201_CREATED, resp.content

        complete_resp = self.client.patch(resp.data['url'], {'in_progress': False})
        assert complete_resp.status_code == status.HTTP_400_BAD_REQUEST, complete_resp.content
        assert models.TestListInstance.objects.get().in_progress

    def test_edit_in_progress_keeps_skipped(self):
        """A skipped test the edit doesn't resend stays skipped, with its comment"""
        self.data['in_progress'] = True
        self.data['tests']['test1'] = {'skipped': True, 'comment': 'beam off'}
        resp = self.client.post(self.create_url, self.data)
        assert resp.status_code == status.HTTP_201_CREATED, resp.content

        edit_resp = self.client.patch(resp.data['url'], {'tests': {'test2': {'value': 9}}})
        assert edit_resp.status_code == status.HTTP_200_OK, edit_resp.content
        ti = models.TestInstance.objects.get(unit_test_info__test=self.t1)
        assert ti.skipped
        assert ti.comment == 'beam off'

    def test_edit_in_progress_keeps_blanks(self):
        self.data['in_progress'] = True
        self.data['tests'].pop("test1")
        self.data['tests'].pop("test4")
        resp = self.client.post(self.create_url, self.data)
        assert resp.status_code == status.HTTP_201_CREATED, resp.content

        edit_resp = self.client.patch(resp.data['url'], {'in_progress': True, 'tests': {'test2': {'value': 9}}})
        assert edit_resp.status_code == status.HTTP_200_OK, edit_resp.content
        assert models.TestInstance.objects.get(unit_test_info__test=self.t2).value == 9
        assert models.TestInstance.objects.get(unit_test_info__test=self.t1).value is None
        assert models.TestInstance.objects.get(unit_test_info__test=self.t4).value is None

    def test_complete_unscheduled(self):
        self.data['include_for_scheduling'] = True
        resp = self.client.post(self.create_url, self.data)
        assert models.TestListInstance.objects.all().first().include_for_scheduling
        new_data = {'include_for_scheduling': False}
        self.client.patch(resp.data['url'], new_data)
        assert not models.TestListInstance.objects.all().first().include_for_scheduling

    def test_complete_unscheduled_due_dates(self):
        utils.create_test_list_instance(
            unit_test_collection=self.utc, work_completed=timezone.now() - timezone.timedelta(days=10)
        )
        self.utc.refresh_from_db()
        expected_due_date = self.utc.due_date

        self.data['include_for_scheduling'] = False
        # Local wall-clock time at midday, for the reason given in
        # qa/tests/test_views.py::TestPerformQA::test_perform_unscheduled. This path does
        # not currently fail - DRF resolves an ambiguous hour to the DST side instead of
        # refusing it, which Django's own form does not - so the string is the same shape
        # for the same reason rather than because this test was seen to break.
        yesterday = timezone.localtime(timezone.now()) - timezone.timedelta(days=1)
        self.data['work_completed'] = yesterday.replace(hour=12, minute=0).strftime("%Y-%m-%d %H:%M")
        self.data['work_started'] = self.data['work_completed']
        self.client.post(self.create_url, self.data)

        # unscheduled so should be same due date
        self.utc.refresh_from_db()
        assert self.utc.due_date.date() == expected_due_date.date()

    def test_no_put(self):
        """All updates should be via patch"""
        resp = self.client.post(self.create_url, self.data)
        new_data = {'tests': {'test1': {'value': 1}}}
        edit_resp = self.client.put(resp.data['url'], new_data)
        assert edit_resp.status_code == 405

    def test_utc_due_date_updated_on_create(self):
        assert self.utc.due_date is None
        self.client.post(self.create_url, self.data)
        self.utc.refresh_from_db()
        assert self.utc.due_date is not None

    def test_utc_due_date_updated_on_edit(self):
        self.data['work_completed'] = '2019-07-25 10:49:47'
        resp = self.client.post(self.create_url, self.data)
        self.utc.refresh_from_db()
        new_data = {'work_completed': '2020-07-25 10:49:47'}
        edit_resp = self.client.patch(resp.data['url'], new_data)
        assert edit_resp.status_code == 200
        self.utc.refresh_from_db()
        assert self.utc.due_date.year == 2020

    def test_edit_with_file_upload(self):
        """
        Ensure making a simple edit to a tli with an text upload test succeeds.
        """
        # FAILS on windows:
        #
        #   File "C:\home\code\qatrackplus\qatrack\attachments\models.py", line 50, in move_tmp_file
        #     os.rename(start_path, new_path)
        # PermissionError: [WinError 32] The process cannot access the file because it is being used by another process

        self.tsc.calculation_procedure = "result = file_upload['baz']['baz1']"
        self.tsc.save()
        utils.create_test_list_membership(self.test_list, self.tsc)

        upload = utils.create_test(name="file_upload", test_type=models.UPLOAD)
        upload.calculation_procedure = "import json; result=json.load(FILE)"
        upload.save()
        utils.create_test_list_membership(self.test_list, upload)

        upload_data = json.dumps({"foo": 1.2, "bar": [1, 2, 3, 4], "baz": {"baz1": "test"}}).encode()
        self.data['tests']['file_upload'] = {
            'value': base64.b64encode(upload_data),
            'filename': "tmp.json",
            'comment': "test comment",
        }
        resp = self.client.post(self.create_url, self.data)
        new_data = {'tests': {'test1': {'value': 99}}}
        edit_resp = self.client.patch(resp.data['url'], new_data)
        assert edit_resp.status_code == 200
        tic = models.TestInstance.objects.get(unit_test_info__test=self.tsc)
        assert tic.string_value == "test"

    def test_edit_with_text_file_upload(self):
        """
        Ensure making a simple edit to a tli with an upload test succeeds.
        """
        # FAILS on windows:
        #
        #   File "C:\home\code\qatrackplus\qatrack\attachments\models.py", line 52, in move_tmp_file
        #     os.rename(start_path, new_path)
        # PermissionError: [WinError 32] The process cannot access the file because it is being used by another process

        self.tsc.calculation_procedure = "result = file_upload['baz']['baz1']"
        self.tsc.save()
        utils.create_test_list_membership(self.test_list, self.tsc)

        upload = utils.create_test(name="file_upload", test_type=models.UPLOAD)
        upload.calculation_procedure = "import json; result=json.load(FILE)"
        upload.save()
        utils.create_test_list_membership(self.test_list, upload)

        upload_data = {"foo": 1.2, "bar": [1, 2, 3, 4], "baz": {"baz1": "test"}}
        upload_data['baz']['baz1'] = "edited content"
        self.data['tests']['file_upload'] = {
            'value': json.dumps(upload_data),
            'encoding': 'text',
            'filename': "tmp.json",
            'comment': "test comment",
        }
        resp = self.client.post(self.create_url, self.data)
        tiu = models.TestInstance.objects.get(unit_test_info__test=upload)
        original = tiu.attachment_set.get()
        new_data = {'tests': {'test1': {'value': 99}}}
        edit_resp = self.client.patch(resp.data['url'], new_data)
        assert edit_resp.status_code == 200
        tic = models.TestInstance.objects.get(unit_test_info__test=self.tsc)
        assert tic.string_value == "edited content"
        # an edit that doesn't send the file again keeps the original file
        tiu.refresh_from_db()
        assert tiu.attachment_set.get() == original

    def test_edit_with_file_upload_and_user_attached(self):
        """
        Ensure making a simple edit to a tli with an upload test succeeds.
        """
        # FAILS on windows:
        #
        #   File "C:\home\code\qatrackplus\qatrack\attachments\models.py", line 50, in move_tmp_file
        #     os.rename(start_path, new_path)
        # PermissionError: [WinError 32] The process cannot access the file because it is being used by another process

        self.tsc.calculation_procedure = "result = file_upload['baz']['baz1']"
        self.tsc.save()
        utils.create_test_list_membership(self.test_list, self.tsc)

        upload = utils.create_test(name="file_upload", test_type=models.UPLOAD)
        upload.calculation_procedure = "import json; result=json.load(FILE);"
        upload.calculation_procedure += "UTILS.write_file('test_user_attached.txt', 'hello user')"
        upload.save()
        utils.create_test_list_membership(self.test_list, upload)

        upload_data = json.dumps({"foo": 1.2, "bar": [1, 2, 3, 4], "baz": {"baz1": "test"}}).encode()
        self.data['tests']['file_upload'] = {
            'value': base64.b64encode(upload_data),
            'filename': "tmp.json",
            'comment': "test comment",
        }
        resp = self.client.post(self.create_url, self.data)
        tiu = models.TestInstance.objects.get(unit_test_info__test=upload)
        assert tiu.attachment_set.count() == 2
        new_data = {'tests': {'test1': {'value': 99}}}
        edit_resp = self.client.patch(resp.data['url'], new_data)
        assert edit_resp.status_code == 200
        tic = models.TestInstance.objects.get(unit_test_info__test=self.tsc)
        assert tic.string_value == "test"
        tiu.refresh_from_db()
        assert tiu.attachment_set.count() == 2

    def test_edit_with_rtsqa(self):

        resp = self.client.post(self.create_url, self.data)
        sl_utils.create_service_event_status(is_default=True)
        rtsqa = sl_utils.create_return_to_service_qa(unit_test_collection=self.utc)
        rtsqa_url = reverse("returntoserviceqa-detail", kwargs={'pk': rtsqa.pk})
        new_data = {'return_to_service_qa': rtsqa_url}
        assert rtsqa.test_list_instance is None
        self.client.patch(resp.data['url'], new_data)
        rtsqa.refresh_from_db()
        assert rtsqa.test_list_instance is not None

    def test_edit_with_new_attachments(self):

        self.data['attachments'] = [{'filename': 'test.txt', 'value': 'hello text', 'encoding': 'text'}]
        resp = self.client.post(self.create_url, self.data)
        tli = models.TestListInstance.objects.first()
        assert tli.attachment_set.count() == 1
        new_data = {'attachments': [{'filename': 'test.txt', 'value': 'hello text', 'encoding': 'text'}]}
        self.client.patch(resp.data['url'], new_data)
        tli.refresh_from_db()
        assert tli.attachment_set.count() == 2

    def test_create_unique(self):
        self.data['user_key'] = "1234"
        response = self.client.post(self.create_url, self.data)
        assert response.status_code == status.HTTP_201_CREATED
        assert models.TestListInstance.objects.latest("pk").user_key == "1234"

        response = self.client.post(self.create_url, self.data)
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "test list instance with this User Key already exists." in response.json()['user_key']


class TestPerformTestListCycleAPI(APITestCase):

    def setUp(self):

        self.unit = utils.create_unit()
        self.test_list1 = utils.create_test_list("test list 1")
        self.test_list2 = utils.create_test_list("test list 2")
        self.test_list_cycle = utils.create_cycle([self.test_list1, self.test_list2], "test list cycle")

        self.t1 = utils.create_test(name="test1")
        self.t2 = utils.create_test(name="test2")

        utils.create_test_list_membership(self.test_list1, self.t1)
        utils.create_test_list_membership(self.test_list2, self.t2)

        self.utc = utils.create_unit_test_collection(test_collection=self.test_list_cycle, unit=self.unit)

        self.create_url = reverse('testlistinstance-list')
        self.utc_url = reverse("unittestcollection-detail", kwargs={'pk': self.utc.pk})

        self.day1_data = {
            'unit_test_collection': self.utc_url,
            'work_completed': '2019-07-25 10:49:47',
            'work_started': '2019-07-25 10:49:00',
            'tests': {
                'test1': {
                    'value': 1
                }
            },
            'day': 0,
        }
        self.day2_data = self.day1_data.copy()
        self.day2_data['day'] = 1
        self.day2_data['tests'] = {'test2': {'value': 2}}

        self.client.login(username="user", password="password")
        self.status = utils.create_status()

    def test_create_day_2(self):
        response = self.client.post(self.create_url, self.day2_data)
        assert response.status_code == status.HTTP_201_CREATED
        assert models.TestListInstance.objects.unreviewed().count() == 1
        tli = models.TestListInstance.objects.first()
        assert tli.testinstance_set.values_list('value', flat=True)[0] == 2
        assert tli.test_list_id == self.test_list2.id
        assert tli.day == self.day2_data['day']

    def test_create_day_1(self):
        response = self.client.post(self.create_url, self.day1_data)
        assert response.status_code == status.HTTP_201_CREATED
        assert models.TestListInstance.objects.unreviewed().count() == 1
        tli = models.TestListInstance.objects.first()
        assert tli.testinstance_set.values_list('value', flat=True)[0] == 1
        assert tli.test_list_id == self.test_list1.id
        assert tli.day == 0

    def test_create_no_day(self):
        """If no day is supplied, an error should be returned"""
        del self.day1_data['day']
        response = self.client.post(self.create_url, self.day1_data)
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_create_invalid_day(self):
        """If incorrect day is supplied, an error should be returned"""
        self.day1_data['day'] = 'foo'
        response = self.client.post(self.create_url, self.day1_data)
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_create_over_range_day(self):
        """If day is supplied but out of range, an error should be returned"""
        self.day1_data['day'] = 2
        response = self.client.post(self.create_url, self.day1_data)
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_create_under_range_day(self):
        """If day is supplied but out of range, an error should be returned"""
        self.day1_data['day'] = -1
        response = self.client.post(self.create_url, self.day1_data)
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def _add_cycle_day_composite(self, test_list, name):
        tc = utils.create_test(name=name, test_type=models.COMPOSITE)
        tc.calculation_procedure = 'result = META["cycle_day"]'
        tc.save()
        utils.create_test_list_membership(test_list, tc)
        return tc

    def test_composite_cycle_day_is_one_based(self):
        """
        META["cycle_day"] must match what the browser gives a composite test,
        which is 1-based (#808). The API's own 'day' key stays 0-based.
        """
        tc1 = self._add_cycle_day_composite(self.test_list1, "cycleday1")
        tc2 = self._add_cycle_day_composite(self.test_list2, "cycleday2")

        response = self.client.post(self.create_url, self.day1_data)
        assert response.status_code == status.HTTP_201_CREATED
        assert models.TestInstance.objects.get(unit_test_info__test=tc1).value == 1

        response = self.client.post(self.create_url, self.day2_data)
        assert response.status_code == status.HTTP_201_CREATED
        assert models.TestInstance.objects.get(unit_test_info__test=tc2).value == 2

    def test_composite_cycle_day_is_one_based_on_edit(self):
        """Editing a cycle's test list instance recalculates with the same 1-based day (#808)"""
        tc2 = self._add_cycle_day_composite(self.test_list2, "cycleday2")
        response = self.client.post(self.create_url, self.day2_data)
        assert response.status_code == status.HTTP_201_CREATED
        edit_resp = self.client.patch(response.data['url'], {'tests': {'test2': {'value': 5}}})
        assert edit_resp.status_code == status.HTTP_200_OK
        assert models.TestInstance.objects.get(unit_test_info__test=tc2).value == 2


class TestSkippedUploadAPI(APITestCase):
    """An upload test that is skipped has no file to process (#661)"""

    def setUp(self):
        self.unit = utils.create_unit()
        self.test_list = utils.create_test_list("test list")
        self.t1 = utils.create_test(name="test1")
        self.upload = utils.create_test(name="file_upload", test_type=models.UPLOAD)
        self.upload.calculation_procedure = "import json; result=json.load(FILE)"
        self.upload.save()
        for order, t in enumerate([self.t1, self.upload]):
            utils.create_test_list_membership(self.test_list, t, order=order)

        frequency = utils.create_frequency(name="daily")
        self.utc = utils.create_unit_test_collection(
            test_collection=self.test_list, unit=self.unit, frequency=frequency
        )
        self.create_url = reverse('testlistinstance-list')
        self.utc_url = reverse("unittestcollection-detail", kwargs={'pk': self.utc.pk})
        upload_data = json.dumps({"foo": 1.2}).encode()
        self.data = {
            'unit_test_collection': self.utc_url,
            'work_completed': '2019-07-25 10:49:47',
            'work_started': '2019-07-25 10:49:00',
            'tests': {
                'test1': {'value': 1},
                'file_upload': {'value': base64.b64encode(upload_data), 'filename': "tmp.json"},
            },
        }
        self.client.login(username="user", password="password")
        self.status = utils.create_status()

    def tearDown(self):
        for a in Attachment.objects.all():
            if os.path.isfile(a.attachment.path):
                a.attachment.close()
                os.remove(a.attachment.path)

    def upload_ti(self):
        return models.TestInstance.objects.get(unit_test_info__test=self.upload)

    def make_instance(self, skipped, in_progress=False):
        """
        An instance whose upload test has no file, as the browser saves it
        when the upload is skipped (skipped=True) or left blank while In
        Progress (skipped=False).
        """
        resp = self.client.post(self.create_url, self.data)
        assert resp.status_code == status.HTTP_201_CREATED, resp.content
        ti = self.upload_ti()
        for a in ti.attachment_set.all():
            if os.path.isfile(a.attachment.path):
                os.remove(a.attachment.path)
            a.delete()
        ti.skipped = skipped
        ti.value = None
        ti.string_value = ""
        ti.json_value = ""
        ti.comment = "no film today" if skipped else ""
        ti.save()
        models.TestListInstance.objects.update(in_progress=in_progress)
        return resp.data['url']

    def test_unrelated_edit_keeps_skipped_upload(self):
        """Edit another test, don't resend the skipped upload"""
        url = self.make_instance(skipped=True)
        edit_resp = self.client.patch(url, {'tests': {'test1': {'value': 99}}})
        assert edit_resp.status_code == status.HTTP_200_OK, edit_resp.content
        ti = self.upload_ti()
        assert ti.skipped
        assert ti.comment == "no film today"
        assert ti.attachment_set.count() == 0
        assert models.TestInstance.objects.get(unit_test_info__test=self.t1).value == 99

    def test_unrelated_edit_keeps_skipped_upload_in_progress(self):
        url = self.make_instance(skipped=True, in_progress=True)
        edit_resp = self.client.patch(url, {'tests': {'test1': {'value': 99}}})
        assert edit_resp.status_code == status.HTTP_200_OK, edit_resp.content
        assert self.upload_ti().skipped

    def test_complete_blank_upload_by_skipping(self):
        """Complete an In Progress instance by skipping the blank upload"""
        url = self.make_instance(skipped=False, in_progress=True)
        edit_resp = self.client.patch(url, {'in_progress': False, 'tests': {'file_upload': {'skipped': True}}})
        assert edit_resp.status_code == status.HTTP_200_OK, edit_resp.content
        ti = self.upload_ti()
        assert ti.skipped
        assert ti.attachment_set.count() == 0
        assert not models.TestListInstance.objects.get().in_progress

    def test_skip_blank_upload_while_in_progress(self):
        url = self.make_instance(skipped=False, in_progress=True)
        edit_resp = self.client.patch(url, {'tests': {'file_upload': {'skipped': True}}})
        assert edit_resp.status_code == status.HTTP_200_OK, edit_resp.content
        assert self.upload_ti().skipped

    def test_create_with_skipped_upload(self):
        """Same root cause on create: an upload can't be skipped in a POST either"""
        self.data['tests']['file_upload'] = {'skipped': True}
        resp = self.client.post(self.create_url, self.data)
        assert resp.status_code == status.HTTP_201_CREATED, resp.content
        ti = self.upload_ti()
        assert ti.skipped
        assert ti.attachment_set.count() == 0

    def test_api_only_blank_upload_then_skip_then_unrelated_edit(self):
        """Every step through the API: blank while In Progress, skip to complete, then edit another test"""
        self.data['in_progress'] = True
        self.data['tests'].pop('file_upload')
        resp = self.client.post(self.create_url, self.data)
        assert resp.status_code == status.HTTP_201_CREATED, resp.content
        url = resp.data['url']

        skip = {'in_progress': False, 'tests': {'file_upload': {'skipped': True, 'comment': 'no film today'}}}
        edit_resp = self.client.patch(url, skip)
        assert edit_resp.status_code == status.HTTP_200_OK, edit_resp.content
        ti = self.upload_ti()
        assert ti.skipped and ti.comment == 'no film today'
        assert not models.TestListInstance.objects.get().in_progress

        edit_resp = self.client.patch(url, {'tests': {'test1': {'value': 99}}})
        assert edit_resp.status_code == status.HTTP_200_OK, edit_resp.content
        ti = self.upload_ti()
        assert ti.skipped and ti.comment == 'no film today'
        assert ti.attachment_set.count() == 0
        assert models.TestInstance.objects.get(unit_test_info__test=self.t1).value == 99

    def test_skipped_upload_feeding_composite(self):
        """A composite that reads the skipped upload is saved when it is skipped too"""
        tsc = utils.create_test(name="testsc", test_type=models.STRING_COMPOSITE)
        tsc.calculation_procedure = "result = file_upload['foo']"
        tsc.save()
        utils.create_test_list_membership(self.test_list, tsc, order=5)

        self.data['tests']['file_upload'] = {'skipped': True}
        self.data['tests']['testsc'] = {'skipped': True}
        resp = self.client.post(self.create_url, self.data)
        assert resp.status_code == status.HTTP_201_CREATED, resp.content
        assert self.upload_ti().skipped
        assert models.TestInstance.objects.get(unit_test_info__test=tsc).skipped

        edit_resp = self.client.patch(resp.data['url'], {'tests': {'test1': {'value': 99}}})
        assert edit_resp.status_code == status.HTTP_200_OK, edit_resp.content
        assert self.upload_ti().skipped

    def test_unskip_by_sending_file(self):
        """A skipped upload can still be given a file later"""
        url = self.make_instance(skipped=True)
        upload_data = json.dumps({"foo": 3.4}).encode()
        new = {'tests': {'file_upload': {'value': base64.b64encode(upload_data), 'filename': "tmp.json"}}}
        edit_resp = self.client.patch(url, new)
        assert edit_resp.status_code == status.HTTP_200_OK, edit_resp.content
        assert not self.upload_ti().skipped

    def test_not_skipped_upload_still_needs_filename(self):
        """The existing error is unchanged for an upload that isn't skipped"""
        self.data['tests']['file_upload'].pop('filename')
        resp = self.client.post(self.create_url, self.data)
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert "missing the filename field" in resp.json()['non_field_errors'][0]

        self.data['tests']['file_upload'] = {'skipped': False}
        resp = self.client.post(self.create_url, self.data)
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert "missing the filename field" in resp.json()['non_field_errors'][0]
