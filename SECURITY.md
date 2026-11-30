# Security policy

QATrack+ is used by radiation therapy and diagnostic imaging clinics, so we
take security reports seriously and are grateful to anyone who takes the time
to send one. Thank you for helping keep clinics and their patients safe.

If you think a problem is sensitive, please report it privately (see below).
If you're not sure, private is the safer choice. Public issues are still
welcome for anything you're comfortable sharing openly.

## Scope

QATrack+ is designed to run on a clinic's internal network, not to be exposed
directly to the internet (see the [README](README.md)). That isn't changing:
the project doesn't have the resources or the expertise to support other kinds
of deployment.

That expectation doesn't decide what's worth reporting, though. **We want to
hear about every kind of security problem, however QATrack+ is deployed** —
whether it affects an anonymous visitor, any signed-in user, or someone who
can see or change data they shouldn't. You don't need to work out first
whether something is in scope. If in doubt, send it.

## Reporting a vulnerability privately

- **GitHub private vulnerability reporting.** Use the **Report a
  vulnerability** button on the repository's
  [Security tab](https://github.com/qatrackplus/qatrackplus/security). Your
  report is visible only to you and the maintainers, and we can work on a fix
  together in a private advisory.
- **Email** the maintainer at
  [medphys@crcrewso.ca](mailto:medphys@crcrewso.ca), with "QATrack+ security"
  in the subject line.

It helps a lot if your report includes:

- the QATrack+ version (shown in the footer of every page, e.g.
  "QATrack+ v4.0.2"), and how it is deployed (Linux, Windows, Docker) and on
  which database;
- what the problem is and what an attacker could do with it — for example,
  which kind of user (anonymous, any signed-in user, a user without a given
  permission) can reach it;
- steps to reproduce it, or a proof of concept;
- any fix or workaround you have in mind.

You don't need to have everything worked out before writing to us. A partial
report is far better than none.

## What happens next

QATrack+ is maintained by volunteers, so we can't promise fixed response times,
but we will:

- let you know we've received your report;
- keep you updated as we confirm the problem and work on a fix;
- agree with you on when the details are made public, normally once a fixed
  release is available;
- credit you in the release notes and advisory, if you'd like to be credited.

Please give us a reasonable chance to release a fix before sharing the details
with anyone else.

## Supported versions

Security fixes are made on these lines:

| Version             | Receives security fixes          |
| ------------------- | -------------------------------- |
| 4.0.x               | Yes, as a new patch release      |
| `develop` (for 4.1) | Yes                              |

We want to hear about problems in **any** version, older ones included. A
problem found in an old release often still affects the current one, and even
when it doesn't, knowing about it helps us advise the clinics still running it.

## Help applying a fix

If you need help deploying a security fix on an active installation —
including upgrading an older one — you're welcome to ask by the same email or
on the [QATrack+ Google Group](https://groups.google.com/g/qatrack). We'll help
where we can, case by case and as our resources allow.
