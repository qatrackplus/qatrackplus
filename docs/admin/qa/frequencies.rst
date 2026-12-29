.. _qa_frequencies:

Frequencies & Scheduling
========================

When a :ref:`test list is assigned to a unit <qa_assign_to_unit>` you give it a
frequency or schedule with which it should be performed. This frequency
determines when a test list is show as being due/overdue on a unit.

Frequencies can be configured from the main admin page by clicking on the
**Frequencis** link in the **QC** section.


How Frequencies work
--------------------

Prior to version 3.1.0, QATrack+ used an "offset" system for deciding whether a
test list is not due, due or overdue. Anytime a test list was performed, its
due date was set a certain number of days (the `Due Interval`) from todays
date.  While this method of scheduling is still possible, v3.1.0 introduced a
more flexible scheduling system based on recurrence rules (RFC 5545) similar to
what you would find in other calendar applications. Recurrence rules allow you
to specify schedules like "Every Mon, Wed, Fri", "The First Monday of Every
Month", or like in prior versions “28 days after today”.

Since, QC data is not always collected on the exact day it is scheduled,
QATrack+ uses the concept of a "QC Window" where a QC Window is defined as some
number of days before the due date of a test list (the Start Interval), up
until the date when a test list should be marked as overdue (the End Interval).
If a Test List is performed within its QC Window (or indeed after the QC Window
expires) then the due date will be set forward until the next instance of the
recurrence rule.  If a Test List is performed prior to its QC Window, the due
date will *not* be moved forward (this is the primary difference between the
previous scheduling system).  The following diagram may be helpful in
understanding this system:

.. figure:: images/frequencies_new.png
   :alt: QC window scheduling model of QATrack+

   QC window scheduling model of QATrack+


Lets look at a couple of examples to demonstrate this system:

#. A test list is scheduled with a recurrence rule of “The 1st of every month”
   with a Start Interval of 7 days and an End Interval also set to 7 days.  The
   due date is currently set to Dec 1st.  If the test list is performed any
   time before Nov 24th, the due date will stay as Dec 1st since the QC was
   performed prior to the QC window start.

#. Same schedule as above, except the test list is now performed on Nov 27th,
   prior to the due date, but within the QC Window.  In this case the due date
   will be set to Jan 1st since the QC was performed within the QC window.

#. Same schedule as above but the unit has an extended down time and the test
   list is not performed until Jan 10th over a month after its due date.  In
   this case, since the test list is past due, its due date will be set to the
   next occuring instance of the recurrance rule, Feb 1st.

#. A test list is scheduled with a recurrence rule of “Every 28 days” with a
   null Start Interval and an End Interval of 7 days.  The due date is
   currently set to Dec 1st.  A user performs the test list on Nov 14th.  In
   this case, since no Start Interval is defined, the due date will be set
   forward 28 days to to Dec 12th.  This is analogous to the offset system used
   in versions prior to v3.1.0.

A frequency doesn't need a repeating rule at all: you can build one from a list
of specific dates instead, for QC that follows a calendar of its own. The QC
Window works the same way as it does for a repeating rule. With a Start
Interval, performing the test list within its QC Window (or after it) moves the
due date forward to the next date on the list, and performing it before the QC
Window leaves the due date unchanged. With no Start Interval, the due date is
the first date on the list after the test list was performed, so QC done ahead
of a date does not count for that date: set a Start Interval if QC done a few
days early should count. Keep the Start Interval shorter than the gap between
your dates: if the QC Window for the next date is already open, one result
counts for both dates and the next date is skipped.

A test list that doesn't have a due date yet, for example because it has never
been performed, works a little differently. There is no current due date to
compare with, so performing it sets the due date to the next date on the list,
even if it was performed within that date's QC Window. When there is a Start
Interval, reviewing that result then moves the due date on to the following
date. The one exception is the last date on the list when there is a Start
Interval: performing the test list within its QC Window counts for that date.

Once the test list has been performed for the last date (or any time after it),
there is no next date, so it no longer has a due date and won't be shown as due
or overdue. The same is true of a service event schedule that uses such a
frequency. Remember to add more dates before you run out: adding them afterwards
doesn't bring the due date back by itself. The next time the test list is
performed, or its latest result is reviewed, it gets a due date again, and that
can be a date you have already done if it was done early. After adding dates to
a frequency that has run out, check the due date of each test list that uses it
and, if it is blank or wrong, set it by hand where the
:ref:`test list is assigned to the unit <qa_assign_to_unit>`.

A frequency made only of exclusions, with no rules or dates to exclude them
from, can't be saved.


Due Dates in the User Interface
-------------------------------

If a Test List has not reached its next due date, the due date will be shown in
green.

.. figure:: images/not_due.png
   :alt: Test list that is not yet due

   Test list that is not yet due

When a test list reaches its due date it will be shown in yellow.

.. figure:: images/due.png
   :alt: Test list that is now due

   Test list that is now due

Finally if a test list has not been completed within the QC window
(`window_end` days after the due date) it will be shown in red.

.. figure:: images/overdue.png
   :alt: Test list that is now over due

   Test list that is now over due

Hovering over any due date will show the test lists current QC window:

.. figure:: images/due_date_hover.png
   :alt: Hovering over a due date status to reveal the QC window

   Hovering over a due date status to reveal the QC window


Example Frequencies
-------------------

A weekly every Wednesday frequency, which also demonstrates the viewing of
the recurrence rules on a calendar.

.. figure:: images/freq_everywed.png
   :alt: Every Wednesday Frequency

   Every Wednesday frequency configuration

A "classic" daily frequency that sets the due date to tomorrow, no matter what
day it is performed on:

.. figure:: images/freq_daily.png
   :alt: Daily frequency configuration

   Daily frequency configuration


A frequency for tests that must be performed at least once a week (Mon - Fri). Nominal due date
is set to Wed with a window of 2 days on either side. :

.. figure:: images/freq_onceaweek.png
   :alt: Once a week frequency configuration

   Once a week frequency configuration


A frequency for tests that must be performed the first Monday of every other month.

.. figure:: images/freq_firstmondayeveryothermonth.png
   :alt: First monday of every other month configuration

   First monday of every other month configuration
