import logging

from django.conf import settings
from django.utils import timezone
from django_q.models import Schedule
from django_q.tasks import schedule

from qatrack.qatrack_core.email import send_email_to_users
from qatrack.qatrack_core.models import ScheduledDelivery
from qatrack.qatrack_core.tasks import (
    qatrack_task_wrapper,
    run_periodic_scheduler,
)
from qatrack.reports.models import ReportSchedule
from qatrack.reports.reports import CONTENT_TYPES

logger = logging.getLogger('django-q2')


@qatrack_task_wrapper
def run_reports():
    """Should run every 15 minutes at HH:07:30, HH:22:30, HH:37:30, HH:52:30"""

    run_periodic_scheduler(
        ReportSchedule, "run_reports", schedule_report, time_field="time", recurrence_field="schedule"
    )


@qatrack_task_wrapper
def schedule_report(s, send_time):

    logger.info("Scheduling ReportSchedule %s (report %s) for %s" % (s.id, s.report_id, send_time))
    # Named after the schedule, not the report: a report's schedule can be deleted and set up again
    # while the old one's send is still queued, and the two must not share a name.
    name = "Send %s %d %s" % (s._meta.object_name, s.id, send_time.isoformat())
    schedule(
        "qatrack.reports.tasks.send_report",
        s.id,
        name,
        name=name,
        schedule_type=Schedule.ONCE,
        repeats=1,
        next_run=send_time,
        task_name=name,
    )


@qatrack_task_wrapper
def send_report(schedule_id, task_name=""):

    logger.info("Attempting Send of ReportSchedule %s" % schedule_id)

    s = ReportSchedule.objects.filter(id=schedule_id).first()
    if s:
        recipients = s.recipients()
        if not recipients:
            logger.info("Send of ReportSchedule %s requested, but no recipients" % schedule_id)
            return
    else:
        logger.info("Send of ReportSchedule %s requested, but no such ReportSchedule exists" % schedule_id)
        return

    claim = ScheduledDelivery.claim(s, task_name)
    if claim is None:
        return

    rendered = False
    try:
        # The claim is finished on leaving this block, before last_sent is saved, so a failure
        # saving last_sent can't lose the record that the email went out.
        with claim:
            fname, attach = s.report.render(user=s.created_by)
            rendered = True
            _send_report_email(claim, s, recipients, fname, attach, schedule_id, task_name)
    finally:
        if rendered:
            s.last_sent = timezone.now()
            s.save()


def _send_report_email(claim, s, recipients, fname, attach, schedule_id, task_name):

    try:
        # Set as soon as the email has gone, so an error after this (a timeout, say) can't release
        # the claim and let a retry send it again.
        claim.sent = send_email_to_users(
            recipients,
            "reports/email.html",
            context={
                'report': s.report,
                "report_schedule": s
            },
            subject_template="reports/email_subject.txt",
            text_template="reports/email.txt",
            attachments=[(fname, attach, CONTENT_TYPES[s.report.report_format])],
        )
        logger.info("Sent ReportSchedule %s (report %s) at %s" % (schedule_id, s.report_id, timezone.now()))
        try:
            Schedule.objects.get(name=task_name).delete()
        except:  # noqa: E722  # pragma: nocover
            logger.exception("Unable to delete Schedule.name = %s after successful send" % task_name)
    except:  # noqa: E722  # pragma: nocover
        logger.exception(
            "Error sending email for ReportSchedule %s (report %s) at %s." % (schedule_id, s.report_id, timezone.now())
        )
        fail_silently = getattr(settings, "EMAIL_FAIL_SILENTLY", True)
        if not fail_silently:
            raise
