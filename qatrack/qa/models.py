import re
import sys

import black
from django.apps import apps
from django.conf import settings
from django.contrib.auth.models import Group, User
from django.contrib.contenttypes.fields import GenericForeignKey, GenericRelation
from django.contrib.contenttypes.models import ContentType
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models
from django.db.models import Count, Q, QuerySet
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _l
from django_comments.models import Comment
from mptt.managers import TreeManager
from mptt.models import MPTTModel, TreeForeignKey
from recurrence.fields import RecurrenceField

from qatrack.qa import utils
from qatrack.qa.testpack import TestPackMixin
from qatrack.qatrack_core import scheduling
from qatrack.qatrack_core.dates import format_as_date, format_datetime
from qatrack.qatrack_core.fields import JSONField
from qatrack.qatrack_core.scheduling import RecurrenceFieldMixin, SchedulingMixin
from qatrack.units.models import Unit

# All available test types
BOOLEAN = "boolean"
NUMERICAL = "numerical"
SIMPLE = "simple"
WRAPAROUND = "wraparound"
CONSTANT = "constant"
COMPOSITE = "composite"
MULTIPLE_CHOICE = "multchoice"
STRING = "string"
UPLOAD = "upload"
STRING_COMPOSITE = "scomposite"
DATE = "date"
DATETIME = "datetime"

NUMERICAL_TYPES = (COMPOSITE, CONSTANT, SIMPLE, WRAPAROUND)
STRING_TYPES = (STRING, STRING_COMPOSITE, MULTIPLE_CHOICE)
DATE_TYPES = (DATE, DATETIME)
COMPOSITE_TYPES = (
    COMPOSITE,
    STRING_COMPOSITE,
)
DATE_TYPES = (
    DATE,
    DATETIME,
)
CALCULATED_TYPES = (
    UPLOAD,
    COMPOSITE,
    STRING_COMPOSITE,
)
NO_SKIP_REQUIRED_TYPES = (
    COMPOSITE,
    CONSTANT,
    STRING_COMPOSITE,
)

TEST_TYPE_CHOICES = (
    (BOOLEAN, "Boolean"),
    (SIMPLE, "Simple Numerical"),
    (WRAPAROUND, "Wraparound"),
    (MULTIPLE_CHOICE, "Multiple Choice"),
    (CONSTANT, "Constant"),
    (COMPOSITE, "Composite"),
    (DATE, "Date"),
    (DATETIME, "Date & Time"),
    (STRING, "String"),
    (STRING_COMPOSITE, "String Composite/JSON"),
    (UPLOAD, "File Upload"),
)

# tolerance types
ABSOLUTE = "absolute"
PERCENT = "percent"

TOL_TYPE_CHOICES = (
    (ABSOLUTE, "Absolute"),
    (PERCENT, "Percentage"),
    (MULTIPLE_CHOICE, "Multiple Choice"),
)

# reference types
REF_TYPE_CHOICES = (
    (NUMERICAL, "Numerical"),
    (BOOLEAN, "Yes / No"),
)

# pass fail choices
NOT_DONE = "not_done"
OK = "ok"
TOLERANCE = "tolerance"
ACTION = "action"
NO_TOL = "no_tol"

ACT_HIGH = "act_high"
ACT_LOW = "act_low"
TOL_HIGH = "tol_high"
TOL_LOW = "tol_low"

status_displays = settings.TEST_STATUS_DISPLAY
NOT_DONE_DISP = status_displays.get("not_done", _l("Not Done"))
OK_DISP = status_displays.get("ok", _l("OK"))
TOL_DISP = status_displays.get("tolerance", _l("Tolerance"))
ACT_DISP = status_displays.get("action", _l("Action"))
NO_TOL_DISP = status_displays.get("no_tol", _l("No Tol Set"))

PASS_FAIL_CHOICES = (
    (NOT_DONE, NOT_DONE_DISP),
    (OK, OK_DISP),
    (TOLERANCE, TOL_DISP),
    (ACTION, ACT_DISP),
    (NO_TOL, NO_TOL_DISP),
)
PASS_FAIL_CHOICES_DISPLAY = dict(PASS_FAIL_CHOICES)

EPSILON = 1E-10

re_255 = '([0-9]|[1-9][0-9]|1[0-9][0-9]|2[0-4][0-9]|25[0-5])'
color_re = re.compile(r'^rgba\(' + re_255 + ',' + re_255 + ',' + re_255 + r',(0(\.[0-9][0-9]?)?|1)\)$')
validate_color = RegexValidator(color_re, _l('Enter a valid color.'), 'invalid')

#  A collection of the permissions most relevant to QATrack+
def sees_all_collections(user):
    """Should this user see UnitTestCollections regardless of their groups?

    `visible_to` narrowing is a *convenience* for users who belong to groups, not
    an authorisation boundary.  Filtering on `user.groups.all()` alone means a
    user in no groups sees nothing -- including a superuser, who should see
    everything.  `qa.can_review_non_visible_tli` is the permission that already
    expresses the exemption; its verbose name is "Can view tli and utc not
    visible to user's groups".  Superusers hold it implicitly.
    """
    return user.has_perm("qa.can_review_non_visible_tli")


def visible_groups_for(user):
    """Groups to narrow `visible_to` by, or None to not narrow at all."""
    return None if sees_all_collections(user) else user.groups.all()


PERMISSIONS = (
    (
        'Admin',
        ((
            'auth.change_group',
            _l("Can change groups"),
            _l("Allow user to change group permissions"),
        ),),
    ),
    (
        'Performing',
        (
            (
                'qa.add_testlistinstance',
                _l("Can add test list instance"),
                _l("Allow user to perform test lists and continue in-progress lists"),
            ),
            (
                'qa.can_choose_frequency',
                _l("Choose QC by frequency or category"),
                _l("Allows user to pre-emptively filter test lists based on frequency or category."),
            ),
            (
                'qa.can_view_ref_tol',
                _l("Can view refs and tols"),
                _l("Makes reference and tolerance values visible when performing a test list."),
            ),
            (
                'qa.can_view_history',
                _l("Can view test history"),
                _l("Makes test history visible when performing a test list."),
            ),
            (
                'qa.can_skip_without_comment',
                _l("Can skip without comment"),
                _l("Allow a user to skip tests with adding a comment"),
            ),
            (
                'qa.can_override_date',
                _l("Can override date"),
                _l("Allow a user to override the work_completed date"),
            ),
            (
                'qa.can_perform_subset',
                _l("Can perform subset of tests"),
                _l("Allow a user to filter tests to perform  based on a tests category"),
            ),
            (
                'qa.change_testlistinstance',
                _l("Can edit prior test results"),
                _l("Allow a user to edit already completed test results"),
            ),
            (
                'qa.can_save_in_progress',
                _l("Can save test lists in progress"),
                _l("Can save test lists with the 'In Progress' flag set"),
            ),
        ),
    ),
    (
        _l("Review & Analysis"),
        ((
            'qa.can_view_completed',
            _l("Can view previously completed instances"),
            _l("Allow a user to view previous test list results"),
        ), (
            'qa.can_view_overview',
            _l("Can view program overview"),
            _l("Allows a user to view the overall program status"),
        ), (
            'qa.can_review',
            _l("Can review tests"),
            _l("Allows a user to perform review & approval functions"),
        ), (
            'qa.can_view_charts',
            _l("Can chart test history"),
            _l("Gives user the ability to view and create charts of historical test results"),
        ), (
            'qa.can_review_own_tests',
            _l("Can review self-performed tests"),
            _l("Allows a user to perform review & approval functions on self-performed tests"),
        ), (
            'qa.can_review_non_visible_tli',
            _l("Can review non visible test list instances"),
            _l("Allows a user to review test list instances that are not visible to any of their groups"),
        )),
    ),
    (
        _l("Reports"),
        (
            (
                'reports.can_run_reports',
                _l("Can Run Reports"),
                _l("Gives user the ability to run reports that others have created"),
            ),
            (
                'reports.can_create_reports',
                _l("Can Create Reports"),
                _l("Gives user the ability to create and run reports"),
            ),
            (
                'reports.can_run_sql_reports',
                _l("Can Run SQL Reports"),
                _l("Gives user the ability to run SQL queries that others have created"),
            ),
            (
                'reports.can_create_sql_reports',
                _l("Can Create SQL Reports"),
                _l("Gives user the ability to create and run raw SQL queries on your data"),
            ),
        ),
    ),
)

PERMISSIONS += ((
    _l("Service Log"), (
        (
            'service_log.perform_returntoserviceqa',
            _l("Can perform Return To Service QC"),
            _l("Allow user to perform QC linked to service events."),
        ),
        (
            'service_log.view_returntoserviceqa',
            _l("Can view existing Return To Service QC"),
            _l("Allow user to view QC linked to service events."),
        ),
        (
            'service_log.add_serviceevent',
            _l("Can create service event"),
            _l("Allows user to create new service events."),
        ),
        (
            'service_log.view_serviceevent',
            _l("Can view service events"),
            _l("Allows user to view existing service events."),
        ),
        (
            'service_log.review_serviceevent',
            _l("Can review service events"),
            _l("Allows user to change status of service events "
               "to statuses with \'is review required = false\'."),
        ),
        (
            'parts.add_part',
            _l("Can add part"),
            _l("Allow user to enter new parts."),
        ),
        (
            'parts.view_part',
            _l("Can view parts"),
            _l("Allow user to view existing parts"),
        ),
        (
            'parts.add_partused',
            _l("Can Add Part Used"),
            _l("Allow user to add parts used in service events"),
        ),
    )
),)

PERMISSIONS += ((
    _l("Faults"),
    (
        (
            'faults.view_fault',
            _l("Can View Faults"),
            _l("Gives user the ability to view machine faults"),
        ),
        (
            'faults.add_fault',
            _l("Can Add Faults"),
            _l("Gives user the ability to log machine faults"),
        ),
        (
            'faults.change_fault',
            _l("Can Change Faults"),
            _l("Gives user the ability to edit machine fault records"),
        ),
        (
            'faults.delete_fault',
            _l("Can Delete Faults"),
            _l("Gives user the ability to delete machine fault records"),
        ),
        (
            'faults.can_review',
            _l("Can Review Faults"),
            _l("Gives user the ability to review machine fault records"),
        ),
    ),
),)


def black_target_versions():
    """The Python versions to let black parse a calculation procedure as.

    This was pinned to 3.6-3.9, and black refuses to *parse* syntax newer than
    the newest target it is given. So a composite test whose procedure used a
    `match` statement (3.10) or a `type` alias (3.12) could not be saved at all -
    `clean_calculation_procedure()` reported "Calculation procedure invalid:
    Cannot parse for target version Python 3.9" - although QATrack+ runs on 3.12
    and would have executed it happily.

    Following the running interpreter keeps the check honest in the other
    direction too: what black accepts here is what this Python can compile, which
    is what `perform.py` asks of the procedure later. Simply dropping the pin
    would accept syntax from any version black knows, moving the failure from a
    clear message at save time to a traceback while someone is performing QC.

    An empty set is black's own default and means "infer from the source", which
    is the right fallback if this interpreter is newer than anything the
    installed black has heard of.
    """
    version = getattr(black.TargetVersion, "PY3%d" % sys.version_info.minor, None)
    return {version} if version is not None else set()


def default_autoreviewruleset():
    return AutoReviewRuleSet.objects.filter(is_default=True).first()


def generate_autoreviewruleset_cache():
    rulesets = AutoReviewRuleSet.objects.prefetch_related("rules")
    cache_val = {}
    for ruleset in rulesets:
        cache_val[ruleset.id] = {rule.pass_fail: rule.status for rule in ruleset.rules.all()}
    return cache_val


def update_autoreviewruleset_cache():
    cache_val = generate_autoreviewruleset_cache()
    cache.set(settings.CACHE_AUTOREVIEW_RULESETS, cache_val)
    return cache_val


def autoreviewruleset_cache(rule_id):
    cache_val = cache.get(settings.CACHE_AUTOREVIEW_RULESETS)
    if cache_val is None or rule_id not in cache_val:
        cache_val = update_autoreviewruleset_cache()

    return cache_val[rule_id]


def set_active_unit_test_collections_for_unit_cache(unit: Unit) -> QuerySet:
    """Set the cached queryset for active unit test collections for a unit"""
    qs = UnitTestCollection.objects.filter(unit=unit, active=True).order_by('name')
    cache.set(settings.CACHE_ACTIVE_UTCS_FOR_UNIT_.format(unit.id), qs)
    return qs


def get_active_unit_test_collections_for_unit(unit: Unit) -> QuerySet:
    """Return cached queryset of active unit test collections for a specific unit"""
    uf_cache = cache.get(settings.CACHE_ACTIVE_UTCS_FOR_UNIT_.format(unit.id))
    return uf_cache or set_active_unit_test_collections_for_unit_cache(unit)


class FrequencyManager(models.Manager):
    """Provides a convenience method for grabbing available convenience slug/names"""

    def frequency_choices(self):
        return self.get_queryset().values_list("slug", "name")

    def get_by_natural_key(self, slug):
        return self.get(slug=slug)


class Frequency(RecurrenceFieldMixin, models.Model):
    """Frequencies for performing QC tasks with configurable due dates"""
    id = models.AutoField(primary_key=True, verbose_name=("ID"))

    name = models.CharField(verbose_name=_l("Name"), max_length=50, unique=True, help_text=_l("Display name for this frequency"))

    slug = models.SlugField(
        verbose_name=_l("Slug"),
        max_length=50,
        unique=True,
        help_text=_l("Unique identifier made of lowercase characters and underscores for this frequency")
    )

    recurrences = RecurrenceField(
        verbose_name=_l("Recurrences"),
        help_text=_l("Define the recurrence rules for this frequency"),
        default="",
    )

    nominal_interval = models.PositiveIntegerField(
        verbose_name=_l("Normal Interval"),
        editable=False,
        help_text=_l("Nominal number of days between test completions (for internal ordering purposes)")
    )

    window_start = models.PositiveIntegerField(
        verbose_name=_l("QC Window Start"),
        null=True,
        blank=True,
        help_text=_l(
            "Number of days before a Test List is due that its QC Window starts. "
            "QC performed prior to the QC window start will not cause a change in due date. "
            "Leave blank to use the classical 'offset' method where the due date is advanced "
            "every time QC is performed"
        ),
    )

    window_end = models.PositiveIntegerField(
        verbose_name=_l("QC Window End"),
        help_text=_l(
            "Number of days after a Test List is due that its QC Window ends. "
            "After the QC window ends the Test List will be shown as overdue."
            "(Use 0 if it should show as overdue the day after it is due)"
        )
    )

    objects = FrequencyManager()

    class Meta:
        verbose_name = _l("Frequency")
        verbose_name_plural = _l("Frequencies")
        ordering = ("nominal_interval",)
        permissions = (("can_choose_frequency", _l("Choose QC by Frequency")),)

    def __str__(self):
        return self.name

    def __setattr__(self, name, value):
        """Handle string assignments to recurrences field by converting them to proper recurrence objects"""
        if name == 'recurrences' and isinstance(value, str) and value.strip() and not hasattr(value, 'dtstart'):
            # Convert simple string assignments to proper recurrence objects with dtstart
            from zoneinfo import ZoneInfo

            import recurrence
            from dateutil.rrule import rrulestr
            from django.conf import settings
            from django.utils import timezone

            try:
                # Use the recurrence library's built-in parsing for complex rules
                if 'RRULE:' in value or 'FREQ=' in value:
                    # Parse using dateutil and then convert to recurrence
                    tz = ZoneInfo(settings.TIME_ZONE)
                    dtstart = timezone.datetime(2012, 1, 1).replace(tzinfo=tz)

                    # Create a dummy recurrence with dtstart and then parse the rule
                    if value.startswith('RRULE:'):
                        # Strip RRULE: prefix for parsing
                        rule_string = value[6:]
                    else:
                        # Already just the rule part
                        rule_string = value

                    # Parse the rule string using dateutil
                    dateutil_rule = rrulestr(rule_string, dtstart=dtstart.replace(tzinfo=None))

                    # Convert to recurrence Rule
                    rule = recurrence.from_dateutil_rrule(dateutil_rule)

                    # Create recurrence object with proper dtstart
                    recurrence_obj = recurrence.Recurrence(
                        rrules=[rule],
                        dtstart=dtstart,
                    )
                    # Mark this recurrence as created from string assignment
                    recurrence_obj._from_string_assignment = True

                    # Bypass Django's field processing by setting directly in __dict__
                    self.__dict__[name] = recurrence_obj
                    return
            except Exception:
                # If parsing fails, let the original assignment proceed
                pass

        super().__setattr__(name, value)

    def save(self, *args, **kwargs):  # noqa: DJ012
        """Make sure all recurrences have a start date and calculate an
        approximate time between recurrences."""
        if not self.pk:
            # the interval depends on where exclusion rules are counted from, so
            # set the start the new object is stored with before calculating it
            self.relocalize_recurrence()
        self.nominal_interval = scheduling.calc_nominal_interval(self.recurrences)
        super().save(*args, **kwargs)



    def natural_key(self):
        return (self.slug,)

    @property
    def classical(self):
        return self.window_start is None


class StatusManager(models.Manager):
    """manager for TestInstanceStatus"""

    def default(self):
        """return the default TestInstanceStatus"""
        try:
            return self.get_queryset().get(is_default=True)
        except TestInstanceStatus.DoesNotExist:
            return

    def get_by_natural_key(self, slug):
        return self.get(slug=slug)


class TestInstanceStatus(models.Model):
    """Configurable statuses for QC Tests"""

    name = models.CharField(verbose_name=_l("Name"), max_length=50, help_text=_l("Display name for this status type"), unique=True)
    slug = models.SlugField(
        verbose_name=_l("Slug"),
        max_length=50,
        unique=True,
        help_text=_l("Unique identifier made of lowercase characters and underscores for this status")
    )

    description = models.TextField(
        verbose_name=_l("Description"),
        help_text=_l("Give a brief description of what type of test results should be given this status"),
        null=True,
        blank=True
    )

    is_default = models.BooleanField(
        verbose_name=_l("Is Default"), default=False, help_text=_l("Check to make this status the default for new Test Instances")
    )

    requires_review = models.BooleanField(
        verbose_name=_l("Requires Review"),
        default=True,
        help_text=_l("Check to indicate that Test Instances with this status require further review"),
    )

    export_by_default = models.BooleanField(
        verbose_name=_l("Export By Default"),
        default=True,
        help_text=_l(
            "Check to indicate whether tests with this status should be exported by "
            "default (e.g. for graphing/control charts)"
        ),
    )

    valid = models.BooleanField(
        verbose_name=_l("Valid"),
        default=True,
        help_text=_l(
            "If unchecked, data with this status will not be exported and "
            "the TestInstance will not be considered a valid completed Test"
        )
    )

    colour = models.CharField(verbose_name=_l("Colour"), default=settings.DEFAULT_TEST_STATUS_COLOUR, max_length=22, validators=[validate_color])

    objects = StatusManager()

    class Meta:
        verbose_name = _l("Test Instance Status")
        verbose_name_plural = _l("Statuses")

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        """set status to unreviewed if not previously set"""

        cur_default = TestInstanceStatus.objects.default()
        if cur_default is None:
            self.is_default = True
        elif self.is_default:
            cur_default.is_default = False
            cur_default.save()

        super().save(*args, **kwargs)

    def natural_key(self):
        return (self.slug,)


class AutoReviewRule(models.Model):
    id = models.AutoField(primary_key=True, verbose_name=("ID"))

    pass_fail = models.CharField(
        verbose_name=_l("Pass Fail"),
        help_text=_l("Pass fail state of test instances to apply this rule to."),
        max_length=15,
        choices=PASS_FAIL_CHOICES,
    )
    status = models.ForeignKey(
        TestInstanceStatus,
        verbose_name=_l("Status"),
        on_delete=models.CASCADE,
        help_text=_l("Status to assign test instance based on its pass/fail state"),
    )

    class Meta:
        verbose_name = _l("Auto Review Rule")
        verbose_name_plural = _l("Auto Review Rules")

    def __str__(self):
        return "%s => %s" % (PASS_FAIL_CHOICES_DISPLAY[self.pass_fail], self.status)


class AutoReviewRuleSet(models.Model):
    id = models.AutoField(primary_key=True, verbose_name=("ID"))

    name = models.CharField(
        verbose_name=_l("Name"),
        unique=True,
        max_length=255,
        help_text=_l("Give this rule set a unique descriptive name."),
    )
    rules = models.ManyToManyField(
        AutoReviewRule,
        verbose_name=_l("Rules"),
        help_text=_l("Select the auto review rules to include in this rule set."),
    )

    is_default = models.BooleanField(
        verbose_name=_l("Default"),
        default=False,
        help_text=_l("Check this option if you want this to be the default rule set for tests"),
    )

    class Meta:
        verbose_name = _l("Auto Review Rule Set")
        verbose_name_plural = _l("Auto Review Rule Sets")

    def __str__(self):
        return self.name


class Reference(models.Model):
    """Reference values for various QC :model:`Test`s"""
    id = models.AutoField(primary_key=True, verbose_name=("ID"))

    name = models.CharField(verbose_name=_l("Name"), max_length=255, help_text=_l("Enter a short name for this reference"))
    type = models.CharField(verbose_name=_l("Type"), max_length=15, choices=REF_TYPE_CHOICES, default=NUMERICAL)
    value = models.FloatField(verbose_name=_l("Value"), help_text=_l("Enter the reference value for this test."))

    # who created this reference
    created = models.DateTimeField(verbose_name=_l("Created"), auto_now_add=True)
    created_by = models.ForeignKey(User, verbose_name=_l("Created by"), on_delete=models.PROTECT, editable=False, related_name="reference_creators")

    # who last modified this reference
    modified = models.DateTimeField(verbose_name=_l("Modified"), auto_now=True)
    modified_by = models.ForeignKey(User, verbose_name=_l("Modified by"), on_delete=models.PROTECT, editable=False, related_name="reference_modifiers")

    class Meta:
        ordering = ["type", "name"]
        verbose_name = _l("Reference")
        verbose_name_plural = _l("References")

    def __str__(self):
        """more helpful display name"""
        return self.value_display()

    def clean_fields(self):
        if self.type == BOOLEAN and self.value not in (0, 1):
            raise ValidationError({"value": [_("Boolean values must be 0 or 1")]})

    def value_display(self):
        """return user friendly display value for this reference"""

        if self.value is None:
            return ""
        if self.type == BOOLEAN:
            return _("Yes") if int(self.value) == 1 else _("No")
        return "%.6G" % (self.value)

    def pass_choices(self):
        return self.mc_pass_choices.split(",") if self.mc_pass_choices else []


class ToleranceManager(models.Manager):

    def get_by_natural_key(self, name):
        return self.get(name=name)


class Tolerance(models.Model):
    """
    Model for storing tolerance/action levels and tolerance/action choices
    for multiple choice type tests
    """
    id = models.AutoField(primary_key=True, verbose_name=("ID"))

    name = models.CharField(verbose_name=_l("Name"), max_length=255, unique=True, editable=False)

    type = models.CharField(
        verbose_name=_l("Type"),
        max_length=20,
        help_text=_l("Select whether this will be an absolute or relative tolerance criteria"),
        choices=TOL_TYPE_CHOICES,
    )
    act_low = models.FloatField(
        verbose_name=_l("%s Low" % ACT_DISP),
        help_text=_l("Value of lower %s level" % ACT_DISP),
        null=True,
        blank=True,
    )
    tol_low = models.FloatField(
        verbose_name=_l("%s Low" % TOL_DISP),
        help_text=_l("Value of lower %s level" % TOL_DISP),
        null=True,
        blank=True,
    )
    tol_high = models.FloatField(
        verbose_name=_l("%s High" % TOL_DISP),
        help_text=_l("Value of upper %s level" % TOL_DISP),
        null=True,
        blank=True,
    )
    act_high = models.FloatField(
        verbose_name=_l("%s High" % ACT_DISP),
        help_text=_l("Value of upper %s level" % ACT_DISP),
        null=True,
        blank=True,
    )

    mc_pass_choices = models.CharField(
        verbose_name=_l("Multiple Choice %s Values" % OK_DISP),
        max_length=2048,
        help_text=_l("Comma seperated list of choices that are considered passing"),
        blank=True,
        default='',
    )

    mc_tol_choices = models.CharField(
        verbose_name=_l("Multiple Choice %s Values" % TOL_DISP),
        max_length=2048,
        help_text=_l("Comma seperated list of choices that are considered at tolerance"),
        blank=True,
        default='',
    )

    bool_warning_only = models.BooleanField(
        verbose_name=_l("Boolean Warning Only"),
        help_text=_l("Boolean tests not matching references should be considered at tolerance rather than action"),
        default=False,
    )

    # who created this tolerance
    created_date = models.DateTimeField(verbose_name=_l("Created Date"), auto_now_add=True)
    created_by = models.ForeignKey(User, verbose_name=_l("Created by"), on_delete=models.PROTECT, editable=False, related_name="tolerance_creators")

    # who last modified this tolerance
    modified_date = models.DateTimeField(verbose_name=_l("Modified Date"), auto_now=True)
    modified_by = models.ForeignKey(User, verbose_name=_l("Modified by"), on_delete=models.PROTECT, editable=False, related_name="tolerance_modifiers")

    objects = ToleranceManager()

    class Meta:
        ordering = ["type", "act_low", "tol_low", "tol_high", "act_high"]
        verbose_name = _l("Tolerance")
        verbose_name_plural = _l("Tolerances")

    def __str__(self):
        """more helpful display name"""
        return self.name

    def save(self, *args, **kwargs):
        self.name = get_tolerance_name(self)
        super().save(*args, **kwargs)

    def pass_choices(self):
        return self.mc_pass_choices.split(",") if self.mc_pass_choices else []

    def tol_choices(self):
        return self.mc_tol_choices.split(",") if self.mc_tol_choices else []

    def clean_choices(self):
        """make sure choices provided if Tolerance Type is MultipleChoice"""

        errors = []

        if self.type == MULTIPLE_CHOICE:

            if (None, None, None, None) != (self.act_low, self.tol_low, self.tol_high, self.act_high):
                errors.append(_("Value set for tolerance or action but type is Multiple Choice"))

            if self.mc_pass_choices is None or self.mc_pass_choices.strip() == "":
                errors.append(_("You must give at least 1 passing choice for a multiple choice tolerance"))
            else:

                pass_choices = [x.strip() for x in self.mc_pass_choices.split(",") if x.strip()]
                self.mc_pass_choices = ",".join(pass_choices)

                if self.mc_tol_choices:
                    tol_choices = [x.strip() for x in self.mc_tol_choices.split(",") if x.strip()]
                else:
                    tol_choices = []

                if tol_choices:
                    self.mc_tol_choices = ",".join(tol_choices)

        elif self.type != MULTIPLE_CHOICE:
            if (self.mc_pass_choices or self.mc_tol_choices):
                errors.append(_("Value set for pass choices or tolerance choices but type is not Multiple Choice"))

        if errors:
            raise ValidationError({"mc_pass_choices": errors})

    def clean_tols(self):
        if self.type in (ABSOLUTE, PERCENT):
            if all([getattr(self, c) is None for c in (
                ACT_HIGH,
                ACT_LOW,
                TOL_HIGH,
                TOL_LOW,
            )]):
                raise ValidationError({
                    ACT_LOW: [
                        _(
                            "You must set at least one %(tolerance_display)s or "
                            "%(action_display)s level for this tolerance type"
                        ) % {
                            'tolerance_display': TOL_DISP,
                            'action_display': ACT_DISP
                        }
                    ]
                })

    def clean_fields(self, exclude=None):
        """extra validation for Tests"""
        super().clean_fields(exclude)
        self.clean_choices()
        self.clean_tols()

    def tolerances_for_value(self, value):
        """return dict containing tolerances for input value"""

        tols = {ACT_HIGH: None, ACT_LOW: None, TOL_LOW: None, TOL_HIGH: None}
        attrs = list(tols.keys())

        if value is None:
            return tols
        elif self.type == ABSOLUTE:
            for attr in attrs:
                tv = getattr(self, attr)
                tols[attr] = value + tv if tv is not None else None
        elif self.type == PERCENT:
            for attr in attrs:
                tv = getattr(self, attr)
                tols[attr] = value * (1. + tv / 100.) if tv is not None else None
        return tols

    def natural_key(self):
        return (self.name,)


def get_tolerance_name(tol):
    """Note use an external function here rather than Tolerance method since we also use it
    in a migration where model methods can't be called"""

    vals = (tol.act_low, tol.tol_low, tol.tol_high, tol.act_high)
    if tol.type == ABSOLUTE:
        vals = ["%.3f" % v if v is not None else '--' for v in vals]
        return "%s(%s, %s, %s, %s)" % tuple([_("Absolute")] + vals)
    elif tol.type == PERCENT:
        vals = ["%.2f%%" % v if v is not None else '--' for v in vals]
        return "%s(%s, %s, %s, %s)" % tuple([_("Percent")] + vals)
    elif tol.type == MULTIPLE_CHOICE:
        # Translators: M.C. stands for Multiple Choice
        return "%s(%s=%s, %s=%s)" % (
            _("M.C."), OK_DISP, ":".join(tol.pass_choices()), TOL_DISP, ":".join(tol.tol_choices())
        )
    elif tol.type == BOOLEAN:
        act = settings.TEST_STATUS_DISPLAY["action"]
        tol_ = settings.TEST_STATUS_DISPLAY["tolerance"]
        return "%s(%s on fail)" % (_("Boolean"), tol_ if tol.bool_warning_only else act)


class CategoryManager(TreeManager):

    def get_by_natural_key(self, name):
        return self.get(name=name)


class Category(MPTTModel):
    id = models.AutoField(primary_key=True, verbose_name=("ID"))

    """A model used for categorizing :model:`Test`s"""

    NK_FIELDS = ['name']

    name = models.CharField(verbose_name=_l("Name"), max_length=255, unique=True)
    slug = models.SlugField(
        verbose_name=_l("Slug"), max_length=255, unique=True, help_text=_l("Unique identifier made of lowercase characters and underscores")
    )
    description = models.TextField(
        verbose_name=_l("Description"), help_text=_l("Give a brief description of what type of tests should be included in this grouping")
    )

    parent = TreeForeignKey('self', verbose_name=_l("Parent"), on_delete=models.CASCADE, null=True, blank=True, related_name="children")
    objects = CategoryManager()

    class Meta:
        ordering = ("name",)
        verbose_name = _l("Category")
        verbose_name_plural = _l("Categories")

    @classmethod
    def get_testpack_fields(cls):
        exclude = ["id", "tree_id", "lft", "rght", "level", "parent"]
        return [f.name for f in cls._meta.concrete_fields if f.name not in exclude]

    def natural_key(self):
        return (self.name,)

    def __str__(self):
        """return display representation of object"""
        return self.name


class TestManager(models.Manager):

    def get_by_natural_key(self, name):
        return self.get(name=name)


class Test(models.Model, TestPackMixin):
    id = models.AutoField(primary_key=True, verbose_name=("ID"))

    """Test to be completed as part of a QC :model:`TestList`"""

    NK_FIELDS = ['name']

    VARIABLE_RE = re.compile("^[a-zA-Z_]+[0-9a-zA-Z_]*$")
    RESULT_RE = re.compile(r"^\s*result\s*=.*$", re.MULTILINE)

    name = models.CharField(
        verbose_name=_("Name"),
        max_length=255,
        help_text=_l("A unique identifying name for this test"),
        db_index=True,
        unique=True,
    )
    display_name = models.CharField(
        verbose_name=_l("Display Name"),
        max_length=255,
        help_text=_l(
            "How should this test be displayed when performing or reviewing? Leave blank to use the tests name."
        ),
        default="",
        db_index=True,
        blank=True,
    )
    slug = models.SlugField(
        verbose_name=_l("Macro name"),
        max_length=128,
        help_text=_l(
            "A short variable name consisting of alphanumeric characters and "
            "underscores for this test (to be used in composite calculations). "
        ),
        db_index=True,
    )
    description = models.TextField(
        help_text=_l("A concise description of what this test is for (optional. You may use HTML markup)"),
        blank=True,
        null=True
    )
    procedure = models.CharField(
        verbose_name=_l("Procedure"),
        max_length=512,
        help_text=_l("Link to document describing how to perform this test"),
        blank=True,
        null=True,
    )
    category = models.ForeignKey(Category, verbose_name=_l("Category"), on_delete=models.PROTECT, help_text=_l("Choose a category for this test"))
    chart_visibility = models.BooleanField(verbose_name=_l("Test item visible in charts?"), default=True)
    autoreviewruleset = models.ForeignKey(
        "AutoReviewRuleSet",
        verbose_name=_l("Auto Review Rules"),
        null=True,
        blank=True,
        default=default_autoreviewruleset,
        on_delete=models.PROTECT,
        help_text=_l(
            "Choose the Auto Review Rule Set to use for this Test. Leave blank to disable Auto Review for this Test."
        ),
    )

    type = models.CharField(
        verbose_name=_l("Type"),
        max_length=10,
        choices=TEST_TYPE_CHOICES,
        default=SIMPLE,
        help_text=_l("Indicate if this test is a %s" % (','.join(x[1].title() for x in TEST_TYPE_CHOICES)))
    )

    flag_when = models.BooleanField(
        verbose_name=_l("Flag Parent When"),
        help_text=_l(
            "If the test value matches this flag value, the parent test list instance "
            "will have a flag set.  Leave blank to never set a flag."
        ),
        choices=[(None, _l("Never Flag")), (True, _l("When test is Yes/True")), (False, _l("When test is No/False"))],
        null=True,
        blank=True,
        default=None,
    )

    hidden = models.BooleanField(
        verbose_name=_l("Hidden"),
        help_text=_l("Don't display this test when performing QC"),
        default=False,
    )
    skip_without_comment = models.BooleanField(
        verbose_name=_l("Skip without comment"),
        help_text=_l("Allow users to skip this test without a comment"),
        default=False,
    )
    require_comment = models.BooleanField(
        verbose_name=_l("Require Comment"),
        help_text=_l("Require users to enter a comment when submitting this test."),
        default=False,
    )
    display_image = models.BooleanField(
        verbose_name=_l("Display image"),
        help_text=_l("Image uploads only: Show uploaded images under the testlist"),
        default=False,
    )
    choices = models.CharField(
        verbose_name=_l("Description"),
        max_length=2048,
        help_text=_l("Comma seperated list of choices for multiple choice test types"),
        null=True,
        blank=True,
    )
    constant_value = models.FloatField(verbose_name=_l("Constant Value"), help_text=_l("Only required for constant value types"), null=True, blank=True)

    wrap_low = models.FloatField(
        verbose_name=_l("Wrap Low"),
        help_text=_l("Minimum value at which test wraps around to maximum value"),
        null=True,
        blank=True,
    )
    wrap_high = models.FloatField(
        verbose_name=_l("Wrap High"),
        help_text=_l("Maximum value at which test wraps around to minimum value"),
        null=True,
        blank=True,
    )

    calc_proc_help = _l(
        "For composite, string composite, and upload tests, enter a Python snippet for evaluation of this test.<br/>"
        "For other test types, you may enter a Python snippet to set the initial value of this test.  For example,"
        " if you want to set an initial default value of 123 that a user can override for a numerical test, you would "
        "set your calculation procedure to:<br/>"
        "<pre>your_test = 123</pre>"
        "To set an initial multiple choice value you would use:"
        "<pre>your_test = 'some choice'</pre>"
        "To set an initial Boolean value you would use:"
        "<pre>your_test = True # or False</pre>"
    )
    calculation_procedure = models.TextField(
        verbose_name=_l("Calculation Procedure"),
        null=True,
        blank=True,
        help_text=calc_proc_help,
    )

    fmt_help = _l(
        "Python style string format for numerical results. Leave blank for the QATrack+ default, "
        "select one of the predefined options, or enter your own formatting string. <br/>"
        "Use e.g. %.2F to display as fixed precision with 2 decimal places, or %.3E to show as scientific format with "
        "3 significant figures, or %.4G to use 'general' formatting with up to 4 significant figures.<br/>"
        "You may also use new style Python string formatting (e.g. {:06.2f})."
    )

    formatting = models.CharField(verbose_name=_l("Formatting"), blank=True, help_text=fmt_help, default='', max_length=10)

    # for keeping a very basic history
    created = models.DateTimeField(verbose_name=_l("Created"), auto_now_add=True)
    created_by = models.ForeignKey(User, verbose_name=_l("Created by"), on_delete=models.PROTECT, editable=False, related_name="test_creator")
    modified = models.DateTimeField(verbose_name=_l("Modified"), auto_now=True)
    modified_by = models.ForeignKey(User, verbose_name=_l("Modified by"), on_delete=models.PROTECT, editable=False, related_name="test_modifier")

    objects = TestManager()

    class Meta:
        ordering = ("name",)
        verbose_name = _l("Test")
        verbose_name_plural = _l("Tests")

    def __str__(self):
        """return display representation of object"""
        return self.name

    def natural_key(self):
        return (self.name,)

    natural_key.dependencies = ['qa.category']

    @classmethod
    def allow_type_transition(self, from_, to):

        # for now we will limit test type changes from calculated to
        # non-calculated so that editing a test list instance won't overwrite
        # manually entered results with calculated results.

        allowed_from_to = [(COMPOSITE, SIMPLE), (COMPOSITE, CONSTANT), (COMPOSITE, WRAPAROUND),
                           (COMPOSITE, STRING_COMPOSITE), (SIMPLE, WRAPAROUND), (SIMPLE, CONSTANT),
                           (WRAPAROUND, SIMPLE), (WRAPAROUND, CONSTANT), (CONSTANT, SIMPLE), (CONSTANT, WRAPAROUND),
                           (STRING_COMPOSITE, STRING), (MULTIPLE_CHOICE, STRING)]
        return (from_, to) in allowed_from_to

    def is_numerical_type(self):
        """return whether or not this is a numerical test"""
        return self.type in NUMERICAL_TYPES

    def is_string_type(self):
        return self.type in STRING_TYPES

    def is_date_type(self):
        return self.type in DATE_TYPES

    def is_string(self):
        return self.type == STRING

    def is_string_composite(self):
        return self.type == STRING_COMPOSITE

    def can_attach(self):
        return self.type in (STRING_COMPOSITE, COMPOSITE, UPLOAD)

    def is_upload(self):
        """Return whether or not this is a boolean test"""
        return self.type == UPLOAD

    def is_date(self):
        """Return whether or not this is a date test"""
        return self.type == DATE

    def is_datetime(self):
        """Return whether or not this is a datetime test"""
        return self.type == DATETIME

    def is_boolean(self):
        """Return whether or not this is a boolean test"""
        return self.type == BOOLEAN

    def is_mult_choice(self):
        """return True if this is a multiple choice test else, false"""
        return self.type == MULTIPLE_CHOICE

    def skip_required(self):
        return self.type not in NO_SKIP_REQUIRED_TYPES

    def check_test_type(self, field, test_types, display):
        """check that correct test type is set"""
        if isinstance(test_types, str):
            test_types = [test_types]

        errors = []
        if field is not None and self.type not in test_types:
            errors.append(
                _("%(test_type)s value provided, but Test Type is not %(test_type)s") % {'test_type': display}
            )

        if field is None and self.type in test_types:
            errors.append(_("Test Type is %(test_type)s but no %(test_type)s value provided") % {'test_type': display})
        return errors

    def clean_calculation_procedure(self):
        """make sure a valid calculation procedure"""

        if not self.calculation_procedure and self.type not in CALCULATED_TYPES:
            return

        self.calculation_procedure = str(self.calculation_procedure).replace("\r\n", "\n")

        macro_var_set = re.findall(r"^\s*%s\s*=.*$" % (self.slug), self.calculation_procedure, re.MULTILINE)
        result_line = self.RESULT_RE.findall(self.calculation_procedure)
        errors = []
        if not (result_line or macro_var_set):
            if not self.calculation_procedure and self.is_upload():
                # don't require a user defined calc procedure for uploads
                self.calculation_procedure = "%s = None" % self.slug
            else:
                msg = _(
                    'Snippet must set macro name to a value or contain a result line '
                    '(e.g. %(test_name)s = my_var/another_var*2 or result = my_var/another_var*2)'
                ) % {
                    'test_name': self.slug
                }
                errors.append(msg)

        try:
            mode = black.FileMode(
                target_versions=black_target_versions(),
                line_length=settings.COMPOSITE_MAX_LINE_LENGTH,
            )
            formatted = black.format_str(self.calculation_procedure, mode=mode)
            if settings.COMPOSITE_AUTO_FORMAT:
                self.calculation_procedure = formatted
        except Exception as err:
            errors.append(_('Calculation procedure invalid: %(err)s' % {'err': str(err)}))

        if errors:
            raise ValidationError({"calculation_procedure": errors})

    def clean_constant_value(self):
        """make sure a constant value is provided if TestType is Constant"""
        errors = self.check_test_type(self.constant_value, CONSTANT, _("Constant"))
        if errors:
            raise ValidationError({"constant_value": errors})

    def clean_wrap(self):

        errors = self.check_test_type(self.wrap_high, WRAPAROUND, _("Wraparound"))
        errors += self.check_test_type(self.wrap_low, WRAPAROUND, _("Wraparound"))
        if self.type == WRAPAROUND:
            wrap_high_def = self.wrap_high not in ("", None)
            wrap_low_def = self.wrap_low not in ("", None)
            if not wrap_high_def:
                errors.append(_("Wrap high required for Wraparound test"))
            if not wrap_low_def:
                errors.append(_("Wrap low required for Wraparound test"))

            if wrap_high_def and wrap_low_def and self.wrap_high < self.wrap_low:
                errors.append(_("Wrap Low must be less than Wrap High"))

        if errors:
            raise ValidationError({"wrap_high": errors})

    def clean_choices(self):
        """make sure choices provided if TestType is MultipleChoice"""
        errors = self.check_test_type(self.choices, MULTIPLE_CHOICE, _("Multiple Choice"))
        if self.type != MULTIPLE_CHOICE:
            return
        elif self.choices is None:
            errors.append(_("You must give at least 1 choice for a multiple choice test"))
        else:
            choices = [x.strip() for x in self.choices.strip().split(",") if x.strip()]
            if len(choices) < 1:
                errors.append(_("You must give at least 1 choice for a multiple choice test"))
            else:
                self.choices = ",".join(choices)
        if errors:
            raise ValidationError({"choices": errors})

    def clean_slug(self):
        """make sure slug is valid"""

        errors = []

        if not self.slug:
            errors.append(_("All tests require a macro name"))
        elif not self.VARIABLE_RE.match(self.slug):
            errors.append(
                _(
                    "Macro names must contain only letters, numbers and underscores "
                    "and start with a letter or underscore"
                )
            )

        if errors:
            raise ValidationError({"slug": errors})

    def clean_fields(self, exclude=None):
        """extra validation for Tests"""
        super().clean_fields(exclude)
        self.clean_calculation_procedure()
        self.clean_constant_value()
        self.clean_wrap()
        self.clean_slug()
        self.clean_choices()

    def get_choices(self):
        """return choices for multiple choice tests"""
        if self.type == MULTIPLE_CHOICE:
            cs = self.choices.split(",")
            return list(zip(cs, cs))

    @classmethod
    def get_testpack_fields(cls):
        exclude = ["id", "modified", "modified_by", "created", "created_by", "autoreviewruleset"]
        return [f.name for f in cls._meta.concrete_fields if f.name not in exclude]

    def get_testpack_dependencies(self):
        return [(Category, [self.category])]

    def get_display_name(self):
        """returns display name if set, otherwise name"""
        return self.display_name or self.name

    def display(self):
        """returns display name if set, otherwise name"""
        return self.display_name or self.name



def get_utc_tlc_ids(active=None, units=None, frequencies=None):

    tlcct = ContentType.objects.get_for_model(TestListCycle)

    tlcs = UnitTestCollection.objects.filter(content_type=tlcct)

    if active is not None:
        tlcs = tlcs.filter(active=active)

    if units is not None:
        tlcs = tlcs.filter(unit__in=units)

    if frequencies is not None:
        if None in frequencies:
            q = Q(frequency=None)
            if frequencies:
                q |= Q(frequency__in=[f for f in frequencies if f is not None])
        else:
            q = Q(frequency__in=frequencies)
        tlcs = tlcs.filter(q)

    tlcs = tlcs.values('object_id').annotate(Count('object_id')).filter(object_id__count__gt=0).values_list(
        "object_id", flat=True
    )

    return tlcs


def get_utc_tl_ids(active=None, units=None, frequencies=None, include_cycles=True):

    tlct = ContentType.objects.get_for_model(TestList)

    tls = UnitTestCollection.objects.filter(content_type=tlct)

    if active is not None:
        tls = tls.filter(active=active)

    if units is not None:
        tls = tls.filter(unit__in=units)

    if frequencies is not None:
        if None in frequencies:
            q = Q(frequency=None)
            if frequencies:
                q |= Q(frequency__in=[f for f in frequencies if f is not None])
        else:
            q = Q(frequency__in=frequencies)
        tls = tls.filter(q)

    tls = tls.values('object_id').annotate(Count('object_id')).filter(object_id__count__gt=0).values_list(
        "object_id", flat=True
    )

    if include_cycles:
        tlcs = get_utc_tlc_ids(active=active, units=units, frequencies=frequencies)
        tls_from_tlcs = TestListCycleMembership.objects.filter(cycle_id__in=tlcs).values_list("test_list_id", flat=True)
    else:
        tls_from_tlcs = []

    return list(tls) + list(tls_from_tlcs)


class UnitTestInfoManager(models.Manager):

    # def get_queryset(self):
    #     return super(UnitTestInfoManager, self).get_queryset()

    def active(self, queryset=None):
        """Only return UTI's who's tests belong to at least 1 test list that
        is assigned to an active UnitTestCollection"""

        qs = queryset or self.get_queryset()

        tl_ids = get_utc_tl_ids(active=True)
        return qs.filter(
            Q(test__testlistmembership__test_list__in=tl_ids)
            | Q(test__testlistmembership__test_list__sublist__parent__in=tl_ids)
        ).distinct()

    def inactive(self, queryset=None):
        """Only return UTI's who's tests don't belong to at least 1 test list that
        is assigned to an active UnitTestCollection"""

        qs = queryset or self.get_queryset()

        tl_ids = get_utc_tl_ids(active=True)
        return qs.exclude(
            Q(test__testlistmembership__test_list__in=tl_ids)
            | Q(test__testlistmembership__test_list__sublist__parent__in=tl_ids)
        ).distinct()


class UnitTestInfo(models.Model):
    id = models.AutoField(primary_key=True, verbose_name=("ID"))

    unit = models.ForeignKey(Unit, verbose_name=_l("Unit"), on_delete=models.PROTECT)
    test = models.ForeignKey(Test, verbose_name=_l("Test"), on_delete=models.PROTECT)

    reference = models.ForeignKey(
        Reference,
        verbose_name=_l("Current Reference"),
        null=True,
        blank=True,
        on_delete=models.PROTECT,
    )
    tolerance = models.ForeignKey(Tolerance, verbose_name=_l("Tolerance"), null=True, blank=True, on_delete=models.PROTECT)

    active = models.BooleanField(verbose_name=_l("Active"), help_text=_l("Uncheck to disable this test on this unit"), default=True, db_index=True)

    assigned_to = models.ForeignKey(
        Group,
        verbose_name=_l("Assigned to"),
        help_text=_l("QC group that this test list should nominally be performed by"),
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
    )

    objects = UnitTestInfoManager()

    class Meta:
        verbose_name = _l("Set References & Tolerances")
        verbose_name_plural = _l("Set References & Tolerances")
        unique_together = ["test", "unit"]

        permissions = (("can_view_ref_tol", _l("Can view Refs and Tols")),)

    def __str__(self):
        return "UnitTestInfo(%s)" % self.pk

    def clean(self):
        """extra validation for Tests"""

        super().clean()
        if None not in (self.reference, self.tolerance):
            if self.tolerance.type == PERCENT and self.reference.value == 0:
                msg = _("Percentage based tolerances can not be used with reference value of zero (0)")
                raise ValidationError(msg)

        if self.test.type == BOOLEAN:

            if self.reference is not None and self.reference.value not in (0., 1.):
                msg = _("Test type is BOOLEAN but reference value is not 0 or 1")
                raise ValidationError(msg)

    def get_history(self, number=5):
        """return last 'number' of instances for this test performed on input unit
        list is ordered in ascending dates
        """
        # hist = TestInstance.objects.filter(unit_test_info=self)
        hist = self.testinstance_set.select_related("status").all().order_by("-work_completed", "-pk")
        # hist = hist.select_related("status")
        return [(x.work_completed, x.value, x.pass_fail, x.status) for x in reversed(hist[:number])]


class UnitTestInfoChange(models.Model):
    id = models.AutoField(primary_key=True, verbose_name=("ID"))

    unit_test_info = models.ForeignKey(UnitTestInfo, verbose_name=_l("Unit Test Info"), on_delete=models.PROTECT)
    reference = models.ForeignKey(
        Reference,
        verbose_name=_l("Old Reference"),
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
    )
    reference_changed = models.BooleanField(verbose_name=_l("Reference Changed"))
    tolerance = models.ForeignKey(
        Tolerance,
        verbose_name=_l("Old Tolerance"),
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
    )
    tolerance_changed = models.BooleanField(verbose_name=_l("Tolerance Changed"))
    comment = models.TextField(verbose_name=_l("Comment"), help_text=_l("Reason for the change"))
    changed = models.DateTimeField(verbose_name=_l("Changed"), auto_now_add=True)
    changed_by = models.ForeignKey(User, verbose_name=_l("Changed by"), on_delete=models.PROTECT, editable=False)

    class Meta:
        verbose_name = _l("Unit Test Info Change")
        verbose_name_plural = _l("Unit Test Info Changes")

    def __str__(self):
        return "UnitTestInfoChange(%s)" % self.pk


class TestListMembershipManager(models.Manager):

    def get_by_natural_key(self, test_list_slug, test_name):
        return self.get(test_list__slug=test_list_slug, test__name=test_name)


class TestListMembership(models.Model):
    """Keep track of ordering for tests within a test list"""
    id = models.AutoField(primary_key=True, verbose_name=("ID"))

    NK_FIELDS = ['test_list', 'test']

    test_list = models.ForeignKey("TestList", verbose_name=_l("Test List"), on_delete=models.CASCADE)
    test = models.ForeignKey(Test, verbose_name=_l("Test"), on_delete=models.CASCADE)
    order = models.IntegerField(verbose_name=_l("Order"), db_index=True)

    objects = TestListMembershipManager()

    class Meta:
        ordering = ("order",)
        unique_together = (
            "test_list",
            "test",
        )
        verbose_name = _l("Test List Membership")
        verbose_name_plural = _l("Test List Memberships")

    def __str__(self):
        return "TestListMembership(pk=%s)" % self.pk

    @classmethod
    def get_testpack_fields(cls):
        exclude = ["id"]
        return [f.name for f in cls._meta.concrete_fields if f.name not in exclude]

    def natural_key(self):
        return self.test_list.natural_key() + self.test.natural_key()

    natural_key.dependencies = ["qa.testlist", "qa.test"]


class TestCollectionInterface(models.Model):
    """abstract base class for Tests collection (i.e. TestList's and TestListCycles"""

    name = models.CharField(verbose_name=_l("Name"), max_length=255, db_index=True)
    slug = models.SlugField(
        verbose_name=_l("Slug"),
        max_length=255,
        unique=True,
        help_text=_l("A short unique name for use in the URL of this list"),
        db_index=True,
    )
    description = models.TextField(
        verbose_name=_l("Description"),
        help_text=_l("A concise description of this test checklist. (You may use HTML markup)"),
        null=True,
        blank=True,
    )
    javascript = models.TextField(
        verbose_name=_l("JavaScript"),
        help_text=_l('Any extra javascript to run when loading perform page'),
        null=True,
        blank=True,
    )

    assigned_to = GenericRelation(
        "UnitTestCollection",
        content_type_field="content_type",
        object_id_field="object_id",
    )

    # for keeping a very basic history
    created = models.DateTimeField(verbose_name=_l("Created"), auto_now_add=True)
    created_by = models.ForeignKey(
        User,
        verbose_name=_l("Created by"), 
        on_delete=models.PROTECT,
        related_name="%(app_label)s_%(class)s_created",
        editable=False,
    )
    modified = models.DateTimeField(verbose_name=_l("Modified"), auto_now=True)
    modified_by = models.ForeignKey(
        User,
        verbose_name=_l("Modified by"),
        on_delete=models.PROTECT,
        related_name="%(app_label)s_%(class)s_modified",
        editable=False,
    )

    class Meta:
        abstract = True
        verbose_name = _l("Test Collection Interface")
        verbose_name_plural = _l("Test Collection Interfaces")

    def get_list(self, day=0):
        return 0, self

    def next_list(self, day):
        """Return the day and list following the input day"""
        return 0, self

    def first(self):
        return self

    def all_tests(self):
        """returns all tests from this list and sublists"""
        return Test.objects.filter(testlistmembership__test_list__in=self.all_lists()
                                   ).distinct().prefetch_related("category")

    def test_list_members(self):
        """return all days from this collection"""
        raise NotImplementedError

    def content_type(self):
        """return content type of this object"""
        return ContentType.objects.get_for_model(self)


class TestListManager(models.Manager):

    def get_by_natural_key(self, slug):
        return self.get(slug=slug)


class TestList(TestCollectionInterface, TestPackMixin):
    """Container for a collection of QC :model:`Test`s"""
    id = models.AutoField(primary_key=True, verbose_name=("ID"))

    NK_FIELDS = ['slug']

    tests = models.ManyToManyField(
        "Test",
        verbose_name=_l("Tests"),
        help_text=_l("Which tests does this list contain"),
        through=TestListMembership,
    )

    test_lists = models.ManyToManyField(
        "TestList",
        verbose_name=_l("Test Lists"),
        help_text=_l("Which test lists does this list contain"),
        through="Sublist",
        blank=True,
    )

    warning_message = models.CharField(
        verbose_name=_l("Warning Message"),
        max_length=255,
        help_text=_l(
            "Message given when a test value is out of tolerance.  Leave blank to "
            "disable warnings from being shown when tests are out of tolerance."
        ),
        default=settings.DEFAULT_WARNING_MESSAGE,
        blank=True,
    )
    utcs = GenericRelation('UnitTestCollection', related_query_name='test_list')

    objects = TestListManager()

    class Meta:
        ordering = ("name",)
        verbose_name_plural = _l("Test Lists")

    def __str__(self):
        """return display representation of object"""
        return "(%s) %s" % (self.pk, self.name)

    def __len__(self):
        return 1

    def save(self, force_insert=False, force_update=False, using=None, update_fields=None):  # noqa: DJ012
        super().save(
            force_insert=force_insert,
            force_update=force_update,
            using=using,
            update_fields=update_fields,
        )
        self.utcs.update(name=self.name)

    def get_absolute_url(self):  # noqa: DJ012
        return reverse(
            "admin:qa_testlist_change", args=(self.pk,)
        )

    def test_list_members(self):
        """return all days from this collection"""
        return TestList.objects.filter(pk=self.pk)

    def all_lists(self):
        """return query for self and all sublists"""
        children = TestList.objects.filter(pk__in=self.children.values_list("child__pk", flat=True))
        return TestList.objects.filter(pk=self.pk) | children

    def get_children(self):
        if not hasattr(self, "_children"):
            self._children = list(self.children.select_related("child").prefetch_related("child__tests"))
        return self._children

    def ordered_tests(self):
        """return list of all tests/sublist tests in order"""
        if not hasattr(self, "_ordered_tests"):
            tlms = self.testlistmembership_set.select_related("test", "test__category")
            tests = []
            for tlm in tlms:
                tests.append((tlm.order, tlm.order, tlm.test))

            for sublist in self.get_children():
                order = sublist.order
                ordered_tests = sublist.child.ordered_tests()
                for i, test in enumerate(ordered_tests):
                    tests.append((order, i, test))

            self._ordered_tests = [x[-1] for x in sorted(tests, key=lambda y: y[:-1])]
        return self._ordered_tests

    def ordered_members(self):
        """Return list of tests and sublists sorted according to their order"""
        members = {}
        for sublist in self.get_children():
            members[sublist.order] = sublist.child
        for tlm in self.testlistmembership_set.all():
            members[tlm.order] = tlm.test

        return [t[1] for t in sorted(members.items())]

    def sublist_borders(self):
        """Return indexes where visible marks should be shown for sublists
        with visibility enabled"""

        return construct_sublist_borders(self, self.ordered_tests())

    @classmethod
    def get_testpack_fields(cls):
        exclude = ["id", "created", "created_by", "modified", "modified_by"]
        return [f.name for f in cls._meta.concrete_fields if f.name not in exclude]

    def get_testpack_dependencies(self):
        sublists = list(Sublist.objects.filter(parent=self).select_related("child"))
        all_tests = list(self.all_tests())
        tlms = self.testlistmembership_set.all()
        for sl in sublists:
            tlms |= sl.child.testlistmembership_set.all()

        return [
            (Category, [s.category for s in all_tests]),
            (Test, all_tests),
            (TestListMembership, tlms),
            (TestList, [sl.child for sl in sublists]),
            (Sublist, sublists),
        ]



    def natural_key(self):
        return (self.slug,)



    def _full_delete(self):
        """Deletes test list, sublists, all tests etc. Use with caution!"""

        tests = self.all_tests()
        TestListInstance.objects.filter(test_list=self).delete()
        UnitTestInfo.objects.filter(test__in=tests).delete()
        self.all_tests().delete()
        for child in self.children.all():
            child.delete()

        self.delete()


class Sublist(models.Model):
    id = models.AutoField(primary_key=True, verbose_name=("ID"))

    NK_FIELDS = ['parent', 'child']

    parent = models.ForeignKey(TestList, verbose_name=_l("Parent"), on_delete=models.CASCADE, related_name="children")
    child = models.ForeignKey(TestList, verbose_name=_l("Child"), on_delete=models.CASCADE)
    outline = models.BooleanField(
        verbose_name=_l("Outline"),
        default=False,
        help_text=_l("Check to indicate whether sublist tests should be distinguished visually from parent tests"),
    )

    order = models.IntegerField(verbose_name=_l("Order"), db_index=True)

    class Meta:
        ordering = ("order",)
        unique_together = (
            "parent",
            "child",
        )
        verbose_name = _l("Sublist")
        verbose_name_plural = _l("Sublists")

    def __str__(self):
        return "%s -> %s" % (self.parent, self.child)

    @classmethod
    def get_testpack_fields(cls):
        exclude = ["id"]
        return [f.name for f in cls._meta.concrete_fields if f.name not in exclude]

    def natural_key(self):
        return self.parent.natural_key() + self.child.natural_key()

    natural_key.dependencies = ["qa.testlist"]


class UnitTestListManager(models.Manager):

    def by_unit(self, unit):
        return self.get_queryset().filter(unit=unit)

    def by_frequency(self, frequency):
        return self.get_queryset().filter(frequency=frequency)

    def by_unit_frequency(self, unit, frequency):
        return self.by_frequency(frequency).filter(unit=unit)

    def test_lists(self):
        return self.get_queryset().filter(content_type=ContentType.objects.get(app_label="qa", model="testlist"))

    def by_visibility(self, groups):
        """Narrow to collections visible to `groups`.

        `groups` of None means do not narrow at all, for users who hold
        `qa.can_review_non_visible_tli`.  See `sees_all_collections`.
        """
        if groups is None:
            return self.get_queryset()
        return self.get_queryset().filter(visible_to__in=groups)

    def active(self):
        return self.get_queryset().filter(active=True)

    def inactive(self):
        return self.get_queryset().filter(active=False)


class UnitTestCollection(SchedulingMixin, models.Model):
    """keeps track of which units should perform which test lists at a given frequency"""
    id = models.AutoField(primary_key=True, verbose_name=("ID"))

    unit = models.ForeignKey(Unit, verbose_name=_l("Unit"), on_delete=models.CASCADE)

    frequency = models.ForeignKey(
        Frequency,
        verbose_name=_l("Frequency"),
        on_delete=models.SET_NULL,
        help_text=_l("Frequency with which this test list is to be performed"),
        null=True,
        blank=True,
        related_name='unittestcollections'
    )
    due_date = models.DateTimeField(verbose_name=_l("Due Date"), help_text=_l("Next time this item is due"), null=True, blank=True)
    auto_schedule = models.BooleanField(
        verbose_name=_l("Auto Schedule"),
        help_text=_l("If this is checked, due_date will be auto set based on the assigned frequency"),
        default=True,
    )

    assigned_to = models.ForeignKey(
        Group,
        verbose_name=_l("Assigned to"),
        on_delete=models.SET_NULL,
        help_text=_l("QC group that this test list should nominally be performed by"),
        null=True,
    )
    visible_to = models.ManyToManyField(
        Group,
        verbose_name=_l("Visible to"),
        help_text=_l("Select groups who will be able to see this test collection on this unit"),
        related_name="test_collection_visibility",
    )

    active = models.BooleanField(
        verbose_name=_l("Active"),
        help_text=_l("Uncheck to disable this test on this unit"),
        default=True,
        db_index=True,
    )

    limit = Q(app_label='qa', model='testlist') | Q(app_label='qa', model='testlistcycle')
    limit = {'app_label': 'qa', 'model__in': ['testlist', 'testlistcycle']}
    content_type = models.ForeignKey(
        ContentType,
        verbose_name=_l("Test List or Test List Cycle"),
        on_delete=models.PROTECT,
        limit_choices_to=limit,
        help_text=_l("Choose whether to use a Test List or Test List Cycle"),
    )
    object_id = models.PositiveIntegerField(
        verbose_name=_l("Tests collection"),
        help_text=_l("Choose the tests collection object to assign to the unit"),
    )
    tests_object = GenericForeignKey("content_type", "object_id")
    name = models.CharField(verbose_name=_l("Name"), max_length=255, db_index=True, default='', editable=False)

    last_instance = models.ForeignKey("TestListInstance", verbose_name=_l("Last Instance"), null=True, editable=False, on_delete=models.SET_NULL)

    objects = UnitTestListManager()

    class Meta:
        unique_together = (
            "unit",
            "frequency",
            "content_type",
            "object_id",
        )
        verbose_name_plural = _l("Assign Test Lists to Units")
        # ordering = ("testlist__name","testlistcycle__name",)
        permissions = (("can_view_overview", _l("Can view program overview")),
                       ("can_review_non_visible_tli", _l("Can view tli and utc not visible to user's groups")))

    def __str__(self):
        return self.name

    def save(self, force_insert=False, force_update=False, using=None, update_fields=None):
        self.name = self.tests_object.name
        super().save(
            force_insert=force_insert,
            force_update=force_update,
            using=using,
            update_fields=update_fields,
        )

    def get_absolute_url(self):
        return reverse("perform_qa", kwargs={"pk": self.pk})

    def last_instance_for_scheduling(self):
        """ return last test_list_instance with all valid tests """

        try:
            return self.testlistinstance_set.filter(
                in_progress=False,
                include_for_scheduling=True,
            ).exclude(testinstance__status__valid=False).latest("work_completed")
        except TestListInstance.DoesNotExist:
            pass

    def last_done_date(self):
        """return date this test list was last performed"""

        if hasattr(self, "last_instance") and self.last_instance is not None:
            return self.last_instance.work_completed

    def unreviewed_instances(self):
        """return a query set of all TestListInstances for this object that have not been fully reviewed"""

        return self.testlistinstance_set.filter(
            testinstance__status__requires_review=True,
        ).distinct().select_related("test_list")

    def unreviewed_test_instances(self):
        """return query set of all TestInstances for this object"""

        return TestInstance.objects.complete().filter(
            unit_test_info__unit=self.unit, unit_test_info__test__in=self.tests_object.all_tests()
        )

    def history(self, before=None):

        before = before or timezone.now()

        tlis = TestListInstance.objects.filter(unit_test_collection=self)

        if before is not None:
            tlis = tlis.filter(work_completed__lt=before)

        tlis = tlis.order_by("-work_completed").prefetch_related(
            "testinstance_set__status",
            "testinstance_set__reference",
            "testinstance_set__tolerance",
            "testinstance_set__unit_test_info",
            "testinstance_set__unit_test_info__unit",
            "testinstance_set__unit_test_info__test",
            "testinstance_set__created_by",
        )[:settings.NHIST]

        dates = []
        for tli in tlis:
            dates.append((tli.get_absolute_url(), tli.work_completed))

        instances = []
        for test in self.tests_object.ordered_tests():
            test_history = []
            for tli in tlis:
                match = [x for x in tli.testinstance_set.all() if x.unit_test_info.test == test]
                test_history.append((tli, match[0]) if match else (tli, None))

            instances.append((test, test_history))

        return instances, dates

    def next_list(self):
        """return next list to be completed from tests_object"""

        if not hasattr(self, "last_instance") or not self.last_instance:
            first = self.tests_object.first()
            if not first:
                return None, None
            return 0, first

        return self.tests_object.next_list(self.last_instance.day)

    def get_list(self, day=None):
        """return day and next list to be completed from tests_object"""

        if day is None:
            return self.next_list()

        return self.tests_object.get_list(day)



    def copy_references(self, dest_unit):

        all_tests = self.tests_object.all_tests()
        source_unit_test_infos = UnitTestInfo.objects.filter(
            test__in=all_tests, unit=self.unit
        ).select_related("reference", "tolerance")

        for source_uti in source_unit_test_infos:
            UnitTestInfo.objects.filter(
                test=source_uti.test, unit=dest_unit
            ).update(
                reference=source_uti.reference, tolerance=source_uti.tolerance
            )


class TestInstanceManager(models.Manager):

    def in_progress(self):
        return super().filter(test_list_instance__in_progress=True)

    def complete(self):
        return models.Manager.get_queryset(self).filter(test_list_instance__in_progress=False)


class TestInstance(models.Model):
    id = models.AutoField(primary_key=True, verbose_name=("ID"))
    """
    Model for storing actual value of a measured test as well as whether
    or not the test passed or failed along with the reference and tolerance
    that pass/fail was based on.
    """

    # review status
    status = models.ForeignKey(TestInstanceStatus, verbose_name=_l("Status"), on_delete=models.PROTECT)
    review_date = models.DateTimeField(verbose_name=_l("Review Date"), null=True, blank=True, editable=False)
    reviewed_by = models.ForeignKey(User, verbose_name=_l("Reviewed by"), on_delete=models.PROTECT, null=True, blank=True, editable=False)

    # did test pass or fail (or was skipped etc)
    pass_fail = models.CharField(verbose_name=_l("Pass Fail"), max_length=20, choices=PASS_FAIL_CHOICES, editable=False, db_index=True)

    # values set by user
    value = models.FloatField(
        verbose_name=_l("Value"),
        help_text=_l("For boolean Tests a value of 0 equals False and any non zero equals True"),
        null=True,
    )
    string_value = models.TextField(verbose_name=_l("String Value"), null=True, blank=True)
    date_value = models.DateField(verbose_name=_l("Date Value"), null=True, blank=True)
    datetime_value = models.DateTimeField(verbose_name=_l("Datetime Value"), null=True, blank=True)
    json_value = JSONField(
        verbose_name=_l("JSON Value"),
        blank=True,
        null=True,
        help_text=_l(
            "Currently used to store results of upload file analysis. Allows you to retrieve results of "
            "file upload analysis without having to reanalyze the file"
        ),
    )

    skipped = models.BooleanField(verbose_name=_l("Skipped"), help_text=_l("Was this test skipped for some reason (add comment)"), default=False)
    comment = models.TextField(verbose_name=_l("Comment"), help_text=_l("Add a comment to this test"), null=True, blank=True)

    # reference used
    reference = models.ForeignKey(Reference, verbose_name=_l("Reference"), null=True, blank=True, editable=False, on_delete=models.PROTECT)
    tolerance = models.ForeignKey(Tolerance, verbose_name=_l("Tolerance"), null=True, blank=True, editable=False, on_delete=models.PROTECT)

    unit_test_info = models.ForeignKey(UnitTestInfo, verbose_name=_l("Unit Test Info"), on_delete=models.PROTECT, editable=False)

    # keep track if this test was performed as part of a test list
    test_list_instance = models.ForeignKey("TestListInstance", verbose_name=_l("Test List Instance"), on_delete=models.CASCADE, editable=False)

    work_started = models.DateTimeField(verbose_name=_l("Work Started"), editable=False, db_index=True)

    # when was the work actually performed
    work_completed = models.DateTimeField(verbose_name=_l("Work Completed"), default=timezone.now, db_index=True)  # help_text is set by the form; see faults.models.Fault.occurred

    order = models.PositiveIntegerField(verbose_name=_l("Order"), default=0)

    # for keeping a very basic history
    created = models.DateTimeField(verbose_name=_l("Created"), default=timezone.now)
    created_by = models.ForeignKey(
        User,
        verbose_name=_l("Created by"),
        on_delete=models.PROTECT,
        editable=False,
        related_name="test_instance_creator",
    )
    modified = models.DateTimeField(verbose_name=_l("Modified"), auto_now=True)
    modified_by = models.ForeignKey(
        User,
        verbose_name=_l("Modified by"),
        on_delete=models.PROTECT,
        editable=False,
        related_name="test_instance_modifier",
    )

    objects = TestInstanceManager()

    __test__ = False  # supress pytest warning

    class Meta:
        # ordering = ("work_completed",)
        get_latest_by = "work_completed"
        verbose_name = _l("Test Instance")
        verbose_name_plural = _l("Test Instances")
        permissions = (
            ("can_view_history", _l("Can see test history when performing QC")),
            ("can_view_charts", _l("Can view charts of test history")),
            ("can_review", _l("Can review & approve tests")),
            ("can_skip_without_comment", _l("Can skip tests without comment")),
            ("can_review_own_tests", _l("Can review & approve  self-performed tests")),
        )

    def __str__(self):
        """return display representation of object"""
        return "TestInstance(pk=%s)" % self.pk

    def save(self, *args, **kwargs):

        # if caller has already calculated pass_fail, we don't need to do it again
        do_pass_fail = kwargs.pop('calculate_pass_fail', True)
        if do_pass_fail:
            self.calculate_pass_fail()
        super().save(*args, **kwargs)



    def difference(self):
        """return difference between instance and reference"""
        return self.value - self.reference.value

    def difference_wraparound(self):
        """return difference between instance and reference"""

        t = self.unit_test_info.test
        ref = self.reference.value
        if self.value > ref:
            wrap_distance = abs(t.wrap_high - self.value) + abs(ref - t.wrap_low)
            direct_distance = abs(self.value - ref)
            direct_closer = direct_distance <= wrap_distance
            return direct_distance if direct_closer else -wrap_distance
        elif self.value < ref:
            wrap_distance = abs(self.value - t.wrap_low) + abs(t.wrap_high - ref)
            direct_distance = abs(ref - self.value)
            direct_closer = direct_distance <= wrap_distance
            return -direct_distance if direct_closer else wrap_distance

        return 0

    def percent_difference(self):
        """return percent difference between instance and reference"""
        if self.reference.value == 0:
            raise ZeroDivisionError("Tried to calculate percent diff with a zero reference value")
        return 100. * (self.value - self.reference.value) / float(self.reference.value)

    def bool_pass_fail(self):
        diff = abs(self.reference.value - self.value)
        if diff > EPSILON:
            if self.tolerance:
                self.pass_fail = TOLERANCE if self.tolerance.bool_warning_only else ACTION
            else:
                self.pass_fail = ACTION
        else:
            self.pass_fail = OK

    def string_pass_fail(self):

        choice = self.string_value.lower()

        if choice in [x.lower() for x in self.tolerance.pass_choices()]:
            self.pass_fail = OK
        elif choice in [x.lower() for x in self.tolerance.tol_choices()]:
            self.pass_fail = TOLERANCE
        else:
            self.pass_fail = ACTION

    def float_pass_fail(self):
        diff = self.calculate_diff()

        t = self.tolerance
        al, tl, th, ah = t.act_low, t.tol_low, t.tol_high, t.act_high
        al = al if al is not None else -1E99
        tl = tl if tl is not None else -1E99
        th = th if th is not None else 1E99
        ah = ah if ah is not None else 1E99

        on_action_border = utils.almost_equal(diff, al) or utils.almost_equal(diff, ah)
        on_tolerance_border = utils.almost_equal(diff, tl) or utils.almost_equal(diff, th)
        inside_action = (al <= diff <= ah) or on_action_border
        inside_tolerance = (tl <= diff <= th) or on_tolerance_border

        if not inside_action:
            self.pass_fail = ACTION
        elif not inside_tolerance:
            self.pass_fail = TOLERANCE
        else:
            self.pass_fail = OK

    def calculate_diff(self):
        if not (self.tolerance and self.reference and self.unit_test_info.test):
            return

        if self.unit_test_info.test.type == WRAPAROUND:
            diff = self.difference_wraparound()
        elif self.tolerance.type == ABSOLUTE:
            diff = self.difference()
        else:
            diff = self.percent_difference()
        return diff

    def calculate_pass_fail(self):
        """set pass/fail status of the current value"""

        num_value_null = self.value is None
        string_value_null = self.string_value in (None, '')
        date_value_null = self.date_value is None
        datetime_value_null = self.datetime_value is None

        value_null = num_value_null and string_value_null and date_value_null and datetime_value_null

        if ((self.skipped and not self.unit_test_info.test.hidden) or
            (value_null and self.test_list_instance.in_progress)):
            self.pass_fail = NOT_DONE
        elif self.unit_test_info.test.is_boolean() and self.reference:
            self.bool_pass_fail()
        elif self.unit_test_info.test.is_string_type() and self.tolerance:
            self.string_pass_fail()
        elif self.reference and self.tolerance and not value_null:
            self.float_pass_fail()
        else:
            # no tolerance and/or reference set
            self.pass_fail = NO_TOL

    def get_value(self):
        if self.unit_test_info.test.is_upload():
            return self.attachment_set.first()
        if self.unit_test_info.test.is_string_type():
            return self.string_value
        elif self.unit_test_info.test.is_boolean():
            return bool(self.value)
        elif self.unit_test_info.test.is_date():
            return self.date_value
        elif self.unit_test_info.test.is_datetime():
            return self.datetime_value

        return self.value

    def auto_review(self, has_tli_comment=None):
        """set review status of the current value if allowed"""

        if has_tli_comment is None:
            # allow caller to control whether or not we need to check
            # if tli has a comment or not
            has_tli_comment = self.test_list_instance.comments.all().exists()

        has_comment = self.comment or has_tli_comment
        if has_comment and not self.skipped:
            return
        rule_id = self.unit_test_info.test.autoreviewruleset_id
        if rule_id:
            rules = autoreviewruleset_cache(rule_id)
            status = rules.get(self.pass_fail)
            if status:
                self.status = status
                self.review_date = timezone.now()



    @property
    def empty(self):
        null_num = self.value is None
        null_str = self.string_value in ["", None]
        null_date = self.date_value is None
        null_dt = self.datetime_value is None
        return null_num and null_str and null_date and null_dt

    def value_display(self, coerce_numerical=True):
        """If coerce_numerical=False, the actual value will be returned rather than coercing to string representation"""

        if self.skipped:
            return _("Skipped")
        elif self.empty:
            return NOT_DONE_DISP

        test = self.unit_test_info.test
        if test.is_boolean():
            if not coerce_numerical:
                return self.value
            return _("Yes") if int(self.value) == 1 else _("No")
        elif test.is_upload():
            return self.upload_link()
        elif test.is_string_type():
            return self.string_value
        elif test.is_date():
            return format_as_date(self.date_value)
        elif test.is_datetime():
            return format_datetime(self.datetime_value)
        elif test.is_numerical_type() and not coerce_numerical:
            return self.value
        elif test.formatting:
            try:
                return test.formatting % self.value
            except:  # noqa: E722
                pass

        try:
            return "%.4g" % self.value
        except TypeError:
            # value stored as wrong type? e.g. Test started as string type and then was
            # modified directly to be a numerical type. Rare but possible and causes
            # 500's wherever that value is displayed. Instead try to fall back on
            # first truthy value
            return str(self.date_value or self.datetime_value or self.value or self.string_value)

    def diff_display(self):
        display = ""

        if self.unit_test_info.test.is_numerical_type() and self.value is not None:
            try:
                diff = self.calculate_diff()
                if diff is not None:
                    display = "%.4g" % diff
                    if self.tolerance and self.tolerance.type == PERCENT:
                        display += "%"
            except ZeroDivisionError:
                display = _("Zero ref with % diff tol")
        return display

    def upload_link(self):
        attachment = self.attachment_set.first()
        if attachment is None:
            return None
        name = attachment.attachment.name.split("/")[-1]
        return '<a href="%s" title="%s">%s</a>' % (attachment.attachment.url, name, name)

    def upload_name(self):
        attachment = self.attachment_set.first()
        if attachment is None:
            return None
        return attachment.attachment.name.split("/")[-1]

    def image_url(self):

        attachment = self.attachment_set.first()
        if attachment is None:
            return None

        return attachment.attachment.url


class TestListInstanceManager(models.Manager):

    def unreviewed(self):
        return self.complete().filter(all_reviewed=False).order_by("-work_completed")

    def unreviewed_count(self):
        # future note: doing something like:
        # return len([v == (False, False) for v in self.get_queryset().values_list("in_progress", "all_reviewed")])
        # may be significantly faster for postgres than using count()
        return self.unreviewed().count()

    def your_unreviewed(self, user):
        return self.complete().filter(
            all_reviewed=False,
            unit_test_collection__visible_to__in=user.groups.all(),
        ).order_by("-work_completed").distinct()

    def your_unreviewed_count(self, user):
        return self.your_unreviewed(user).count()

    def in_progress(self, user=None):
        qs = self.get_queryset().filter(in_progress=True)
        if user:
            # visible_groups_for() returns None for a user who sees all
            # collections, meaning do not narrow. Narrowing by
            # user.groups.all() instead left a superuser in no groups unable to
            # resume a list they had just started and saved: they could perform
            # it, and then it was absent from In Progress.
            groups = visible_groups_for(user)
            if groups is not None:
                qs = qs.filter(unit_test_collection__visible_to__in=groups).distinct()
        return qs.order_by("-work_completed")

    def your_in_progress_count(self, user):
        return self.in_progress(user).count()

    def complete(self):
        return self.get_queryset().filter(in_progress=False).order_by("-work_completed")

    def user_unreviewed_counts(self):
        return {
            u.id: self.unreviewed().filter(unit_test_collection__visible_to__in=u.groups.all()).distinct().count()
            for u in User.objects.filter(is_active=True)
        }


class TestListInstance(models.Model):
    """Container for a collection of QC :model:`TestInstance`s

    When a user completes a test list, a collection of :model:`TestInstance`s
    are created.  TestListInstance acts as a containter for the collection
    of values so that they are grouped together and can be queried easily.

    """
    id = models.AutoField(primary_key=True, verbose_name=("ID"))

    unit_test_collection = models.ForeignKey(UnitTestCollection, verbose_name=_l("Unit Test Collection"), on_delete=models.PROTECT, editable=False)
    test_list = models.ForeignKey(TestList, verbose_name=_l("Test List"), on_delete=models.PROTECT, editable=False)

    work_started = models.DateTimeField(verbose_name=_l("Work Started"), db_index=True)
    work_completed = models.DateTimeField(verbose_name=_l("Work Completed"), default=timezone.now, db_index=True, null=True)

    due_date = models.DateTimeField(
        verbose_name=_l("Due Date"),
        null=True,
        blank=True,
        help_text=_l('When was this session due when it was performed'),
    )

    # comment = models.TextField(help_text=_("Add a comment to this set of tests"), null=True, blank=True)
    comments = GenericRelation(Comment, object_id_field='object_pk')

    in_progress = models.BooleanField(
        verbose_name=_l("In Progress"),
        help_text=_l(
            "Mark this session as still in progress so you can complete later (will not be submitted for review)"
        ),
        default=False,
        db_index=True,
    )

    flagged = models.BooleanField(
        verbose_name=_l("Flagged"),
        editable=False,
        help_text=_l("Used in cooperation with Boolean Tests to highlight this TestListInstance"),
        default=False,
    )
    user_key = models.CharField(
        verbose_name=_l("User Key"),
        help_text=_("Optional field that can be used to ensure uniqueness when posting results via the API"),
        unique=True,
        null=True,
        blank=True,
        max_length=255,
        default=None,
    )

    include_for_scheduling = models.BooleanField(
        verbose_name=_l("Include for Scheduling"),
        help_text=_l("Should this instance be considered when calculating due dates?"),
        default=True,
    )

    reviewed = models.DateTimeField(verbose_name=_l("Reviewed"), null=True, blank=True)
    reviewed_by = models.ForeignKey(
        User,
        verbose_name=_l("Reviewed by"),
        on_delete=models.PROTECT,
        editable=False,
        null=True,
        blank=True,
        related_name="test_list_instance_reviewer",
    )

    all_reviewed = models.BooleanField(verbose_name=_l("All Reviewed"), default=False)

    day = models.IntegerField(verbose_name=_l("Day"), default=0)

    # for keeping a very basic history
    created = models.DateTimeField(verbose_name=_l("Created"), auto_now_add=True)
    created_by = models.ForeignKey(
        User,
        verbose_name=_l("Created by"),
        on_delete=models.PROTECT,
        editable=False,
        related_name="test_list_instance_creator",
    )
    modified = models.DateTimeField(verbose_name=_l("Modified"))
    modified_by = models.ForeignKey(
        User,
        verbose_name=_l("Modified by"),
        on_delete=models.PROTECT,
        editable=False,
        related_name="test_list_instance_modifier",
    )

    objects = TestListInstanceManager()

    __test__ = False  # supress pytest warning

    class Meta:
        # ordering = ("work_completed",)
        get_latest_by = "work_completed"
        verbose_name_plural = _l("Test List Instances")
        permissions = (
            ("can_override_date", _l("Can override date")),
            ("can_perform_subset", _l("Can perform subset of tests")),
            ("can_view_completed", _l("Can view previously completed instances")),
            ("can_save_in_progress", _l("Can save test lists as 'In Progress'")),
        )

    def __str__(self):
        return "TestListInstance(pk=%s)" % self.pk

    def save(self, *args, **kwargs):
        if self.work_completed and self.work_completed == self.work_started:
            self.work_completed += timezone.timedelta(seconds=60)
        super().save(*args, **kwargs)

    def get_absolute_url(self):
        return reverse("view_test_list_instance", kwargs={"pk": self.pk})

    def pass_fail_status(self):
        """return string with pass fail status of this qa instance"""
        instances = list(self.testinstance_set.all())
        statuses = [(status, display, [x for x in instances if x.pass_fail == status])
                    for status, display in PASS_FAIL_CHOICES]
        return [x for x in statuses if len(x[2]) > 0]

    def pass_fail_summary(self):
        return {status[0]: len(status[2]) for status in self.pass_fail_status()}

    def duration(self):
        """return timedelta of time from start to completion"""
        return self.work_completed - self.work_started

    def status(self, queryset=None):
        """return string with review status of this qa instance"""
        if queryset is None:
            queryset = self.testinstance_set.prefetch_related("status").all()
        status_types = set([x.status for x in queryset])
        statuses = [(status, [x for x in queryset if x.status == status]) for status in status_types]
        return [x for x in statuses if len(x[1]) > 0]

    def review_summary(self, queryset=None):
        if queryset is None:
            queryset = self.testinstance_set.prefetch_related('status').all()
        comment_count = queryset.exclude(comment='').count() + self.comments.count()

        to_return = {
            status[0].slug: {
                'num': len(status[1]),
                'valid': status[0].valid,
                'reqs_review': status[0].requires_review,
                'default': status[0].is_default,
                'colour': status[0].colour
            } for status in self.status(queryset)
        }
        to_return['Comments'] = {'num': comment_count, 'is_comments': 1}
        return to_return

    def unreviewed_instances(self):
        return self.testinstance_set.filter(status__requires_review=True)

    def update_all_reviewed(self):

        self.all_reviewed = len(self.unreviewed_instances()) == 0

        # use update instead of save so we don't trigger save signal
        TestListInstance.objects.filter(pk=self.pk).update(all_reviewed=self.all_reviewed)

        return self.update_service_event_statuses()

    def update_service_event_statuses(self):
        # set linked service events to default status if not all reviewed.
        changed_se = []
        for rtsqa in self.rtsqa_for_tli.all():
            if not self.all_reviewed and rtsqa.service_event.service_status.rts_qa_must_be_reviewed:
                rtsqa.service_event.service_status = apps.get_model('service_log', 'ServiceEventStatus').get_default()
                rtsqa.service_event.save()
                changed_se.append(rtsqa.service_event_id)

        return changed_se

    def tolerance_tests(self):
        return self.testinstance_set.filter(pass_fail=TOLERANCE)

    def failing_tests(self):
        return self.testinstance_set.filter(pass_fail=ACTION)

    def history(self):
        # note when using, your view should likely prefetch and select related
        # as follows
        # prefetch_related = [
        #     "testinstance_set__unit_test_info__test",
        #     "testinstance_set__reference",
        #     "testinstance_set__tolerance",
        #     "testinstance_set__status",
        # ]
        # select_related = ["unittestcollection__unit"]

        # grab NHIST number of previous results
        tlis = TestListInstance.objects.filter(
            unit_test_collection=self.unit_test_collection,
        )

        if self.work_completed:
            tlis = tlis.filter(
                work_completed__lt=self.work_completed,
            )

        tlis = tlis.order_by("-work_completed").prefetch_related(
            "testinstance_set__status", "testinstance_set__reference", "testinstance_set__tolerance",
            "testinstance_set__unit_test_info__test", "testinstance_set__unit_test_info__unit",
            "testinstance_set__created_by", "testinstance_set__test_list_instance"
        )[:settings.NHIST]

        dates = []
        for tli in tlis:
            dates.append((tli.get_absolute_url(), tli.work_completed))

        instances = []
        # note sort  here rather than using self.testinstance_set.order_by(("order", "created")
        # because that causes Django to requery db and negates the advantage of using
        # prefetch_related above
        test_instances = sorted(self.testinstance_set.all(), key=lambda x: (x.order, x.created))
        for ti in test_instances:

            test_history = []
            for tli in tlis:
                q = tli.testinstance_set.all()
                match = [x for x in q if x.unit_test_info_id == ti.unit_test_info_id]
                test_history.append((tli, match[0]) if match else (tli, None))

            instances.append((ti, test_history))

        return instances, dates

    def sublist_borders(self):
        tis = self.testinstance_set.select_related("unit_test_info__test").order_by("order")
        tests = [ti.unit_test_info.test for ti in tis]
        borders = construct_sublist_borders(self.test_list, tests)
        return borders

    def str_verbose(self):
        return '%s (%s - %s)' % (self.pk, self.test_list.name, format_datetime(self.created))

    def str_summary(self):
        return '%s (%s%s)' % (
            self.pk, format_datetime(self.created), (' - ' + _("All reviewed")) if self.all_reviewed else ''
        )


class AutoSave(models.Model):
    id = models.AutoField(primary_key=True, verbose_name=("ID"))

    unit_test_collection = models.ForeignKey(
        UnitTestCollection,
        verbose_name=_l("Unit Test Collection"),
        on_delete=models.PROTECT,
        editable=False,
    )

    test_list = models.ForeignKey(
        TestList,
        verbose_name=_l("Test List"),
        on_delete=models.CASCADE,
        editable=False,
    )

    test_list_instance = models.ForeignKey(
        TestListInstance,
        verbose_name=_l("Test List Instance"),
        on_delete=models.CASCADE,
        editable=False,
        null=True,
    )

    work_started = models.DateTimeField(
        verbose_name=_l("Work Started"),
        null=True,
    )
    work_completed = models.DateTimeField(
        verbose_name=_l("Work completed"),
        null=True,
    )

    day = models.IntegerField(
        verbose_name=_l("Day"),
        default=0,
    )

    created = models.DateTimeField(
        verbose_name=_l("Created"),
        auto_now_add=True,
    )
    created_by = models.ForeignKey(
        User,
        verbose_name=_l("Created By"),
        on_delete=models.PROTECT,
        editable=False,
        related_name="autosave_creator",
    )

    modified = models.DateTimeField(
        verbose_name=_l("Modified"),
        auto_now=True,
    )
    modified_by = models.ForeignKey(
        User,
        verbose_name=_l("Modified By"),
        on_delete=models.PROTECT,
        editable=False,
        related_name="autosave_modifier",
    )

    data = JSONField(
        verbose_name=_l("Data"),
        blank=True,
        help_text=_l("Autosaved data"),
    )

    class Meta:
        verbose_name = _l("Auto Save")
        verbose_name_plural = _l("Auto Saves")

    def __str__(self):
        return "AutoSave(%s)" % self.pk


class TestListCycleManager(models.Manager):

    def get_by_natural_key(self, slug):
        return self.get(slug=slug)


class TestListCycle(TestCollectionInterface, TestPackMixin):
    """
    A basic model for creating a collection of test lists that cycle
    based on the list that was last completed.
    """

    NK_FIELDS = ['slug']

    DAY = "day"
    TEST_LIST_NAME = "tlname"
    DAY_OPTIONS_TEXT_CHOICES = (
        (DAY, _l("Day")),
        (TEST_LIST_NAME, _l("Test List Name")),
    )

    test_lists = models.ManyToManyField(TestList, verbose_name=_l("Test Lists"), through="TestListCycleMembership")
    drop_down_label = models.CharField(
        max_length=128,
        default=_l("Choose Day"),
        help_text=_l("Text to be shown alongside the drop down list for selecting the cycle day to perform."),
    )
    day_option_text = models.CharField(
        max_length=8,
        choices=DAY_OPTIONS_TEXT_CHOICES,
        default=DAY,
        help_text=_l("Should the drop down show the day number or test list name?"),
    )
    utcs = GenericRelation(UnitTestCollection, related_query_name='test_list_cycle')

    objects = TestListCycleManager()

    class Meta:
        ordering = ("name",)
        verbose_name_plural = _l("Test List Cycles")

    def __str__(self):
        return _(self.name)

    def __len__(self):
        """return the number of test_lists"""
        if self.pk:
            return self.test_lists.count()
        else:
            return 0

    def save(self, force_insert=False, force_update=False, using=None, update_fields=None):  # noqa: DJ012
        super().save(
            force_insert=force_insert,
            force_update=force_update,
            using=using,
            update_fields=update_fields,
        )
        self.utcs.update(name=self.name)



    def test_list_members(self):
        """return all days from this collection"""
        return self.test_lists.all()

    def first(self):
        """return first in order membership obect for this cycle"""
        try:
            return self.testlistcyclemembership_set.all()[0].test_list
        except IndexError:
            return None

    def all_lists(self):
        """return queryset for all children lists of this cycle including sublists"""
        query = TestList.objects.none()
        for test_list in self.test_lists.all():
            query |= test_list.all_lists()

        return query.distinct()

    def all_tests(self):
        """return all test members of cycle members (including sublists)"""
        query = Test.objects.none()
        for test_list in self.test_lists.all():
            query |= test_list.all_tests()
        return query.distinct()

    ordered_tests = all_tests

    def get_list(self, day=0):
        """get actual day and test list for given input day"""
        try:
            membership = self.testlistcyclemembership_set.get(order=day)
            return day, membership.test_list
        except TestListCycleMembership.DoesNotExist:
            return None, None

    def next_list(self, day):
        """return day and test list following input day in cycle order"""

        try:
            return day + 1, self.testlistcyclemembership_set.get(order=day + 1).test_list
        except (TypeError, TestListCycleMembership.DoesNotExist):
            first = self.first()
            if not first:
                return None, None
            return 0, self.first()

    def days_display(self):
        names = self.testlistcyclemembership_set.values_list("test_list__name", flat=True)
        days = list(range(1, len(names) + 1))
        if self.day_option_text == self.TEST_LIST_NAME:
            return list(zip(days, names))

        return [(d, _("Day %(day_number)d") % {'day_number': d}) for d in days]

    @classmethod
    def get_testpack_fields(cls):
        exclude = ["id", "created", "created_by", "modified", "modified_by"]
        return [f.name for f in cls._meta.concrete_fields if f.name not in exclude]

    def get_testpack_dependencies(self):

        all_lists = list(self.all_lists())

        sublists = []
        for tl in all_lists:
            sublists += list(tl.sublist_set.all())

        test_list_memberships = []
        for tl in all_lists:
            test_list_memberships += list(tl.testlistmembership_set.all())

        all_tests = list(self.all_tests())

        return [
            (Category, [s.category for s in all_tests]),
            (Test, all_tests),
            (TestListMembership, test_list_memberships),
            (TestList, all_lists),
            (Sublist, sublists),
            (TestListCycleMembership, self.testlistcyclemembership_set.all()),
        ]

    def natural_key(self):
        return (self.slug,)


class TestListCycleMembershipManager(models.Manager):

    def get_by_natural_key(self, test_list_slug, cycle_slug):
        return self.get(test_list__slug=test_list_slug, cycle__slug=cycle_slug)


class TestListCycleMembership(models.Model):
    """M2M model for ordering of test lists within cycle"""

    NK_FIELDS = ['cycle', 'test_list']

    test_list = models.ForeignKey(TestList, verbose_name=_l("Test List"), on_delete=models.CASCADE)
    cycle = models.ForeignKey(TestListCycle, verbose_name=_l("Cycle"), on_delete=models.CASCADE)
    order = models.IntegerField(verbose_name=_l("Order"))

    objects = TestListCycleMembershipManager()

    class Meta:
        ordering = ("order",)
        verbose_name = _l("Test List Cycle Membership")
        verbose_name_plural = _l("Test List Cycle Memberships")

        # note the following won't actually work because when saving multiple
        # memberships they can have the same order temporarily when orders are changed
        # unique_together = (("order", "cycle"),)

    def __str__(self):
        return "TestListCycleMembership(pk=%s)" % self.pk

    @classmethod
    def get_testpack_fields(cls):
        exclude = ["id"]
        return [f.name for f in cls._meta.concrete_fields if f.name not in exclude]

    def natural_key(self):
        return self.cycle.natural_key() + self.test_list.natural_key()

    natural_key.dependencies = ["qa.testlistcycle", "qa.testlist"]


def construct_sublist_borders(test_list, tests=None):
    """

    Return indexes where visible marks should be shown for sublists
    with visibility enabled.

    Note this is pretty hacky since the tests belonging to the test list
    and sublists may have changed in the meantime.

    """

    borders = {
        'starts': {
            0: {
                'class': 'first'
            },
        },
        'ends': {(len(tests) - 1): "__end__"},
    }

    test_sublist = {}
    for sublist in test_list.get_children():
        test_sublist.update({t.pk: sublist for t in sublist.child.ordered_tests()})

    current_sub_being_outlined = None

    for i, test in enumerate(tests):
        test_part_of_sublist = test.pk in test_sublist
        if test_part_of_sublist:
            sublist = test_sublist[test.pk]
            if current_sub_being_outlined:
                same_sublist = sublist == current_sub_being_outlined
                if not same_sublist:
                    borders['ends'][i - 1] = True
                    if sublist.outline:
                        current_sub_being_outlined = sublist
                        borders['starts'][i] = {
                            'class': 'sublist',
                            'sublist': sublist.pk,
                            'name': sublist.child.name,
                            'description': sublist.child.description,
                        }
                    else:
                        current_sub_being_outlined = False
            else:
                if sublist.outline:
                    current_sub_being_outlined = sublist
                    borders['starts'][i] = {
                        'class': 'sublist',
                        'sublist': sublist.pk,
                        'name': sublist.child.name,
                        'description': sublist.child.description,
                    }
                else:
                    current_sub_being_outlined = None
        elif current_sub_being_outlined:
            borders['ends'][i - 1] = True
            current_sub_being_outlined = None

    if current_sub_being_outlined:
        borders['ends'][i] = True
    return borders
