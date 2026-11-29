"""Session-scoped record that a login has proven it knows a specific
bearer's phone number (§5.2 access-control note in SPEC.md). Object-level
access to a Bearer — in the admin or via the intake form — requires both
the normal Django permission AND this verification, so knowing/guessing a
bearer's id is never enough on its own.

Superusers and Site Admins bypass this (a deliberate choice, not an
oversight): the phone-gate protects against Passport Loggers casually
browsing bearer PII by role alone, but superusers and Site Admins are the
most trusted tiers, administering the app — see SPEC.md §5.2. (Site
Admins were added 2 Oct 2026: MARK has effectively one, who needs to
correct bearers without knowing their phone number.)"""

from django.contrib.auth.models import Permission
from django.db.models import Q

from .models import Season


def mark_bearer_verified(request, bearer_id):
    verified = set(request.session.get('verified_bearer_ids', []))
    verified.add(int(bearer_id))
    request.session['verified_bearer_ids'] = list(verified)


def is_bearer_verified(request, bearer_id):
    if is_privileged(request.user):
        return True
    # bearer_id can come straight from a POST body (bearer_save_view,
    # submission_save_view) — a malformed value is simply unverified, not a
    # server error.
    try:
        bearer_id = int(bearer_id)
    except (TypeError, ValueError):
        return False
    return bearer_id in request.session.get('verified_bearer_ids', [])


def is_privileged(user):
    """Superuser or Site Admin: exempt from the phone-gate and the Save &
    Exit lock."""
    return user.is_superuser or is_site_admin(user)


def is_logging_closed():
    """Passport logging is over for the current season (Season.logging_open
    unticked): no one — Site Admins and superusers included — can log or
    change submissions through the intake form or the admin. Bearers'
    contact details stay editable in the admin for Site Admins/superusers
    (see is_bearer_editable): that isn't logging and touches no stamps."""
    season = Season.objects.current()
    return season is not None and not season.logging_open


def is_submission_editable(user, submission):
    """A submission becomes read-only to a Passport Logger the first time it
    is saved & exited (PassportSubmission.locked_at gets set by
    submission_save_view) — even a later visit that would otherwise add more
    stamps to the same bearer's season record is blocked once that's
    happened. Site Admins and superusers are exempt, same tier as the other
    checks in this module — except for a voided submission
    (PassportSubmission.void), which no one can edit."""
    if submission.voided_at is not None:
        return False
    if submission.season.raffle_tickets_frozen:
        # Frozen tickets (Season.raffle_tickets_frozen): no one can change a
        # submission, so stamps can't drift away from the issued tickets.
        return False
    if not submission.season.logging_open:
        # Logging closed (Season.logging_open): no one, privileged or not.
        return False
    if is_privileged(user):
        return True
    return submission.locked_at is None


def is_bearer_editable(user, bearer):
    """A bearer's own details follow their current season's submission lock
    (see is_submission_editable) — once that submission has been saved &
    exited, a Logger can no longer edit the bearer either. A bearer with no
    submission yet this season (a brand-new entry, or a returning bearer in
    a new season) is unaffected."""
    if is_privileged(user):
        return True
    season = Season.objects.current()
    if season is None:
        return True
    if not season.logging_open:
        return False
    return not bearer.submissions.filter(season=season, locked_at__isnull=False).exists()


def is_site_admin(user):
    """The single source of truth for "site admin" access (dashboard, audit
    log, raffle export, and the raw admin index for non-superusers) — a real
    Django permission (passports.is_site_admin, granted to the Site Admin
    group by default) instead of a group-name string, so renaming or
    reorganizing that group can't silently break authorization in three
    unrelated places (config/urls.py, passports/admin.py, passports/views.py)
    that each used to check it independently.

    Deliberately bypasses user.has_perm()'s built-in "active superusers have
    every permission" shortcut and checks the grant itself instead — some
    callers (root_redirect) need to tell a plain superuser apart from one
    who's also (explicitly) a site admin; callers that want superusers
    folded in too check `user.is_superuser` themselves alongside this."""
    if not user.is_authenticated:
        return False
    return Permission.objects.filter(
        content_type__app_label='passports', codename='is_site_admin'
    ).filter(Q(user=user) | Q(group__user=user)).exists()
