from braces.views import LoginRequiredMixin
from django.contrib.contenttypes.models import ContentType
from django.forms.utils import timezone
from django.http import HttpResponseRedirect
from django.template.loader import get_template
from django.urls import resolve, reverse
from django.utils.html import format_html_join
from django.utils.safestring import mark_safe
from django.utils.translation import gettext as _
from django.views.generic import CreateView, DetailView
from listable.views import (
    DATE_RANGE,
    LAST_MONTH,
    LAST_WEEK,
    SELECT_MULTI,
    SELECT_MULTI_FROM_MULTI,
    TEXT,
    TODAY,
    YESTERDAY,
    BaseListableView,
)

from qatrack.issue_tracker import forms as i_forms
from qatrack.issue_tracker import models as i_models


class IssueCreate(LoginRequiredMixin, CreateView):

    model = i_models.Issue
    # form_class = AuthorForm
    template_name = 'issue_tracker/issue_form.html'
    form_class = i_forms.IssueForm

    def form_valid(self, form):

        self.get_context_data()

        issue = form.save(commit=False)
        issue.user_submitted_by = self.request.user
        issue.datetime_submitted = timezone.now()
        issue.issue_status = i_models.IssueStatus.objects.get(order=0)
        issue.save()
        issue.issue_tags.set(form.cleaned_data['issue_tags'])

        return HttpResponseRedirect(reverse('issue_list'))

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        colours = {}
        for c in i_models.IssuePriority.objects.all():
            colours[c.id] = c.colour
        context['colours'] = colours
        tags = {}
        for t in i_models.IssueTag.objects.all():
            tags[t.id] = [t.name, t.description]
        context['tags'] = tags
        return context


class IssueDetails(LoginRequiredMixin, DetailView):

    model = i_models.Issue
    # form_class = AuthorForm
    template_name = 'issue_tracker/issue_details.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['now'] = timezone.now()
        ct = ContentType.objects.get(app_label='issue_tracker', model='issue').id
        context['ct'] = ct

        colours = {}
        for c in i_models.IssuePriority.objects.all():
            colours[c.id] = c.colour
        context['colours'] = colours

        return context


class IssueList(BaseListableView):
    model = i_models.Issue
    template_name = 'issue_tracker/issue_list.html'
    paginate_by = 50

    order_by = ['-datetime_submitted']
    kwarg_filters = None
    multi_separator = '<span class="padding-0-10">|</span>'

    fields = (
        'actions', 'pk', 'issue_type__name', 'issue_priority__name', 'user_submitted_by__username', 'description',
        'datetime_submitted', 'issue_tags__name', 'issue_status__name'
    )

    headers = {
        'actions': _('Actions'),
        'pk': _('ID'),
        'issue_type__name': _('Type'),
        'issue_priority__name': _('Priority'),
        'user_submitted_by__username': _('Submitted By'),
        'description': _('Description'),
        'datetime_submitted': _('Submitted'),
        'issue_tags__name': _('Tags'),
        'issue_status__name': _('Status')
    }

    widgets = {
        'actions': None,
        'pk': TEXT,
        'issue_type__name': SELECT_MULTI,
        'issue_priority__name': SELECT_MULTI,
        'user_submitted_by__username': SELECT_MULTI,
        'description': TEXT,
        'datetime_submitted': DATE_RANGE,
        'issue_tags__name': SELECT_MULTI_FROM_MULTI,
        'issue_status__name': SELECT_MULTI
    }

    search_fields = {
        'actions': False,
    }

    order_fields = {'actions': False, 'datetime_submitted': 'datetime_submitted', 'issue_tags__name': False}

    date_ranges = {'datetime_submitted': (TODAY, YESTERDAY, LAST_WEEK, LAST_MONTH)}

    select_related = ('issue_type', 'issue_priority', 'user_submitted_by', 'issue_status')

    prefetch_related = ('issue_tags',)

    def get_icon(self):
        return 'fa-bug'

    def get_page_title(self, f=None):
        if not f:
            return _('All Issues')

    def get_context_data(self, *args, **kwargs):
        context = super().get_context_data(*args, **kwargs)
        current_url = resolve(self.request.path_info).url_name
        context['view_name'] = current_url
        context['icon'] = self.get_icon()
        f = self.request.GET.get('f', False)
        context['kwargs'] = {'f': f} if f else {}
        context['page_title'] = self.get_page_title(f)

        return context

    def actions(self, i):
        template = get_template('issue_tracker/table_context_issue_actions.html')
        mext = reverse('issue_list')
        c = {'i': i, 'request': self.request, 'next': mext}
        return template.render(c)

    def datetime_submitted(self, i):
        template = get_template('service_log/table_context/table_context_datetime.html')
        c = {'datetime': i.datetime_submitted}
        return template.render(c)

    def issue_priority__name(self, i):
        template = get_template('issue_tracker/table_context_issue_priority.html')
        c = {'issue_priority': i.issue_priority, 'request': self.request}
        return template.render(c)

    def issue_status__name(self, i):
        template = get_template('issue_tracker/table_context_issue_status.html')
        c = {'issue_status': i.issue_status, 'request': self.request}
        return template.render(c)

    def issue_tags__name(self, i):
        # listable escapes a many-valued column after joining it, separator included, so join the escaped names here
        # and mark the cell safe.
        return format_html_join(mark_safe(self.multi_separator), '{}', ((t.name,) for t in i.issue_tags.all()))

    def description(self, i):
        template = get_template('issue_tracker/table_context_issue_description.html')
        c = {'description': i.description, 'request': self.request}
        return template.render(c)
