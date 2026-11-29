import time

from django.contrib import admin, messages
from django.contrib.admin import helpers
from django.contrib.admin.templatetags.admin_list import _boolean_icon
from django.contrib.admin.views.main import ChangeList
from django.db.models import Count, F, OuterRef, Q, Subquery
from django.shortcuts import redirect
from django.template.response import TemplateResponse
from django.urls import reverse
from django.utils.html import format_html
from simple_history.admin import SimpleHistoryAdmin

from .access import (
    is_bearer_editable,
    is_bearer_verified,
    is_privileged,
    is_site_admin,
    is_submission_editable,
    mark_bearer_verified,
)
from .emailing import BULK_SEND_INTERVAL_SECONDS, send_confirmations, send_submission_confirmation
from .models import (
    Bearer,
    EmailCampaign,
    EmailCampaignRecipient,
    PassportSubmission,
    PublicMessage,
    RaffleExport,
    RaffleTicket,
    RaffleWinner,
    Season,
    Venue,
    VenueSeason,
)
from .phone import normalize_uk_phone

# Per-run cap for the "send confirmation email" admin action — at
# emailing.BULK_SEND_INTERVAL_SECONDS apiece, ~30s of sending, well inside
# a typical web request timeout.
CONFIRMATION_RETRY_BATCH_LIMIT = 50

admin.site.site_header = "MARK Passport Administration"
admin.site.site_title = "MARK Passport Administration"
admin.site.index_title = "MARK Passport Administration"

_default_admin_index = admin.site.index


def _role_aware_admin_index(request, extra_context=None):
    """`config.urls.root_redirect` already sends non-superusers to the
    intake landing page instead of the raw admin — but that only fires for
    the bare `/`. A non-superuser who lands on `/admin/` itself (bookmark,
    typed URL, or the admin login's own default `next`) skipped that
    routing entirely. Applying the same rule here keeps it consistent
    without touching deep links (e.g. a bearer's change page), which stay
    reachable for whatever a role's group permissions actually allow.

    Site Admins are exempt from the bounce (same as superusers) — the
    dashboard's own "Site Administration" button links straight to this
    same index, and bouncing them back to the landing page would turn that
    button into a redirect loop."""
    if (
        request.user.is_authenticated
        and not request.user.is_superuser
        and not is_site_admin(request.user)
    ):
        return redirect('landing')
    return _default_admin_index(request, extra_context)


admin.site.index = _role_aware_admin_index


@admin.register(Season)
class SeasonAdmin(admin.ModelAdmin):
    list_display = [
        'name', 'is_current', 'logging_open', 'raffle_tickets_frozen',
        'raffle_concluded_at', 'retention_grace_period_days',
    ]
    list_editable = ['is_current', 'logging_open', 'raffle_tickets_frozen', 'raffle_concluded_at']


@admin.register(Venue)
class VenueAdmin(admin.ModelAdmin):
    list_display = ['number', 'name', 'category', 'is_active']
    list_editable = ['is_active']
    search_fields = ['number', 'name', 'address']
    list_filter = ['is_active', 'category']


@admin.register(Bearer)
class BearerAdmin(SimpleHistoryAdmin):
    """The phone-gate (§5.2) restricts *changing* a bearer, not viewing
    one — group permissions (view_bearer) already control whether a role
    can browse the list/detail pages at all. Phone itself never appears
    in the list, and is hidden on an unverified bearer's detail page too,
    since showing it would let anyone read the "secret" straight off the
    screen and defeat the point of requiring it. Verifying (an exact
    phone search here or via the intake form) reveals the field and
    unlocks editing for that one bearer. Superusers and Site Admins bypass
    all of this — full list, full search, phone always visible — as the
    most trusted tiers, administering the app (see access.py)."""

    list_display = [
        'name',
        'email',
        'phone',
        'retention_consent_status',
        'marketing_consent_status',
        'retention_expiry_date',
    ]
    search_fields = ['phone', 'name', 'email']
    search_help_text = (
        "Search by name or phone. Only an exact phone match reveals that "
        "bearer's phone number and unlocks editing them (privacy control, "
        "§5.2) — everything else here is freely browsable."
    )
    list_filter = ['retention_consent_status', 'marketing_consent_status']
    readonly_fields = ['consent_token']

    def get_list_display(self, request):
        if is_privileged(request.user):
            return self.list_display
        return [f for f in self.list_display if f != 'phone']

    def get_fields(self, request, obj=None):
        fields = super().get_fields(request, obj)
        if obj is not None and not is_bearer_verified(request, obj.pk):
            fields = [f for f in fields if f != 'phone']
        return fields

    def get_search_results(self, request, queryset, search_term):
        if not is_privileged(request.user):
            normalized = normalize_uk_phone(search_term)
            if normalized:
                matches = queryset.filter(phone=normalized)
                for b in matches:
                    mark_bearer_verified(request, b.pk)
                return matches, False
        # Everything else — an empty term (browse), a name, or any
        # superuser search — falls through to Django's normal behaviour.
        return super().get_search_results(request, queryset, search_term)

    def has_change_permission(self, request, obj=None):
        if not super().has_change_permission(request, obj):
            return False
        if obj is None:
            return True
        return is_bearer_verified(request, obj.pk) and is_bearer_editable(request.user, obj)


class VoidedFilter(admin.SimpleListFilter):
    title = 'voided'
    parameter_name = 'voided'

    def lookups(self, request, model_admin):
        return [('yes', 'Yes'), ('no', 'No')]

    def queryset(self, request, queryset):
        if self.value() == 'yes':
            return queryset.exclude(voided_at=None)
        if self.value() == 'no':
            return queryset.filter(voided_at=None)
        return queryset


@admin.register(PassportSubmission)
class PassportSubmissionAdmin(SimpleHistoryAdmin):
    """intake_number/status/entered_by/email_sent_at/email_send_failed are
    system-managed by the intake form's own logic (atomic numbering, status
    transitions, audit attribution) — read-only here for everyone, including
    superusers, so that granting add/change_passportsubmission (needed for
    staff to use the intake form at all, since it checks the same
    permissions) can't be used to hand-edit them via the raw admin form.
    `bearer` is read-only too — reassigning a submission to a different
    bearer via a free autocomplete search would bypass the phone-gate
    entirely (§5.2), so that's not an action the raw admin offers at all.
    Creating a submission here is blocked outright (has_add_permission) —
    `bearer` being required and readonly makes the raw "Add" form
    fundamentally broken (no way to set a bearer at all); the intake
    form's own "New submission" is the only correct way in."""

    readonly_fields = [
        'bearer',
        'intake_number',
        'status',
        'entered_by',
        'email_sent_at',
        'email_send_failed',
        'issued_ticket_numbers',
        'voided_at',
        'voided_by',
        'void_reason',
    ]
    actions = ['send_confirmation_emails', 'email_me_confirmation_copy', 'void_submissions']
    list_display = [
        'intake_number',
        'season',
        'bearer',
        'status',
        'stamp_count',
        'raffle_tickets',
        'date_received',
        'entered_by',
        'email_send_failed',
        'is_voided',
    ]
    list_filter = ['season', 'status', 'email_send_failed', VoidedFilter]
    search_fields = ['bearer__name', 'bearer__email', 'intake_number']
    filter_horizontal = ['venues_stamped']

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        if not super().has_change_permission(request, obj):
            return False
        if obj is None:
            return True
        return is_submission_editable(request.user, obj)

    def has_site_admin_permission(self, request):
        return request.user.is_superuser or is_site_admin(request.user)

    def has_superuser_permission(self, request):
        return request.user.is_superuser

    @admin.display(description='Raffle ticket numbers')
    def issued_ticket_numbers(self, obj):
        numbers = [
            f'{number} (voided)' if voided_at else number
            for number, voided_at in obj.ticket_numbers.order_by('number').values_list('number', 'voided_at')
        ]
        return ', '.join(numbers) or '—'

    @admin.display(description='Voided', boolean=True)
    def is_voided(self, obj):
        return obj.voided_at is not None

    @admin.action(description='Void submission and its raffle tickets', permissions=['superuser'])
    def void_submissions(self, request, queryset):
        """Takes a rule-breaking submission (e.g. a bearer's second passport
        under another phone number) out of the raffle without deleting it —
        see PassportSubmission.void. Asks for confirmation and a reason
        first, which goes in the audit log."""
        submissions = list(queryset.select_related('bearer', 'season').order_by('intake_number'))
        reason = request.POST.get('void_reason', '').strip()
        if request.POST.get('confirm') == 'yes' and reason:
            for submission in submissions:
                try:
                    submission.void(request.user, reason)
                except ValueError as exc:
                    self.message_user(request, str(exc), messages.ERROR)
                else:
                    tickets = ', '.join(submission.ticket_numbers.values_list('number', flat=True)) or 'none'
                    self.message_user(
                        request, f'Voided intake #{submission.intake_number} (tickets voided: {tickets}).'
                    )
            return None
        return TemplateResponse(
            request,
            'admin/passports/passportsubmission/void_confirmation.html',
            {
                **self.admin_site.each_context(request),
                'title': 'Void submissions',
                'opts': self.model._meta,
                'submissions': submissions,
                'reason': reason,
                'reason_missing': request.POST.get('confirm') == 'yes' and not reason,
                'action_checkbox_name': helpers.ACTION_CHECKBOX_NAME,
            },
        )

    def save_related(self, request, form, formsets, change):
        # venues_stamped is saved here, not in save_model — so a Site Admin
        # correcting a locked submission's stamps tops up its ticket numbers
        # the same way a save through the intake form does.
        super().save_related(request, form, formsets, change)
        if form.instance.locked_at is not None:
            RaffleTicket.objects.ensure_for_submission(form.instance)

    @admin.action(description='Send / resend confirmation email', permissions=['site_admin'])
    def send_confirmation_emails(self, request, queryset):
        """Staff retry for §5.3 — one submission, or every failed one at
        once (filter "Email send failed: Yes", then "Select all"). Also
        resends a successfully emailed one on purpose, e.g. after
        correcting the bearer's address. Capped per run so a big batch
        can't outlast the web request's timeout — just run it again for
        the rest (the retry_confirmation_emails command has no cap)."""
        submissions = list(queryset.select_related('bearer')[:CONFIRMATION_RETRY_BATCH_LIMIT + 1])
        remaining = len(submissions) > CONFIRMATION_RETRY_BATCH_LIMIT
        sent, failures, skipped = send_confirmations(submissions[:CONFIRMATION_RETRY_BATCH_LIMIT])

        self.message_user(request, f'Confirmation emails: {sent} sent, {len(failures)} failed, {skipped} skipped (not yet Save & Exited, voided, or no email on file).')
        # Resend's own reason, per submission — a bad address and a sending
        # misconfiguration (e.g. unverified domain) need very different fixes.
        for submission, error in failures[:10]:
            self.message_user(request, f'Intake #{submission.intake_number} failed: {error}', messages.ERROR)
        if len(failures) > 10:
            self.message_user(request, f'…and {len(failures) - 10} more — see the application logs.', messages.ERROR)
        if remaining:
            self.message_user(
                request,
                f'Only the first {CONFIRMATION_RETRY_BATCH_LIMIT} were processed this run — run the action again for the rest.',
                messages.WARNING,
            )

    @admin.action(description='Email me a copy of the confirmation email', permissions=['site_admin'])
    def email_me_confirmation_copy(self, request, queryset):
        """Sends each selected submission's confirmation email to the
        logged-in user (not the bearer), with the bearer's full details on
        top — a quick way to get submissions out, e.g. ones logged on the
        training site by mistake. Changes nothing on the submission."""
        if not request.user.email:
            self.message_user(request, 'Your account has no email address — add one to your user first.', messages.ERROR)
            return
        submissions = list(
            queryset.select_related('bearer', 'season', 'entered_by').order_by('intake_number')[:CONFIRMATION_RETRY_BATCH_LIMIT + 1]
        )
        sent = 0
        for i, submission in enumerate(submissions[:CONFIRMATION_RETRY_BATCH_LIMIT]):
            if i and BULK_SEND_INTERVAL_SECONDS:
                time.sleep(BULK_SEND_INTERVAL_SECONDS)
            try:
                send_submission_confirmation(submission, staff_copy_to=request.user.email)
            except Exception as exc:  # noqa: BLE001 — one failure must not stop the rest
                self.message_user(request, f'Intake #{submission.intake_number} failed: {exc}', messages.ERROR)
            else:
                sent += 1
        self.message_user(request, f'{sent} cop{"y" if sent == 1 else "ies"} sent to {request.user.email}.')
        if len(submissions) > CONFIRMATION_RETRY_BATCH_LIMIT:
            self.message_user(
                request,
                f'Only the first {CONFIRMATION_RETRY_BATCH_LIMIT} were processed this run — run the action again for the rest.',
                messages.WARNING,
            )


@admin.register(PublicMessage)
class PublicMessageAdmin(admin.ModelAdmin):
    """Ambassador venue reports from the public /message/ page (older rows:
    general messages). Everything the sender wrote is read-only (it's their
    report, and the record of it); staff only tick `handled` once it's dealt
    with — straight from the list."""

    list_display = [
        'created_at', 'name', 'ambassador_number', 'venue_number', 'venue_name',
        'collected', 'short_message', 'alert_sent', 'handled',
    ]
    list_editable = ['handled']
    list_filter = ['handled', 'alert_sent', 'season', 'report_date']
    search_fields = ['name', 'venue_name', 'reply_to', 'message']
    fields = [
        'created_at', 'report_date', 'season', 'name', 'ambassador_number', 'venue_name', 'venue_number', 'venue',
        'unused_passports', 'passports_collected', 'stamp', 'second_stamp', 'inkpad', 'folder', 'unused_stationery',
        'validation_passports', 'validation_collected',
        'message', 'reply_to', 'alert_sent', 'handled',
    ]
    readonly_fields = [f for f in fields if f != 'handled']

    @admin.display(description='Collected')
    def collected(self, obj):
        return obj.collected_summary()

    @admin.display(description='Notes')
    def short_message(self, obj):
        return obj.message if len(obj.message) <= 80 else obj.message[:77] + '…'

    def has_add_permission(self, request):
        return False


class ReportedFilter(admin.SimpleListFilter):
    title = 'venue report'
    parameter_name = 'reported'

    def lookups(self, request, model_admin):
        return [('yes', 'Report received'), ('no', 'No report yet')]

    def queryset(self, request, queryset):
        if self.value() == 'yes':
            return queryset.filter(report_count__gt=0)
        if self.value() == 'no':
            return queryset.filter(report_count=0)
        return queryset


class VenueSeasonChangeList(ChangeList):
    def get_results(self, request):
        # Attach each row's latest report with one query per page, not one per row.
        super().get_results(request)
        latest = PublicMessage.objects.in_bulk([row.latest_report_id for row in self.result_list if row.latest_report_id])
        for row in self.result_list:
            row.latest_report = latest.get(row.latest_report_id)


@admin.register(VenueSeason)
class VenueSeasonAdmin(SimpleHistoryAdmin):
    """Each venue's part in a season — for now, recovering its kit. Rows
    for the current season's active venues appear automatically; the
    status is set by staff, guided by the ambassadors' venue reports."""

    list_display = [
        'venue_number', 'venue_name', 'season', 'recovery_status', 'reports', 'last_report',
        'kit_passports', 'kit_stamp', 'kit_second_stamp', 'kit_inkpad', 'kit_folder', 'kit_stationery',
        'kit_validation',
    ]
    list_display_links = ['venue_number', 'venue_name']
    list_editable = ['recovery_status']
    list_filter = ['season', 'recovery_status', ReportedFilter]
    search_fields = ['venue__name', '=venue__number']
    list_per_page = 100
    fields = ['venue', 'season', 'recovery_status', 'recovery_notes', 'updated_at']
    readonly_fields = ['venue', 'season', 'updated_at']

    def changelist_view(self, request, extra_context=None):
        season = Season.objects.current()
        if season is not None:
            VenueSeason.ensure_rows(season)
        return super().changelist_view(request, extra_context)

    def get_changelist(self, request, **kwargs):
        return VenueSeasonChangeList

    def get_queryset(self, request):
        reports = PublicMessage.objects.filter(venue=OuterRef('venue'), season=OuterRef('season'))
        return (
            super()
            .get_queryset(request)
            .select_related('venue', 'season')
            .annotate(
                report_count=Count(
                    'venue__reports', filter=Q(venue__reports__season=F('season')), distinct=True
                ),
                latest_report_id=Subquery(reports.order_by('-created_at', '-pk').values('pk')[:1]),
            )
        )

    @admin.display(description='No.', ordering='venue__number')
    def venue_number(self, obj):
        return obj.venue.number

    @admin.display(description='Venue', ordering='venue__name')
    def venue_name(self, obj):
        return obj.venue.name

    @admin.display(description='Reports', ordering='report_count')
    def reports(self, obj):
        if not obj.report_count:
            return '—'
        url = reverse('admin:passports_publicmessage_changelist')
        return format_html(
            '<a href="{}?venue__id__exact={}&season__id__exact={}">{}</a>',
            url, obj.venue_id, obj.season_id, obj.report_count,
        )

    @admin.display(description='Last report')
    def last_report(self, obj):
        report = getattr(obj, 'latest_report', None)
        return f'{report.report_date:%d %b} ({report.name})' if report else '—'

    # The last report's kit, one column per item: blank with no report, so
    # "not reported" never looks like "reported as not collected".
    def _counted(field, label):
        # The number collected, or just a tick/cross if no number was given.
        @admin.display(description=label)
        def column(self, obj):
            report = getattr(obj, 'latest_report', None)
            if report is None:
                return ''
            count = getattr(report, PublicMessage.COUNTED_ITEMS[field])
            return count if count is not None else _boolean_icon(getattr(report, field))
        return column

    kit_passports = _counted('unused_passports', 'Passports')
    kit_validation = _counted('validation_passports', 'For validation')
    del _counted

    def _kit(field, label):
        @admin.display(description=label)
        def column(self, obj):
            report = getattr(obj, 'latest_report', None)
            return _boolean_icon(getattr(report, field)) if report else ''
        return column

    kit_stamp = _kit('stamp', 'Stamp')
    kit_second_stamp = _kit('second_stamp', '2nd stamp')
    kit_inkpad = _kit('inkpad', 'Inkpad')
    kit_folder = _kit('folder', 'Folder')
    kit_stationery = _kit('unused_stationery', 'Stationery')
    del _kit

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(RaffleExport)
class RaffleExportAdmin(admin.ModelAdmin):
    """Read-only, full stop — an audit trail of raffle-ticket exports that
    can't be edited or deleted (not even by a superuser) is the whole point:
    it's only worth anything as evidence if it can't be tampered with after
    the fact."""

    list_display = ['season', 'generated_by', 'generated_at', 'entry_count']
    list_filter = ['season']
    search_fields = ['generated_by__username', 'season__name']

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(RaffleTicket)
class RaffleTicketAdmin(admin.ModelAdmin):
    """Read-only, same rationale as RaffleExportAdmin — numbers are issued
    only via RaffleTicketManager.ensure_for_submission (§5.3), and once
    emailed to a bearer must stay exactly as issued."""

    list_display = ['number', 'season', 'submission', 'created_at', 'voided_at']
    list_filter = ['season', VoidedFilter]
    search_fields = ['number', 'submission__bearer__name']

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class EmailCampaignRecipientInline(admin.TabularInline):
    model = EmailCampaignRecipient
    extra = 0
    readonly_fields = ['bearer', 'status', 'error_message', 'sent_at']
    can_delete = False


@admin.register(EmailCampaign)
class EmailCampaignAdmin(admin.ModelAdmin):
    """Read-only, same rationale as RaffleExportAdmin — drafting, editing,
    previewing, and sending a campaign all go through the app's own
    dashboard-linked flow (which computes the consent-gated audience and
    locks a sent campaign against further edits); this is just for
    troubleshooting visibility, not a second way to author one."""

    list_display = ['subject', 'purpose', 'status', 'sent_count', 'failed_count', 'created_by', 'sent_at']
    list_filter = ['purpose', 'status']
    search_fields = ['subject', 'created_by__username']
    inlines = [EmailCampaignRecipientInline]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(RaffleWinner)
class RaffleWinnerAdmin(admin.ModelAdmin):
    """Read-only, full stop — same rationale as RaffleExportAdmin: a record
    of who won what is only worth anything as evidence if it can't be
    tampered with after the fact."""

    list_display = ['season', 'bearer', 'prize', 'ticket_count', 'ticket_number', 'drawn_by', 'drawn_at']
    list_filter = ['season']
    search_fields = ['bearer__name', 'drawn_by__username', 'prize', 'ticket_number']

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
