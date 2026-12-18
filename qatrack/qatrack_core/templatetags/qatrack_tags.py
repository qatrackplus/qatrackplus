import ast
import json
import logging
import re

from django import template
from django.conf import settings
from django.core.cache import cache
from django.template.loader import get_template
from django.utils import formats, timezone
from django.utils.html import avoid_wrapping
from django.utils.translation import gettext as _
from django.utils.translation import ngettext

from qatrack.qatrack_core.dates import format_as_time, format_datetime
from qatrack.qatrack_core.utils import file_uri as _file_uri
from qatrack.service_log import models as sl_models

logger = logging.getLogger('qatrack')
register = template.Library()

# ServiceLog pks whose unreadable extra_info has been logged, so a page that shows one warns once per process.
_unreadable_extra_info_logged = set()


def read_extra_info(raw, expect=dict, log=None):
    """A ServiceLog's `extra_info`, as a dict (or a list, for return-to-service changes); `expect` may be a tuple.

    New entries are JSON (`ServiceLogManager` writes `json.dumps`), so that is tried first: `literal_eval` would read
    JSON's escaped emoji as two broken halves. Entries restored from a `dumpdata` made before #938 are Python reprs,
    since `JSONField` serialised with `str()`, e.g. `{'status_change': {'old': 'x', 'new': 'y'}}`. They stay in the
    database after the restore, so the `literal_eval` branch stays. (They used to be read by swapping `'` for `"`, which
    any apostrophe broke, and the page answered 500.)

    Returns None when the value cannot be read at all, so a caller can say the detail is unavailable rather than show a
    string or an empty record. `log`, the ServiceLog, names the entry in the warning.
    """
    if isinstance(raw, dict | list):
        return raw if isinstance(raw, expect) else None
    if not raw:
        return expect() if not isinstance(expect, tuple) else expect[0]()
    for parse in (json.loads, ast.literal_eval):
        try:
            parsed = parse(raw)
        except (ValueError, SyntaxError, TypeError):
            continue
        if isinstance(parsed, expect):
            return parsed
    key = getattr(log, 'pk', None)
    if key is None or key not in _unreadable_extra_info_logged:
        if key is not None:
            _unreadable_extra_info_logged.add(key)
        names = ' or '.join(t.__name__ for t in (expect if isinstance(expect, tuple) else (expect,)))
        logger.warning(
            "Could not read ServiceLog %s's extra_info as a %s; showing the entry without its detail.", key, names
        )
    return None


def parse_extra_info(raw, expect=dict, log=None):
    """`read_extra_info`, with an empty `expect()` for a value that cannot be read."""
    parsed = read_extra_info(raw, expect, log)
    return expect() if parsed is None else parsed


@register.filter(name='file_uri')
def file_uri(path):
    """Turn a filesystem path into a valid `file://` URI.

    Used by the PDF templates for their stylesheet and logo links. See
    `qatrack_core.utils.file_uri` for why string concatenation is not enough.
    """
    return _file_uri(path)


@register.filter(name='addcss')
def addcss(field, css):
    return field.as_widget(attrs={"class": css})


@register.filter(name='addplaceholder')
def addplaceholder(field, placeholder=None):
    if placeholder is None:
        if hasattr(field, 'verbose_name'):
            return field.as_widget(attrs={'placeholder': field.verbose_name})
        v_name = field.name.replace('_', ' ').title()
        return field.as_widget(attrs={'placeholder': v_name})
    else:
        return field.as_widget(attrs={'placeholder': placeholder})


@register.filter(name='addcss_addplaceholder')
def addcss_addplaceholder(field, css):
    if hasattr(field, 'verbose_name'):
        return field.as_widget(attrs={'placeholder': field.verbose_name, 'class': css})
    v_name = re.sub(r'\d', '', field.name.replace('_', ' ').title())
    return field.as_widget(attrs={'placeholder': v_name, 'class': css})


@register.filter(name='hideinput')
def hideinput(field):
    return field.as_widget(attrs={'type': 'hidden'})


@register.filter(name='disableinput')
def disableinput(field):
    return field.as_widget(attrs={'disabled': 'disabled'})


@register.filter
def lookup(d, key):
    return d.get(key)


@register.simple_tag(name='render_status_tag')
def render_status_tag(status_name):
    status = sl_models.ServiceEventStatus.objects.get(name=status_name)
    return '<span class="label smooth-border" style="border-color: %s;">%s</span>' % (status.colour, status_name)


@register.filter(name='get_user_name')
def get_user_name(user):
    if user is not None:
        full_name = user.get_full_name()
        return full_name if full_name else user.username
    return ''


@register.simple_tag(name='render_log')
def render_log(service_log, user, link=True, show_rtsqa=False):
    today = timezone.now().date()
    if service_log.datetime.date() == today:
        if timezone.now() - service_log.datetime < timezone.timedelta(hours=1):
            minutes = int(
                (timezone.now() - service_log.datetime).total_seconds() / 60
            )
            datetime_display = ngettext(
                '%(minutes)d minute ago',
                '%(minutes)d minutes ago',
                minutes
            ) % {'minutes': minutes}
        else:
            datetime_display = format_as_time(service_log.datetime)
    elif service_log.datetime.date() == today - timezone.timedelta(days=1):
        datetime_display = '%s %s' % (_('Yesterday'), format_as_time(service_log.datetime))
    else:
        datetime_display = format_datetime(service_log.datetime)

    context = {
        'instance': service_log,
        'datetime_display': datetime_display,
        'user': get_user_name(service_log.user),
        'can_view': user.has_perm('service_log.view_serviceevent') and service_log.service_event.is_active and link,
        'show_rtsqa': show_rtsqa
    }
    if service_log.log_type == sl_models.NEW_SERVICE_EVENT:

        return get_template('service_log/log_service_event_new.html').render(context)

    elif service_log.log_type == sl_models.MODIFIED_SERVICE_EVENT:

        extra_info = parse_extra_info(service_log.extra_info, log=service_log)

        context['extra_info'] = extra_info
        return get_template('service_log/log_service_event_modified.html').render(context)

    elif service_log.log_type == sl_models.STATUS_SERVICE_EVENT:

        extra_info = parse_extra_info(service_log.extra_info, log=service_log)

        context['extra_info'] = extra_info
        # An entry whose detail cannot be read renders with "?" for the statuses, not a 500
        change = extra_info.get('status_change')
        change = change if isinstance(change, dict) else {}
        old_status, new_status = change.get('old', '?'), change.get('new', '?')
        colours = cache.get(settings.CACHE_SERVICE_STATUS_COLOURS) or {}

        status_old_colour = colours.get(old_status)
        context['old_status_tag'] = '<span class="label smooth-border" style="border-color: %s;">%s</span>' % (
            status_old_colour, old_status
        ) if status_old_colour is not None else old_status

        status_new_colour = colours.get(new_status)
        context['new_status_tag'] = '<span class="label smooth-border" style="border-color: %s;">%s</span>' % (
            status_new_colour, new_status
        ) if status_new_colour is not None else new_status
        context['new_status_colour'] = status_new_colour

        return get_template('service_log/log_service_event_status.html').render(context)

    elif service_log.log_type == sl_models.CHANGED_RTSQA:

        extra_info = read_extra_info(service_log.extra_info, expect=list, log=service_log)

        # An unreadable entry must not render as "All Deleted", which only a recorded empty list means
        context['extra_info_unreadable'] = extra_info is None
        context['extra_info'] = extra_info or []
        return get_template('service_log/log_rtsqa.html').render(context)

    elif service_log.log_type == sl_models.DELETED_SERVICE_EVENT:

        extra_info = parse_extra_info(service_log.extra_info, log=service_log)

        context['extra_info'] = extra_info
        return get_template('service_log/log_service_event_deleted.html').render(context)


@register.filter(is_safe=True)
def filesizeformat(bytes_):
    """
    Format the value like a 'human-readable' file size (i.e. 13 KB, 4.1 MB,
    102 bytes, etc.).

    NOTE: Temporarily here to patch an error raised with Python 3.7+ complaining about
    bytes_ being a float instead of an int.
    """
    try:
        bytes_ = int(float(bytes_))
    except (TypeError, ValueError, UnicodeDecodeError):
        value = ngettext("%(size)d byte", "%(size)d bytes", 0) % {'size': 0}
        return avoid_wrapping(value)

    def filesize_number_format(value):
        return formats.number_format(round(value, 1), 1)

    KB = 1 << 10
    MB = 1 << 20
    GB = 1 << 30
    TB = 1 << 40
    PB = 1 << 50

    negative = bytes_ < 0
    if negative:
        bytes_ = -bytes_  # Allow formatting of negative numbers.

    if bytes_ < KB:
        value = ngettext("%(size)d byte", "%(size)d bytes", bytes_) % {'size': bytes_}
    elif bytes_ < MB:
        value = _("%s KB") % filesize_number_format(bytes_ / KB)
    elif bytes_ < GB:
        value = _("%s MB") % filesize_number_format(bytes_ / MB)
    elif bytes_ < TB:
        value = _("%s GB") % filesize_number_format(bytes_ / GB)
    elif bytes_ < PB:
        value = _("%s TB") % filesize_number_format(bytes_ / TB)
    else:
        value = _("%s PB") % filesize_number_format(bytes_ / PB)

    if negative:
        value = "-%s" % value
    return avoid_wrapping(value)
