from django.test import RequestFactory, TestCase
from django.urls import reverse
from django.utils import timezone

from qatrack.issue_tracker import models as i_models
from qatrack.issue_tracker import views as i_views
from qatrack.qa.tests import utils as qa_utils


class TestIssueListTags(TestCase):
    """An issue's tags render with their separator, and the tag names stay escaped."""

    def setUp(self):
        self.user = qa_utils.create_user(is_superuser=True)
        self.issue = i_models.Issue.objects.create(
            issue_type=i_models.IssueType.objects.create(name='Bug'),
            issue_priority=i_models.IssuePriority.objects.create(name='Low', colour='rgba(0,0,0,1)'),
            issue_status=i_models.IssueStatus.objects.create(name='New', colour='rgba(0,0,0,1)'),
            user_submitted_by=self.user,
            description='An issue',
            datetime_submitted=timezone.now(),
        )
        self.issue.issue_tags.add(
            i_models.IssueTag.objects.create(name='tag-one'),
            i_models.IssueTag.objects.create(name='<b>two</b>'),
        )
        self.view = i_views.IssueList()
        self.view.request = RequestFactory().get(reverse('issue_list'))
        self.view.request.user = self.user

    def test_tags_render_with_their_separator(self):
        cell = self.view.format_col('issue_tags__name', self.issue)
        assert '<span class="padding-0-10">|</span>' in cell
        assert 'tag-one' in cell
        assert '&lt;span' not in cell

    def test_tag_names_stay_escaped(self):
        cell = self.view.format_col('issue_tags__name', self.issue)
        assert '&lt;b&gt;two&lt;/b&gt;' in cell
        assert '<b>' not in cell
