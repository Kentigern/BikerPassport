"""The raffle ticket table can only change at Save & Exit: downloading the
ticket list and drawing never issue tickets, and Season.raffle_tickets_frozen
freezes the table exactly as it is."""
from io import StringIO

import pytest
from django.core.management import CommandError, call_command
from django.urls import reverse

from passports.models import Bearer, PassportSubmission, RaffleTicket, RaffleWinner, Venue

pytestmark = pytest.mark.django_db


def make_submission(season, intake_number, stamp_count, *, locked=True):
    bearer = Bearer.objects.create(name=f'Bearer {intake_number}', phone=f'+4479000{intake_number:05d}')
    start = Venue.objects.count() + 1
    venues = [Venue.objects.create(number=start + n, name=f'Venue {start + n}') for n in range(stamp_count)]
    submission = PassportSubmission.objects.create(
        season=season, bearer=bearer, intake_number=intake_number, date_received='2026-06-01',
        locked_at='2026-06-01T12:00:00Z' if locked else None,
    )
    submission.venues_stamped.set(venues)
    return submission


@pytest.fixture
def admin_client(client, django_user_model):
    client.force_login(django_user_model.objects.create_superuser(username='admin', password='x'))
    return client


@pytest.fixture
def frozen(season):
    season.raffle_tickets_frozen = True
    season.save()
    return season


def test_ticket_list_and_draw_never_issue_tickets(admin_client, season):
    issued = make_submission(season, 1, 20)
    RaffleTicket.objects.ensure_for_submission(issued)
    make_submission(season, 2, 30, locked=False)  # saved, never Save & Exited: owed 3 tickets

    admin_client.post(reverse('raffle_export'))
    admin_client.get(reverse('raffle_draw'))
    admin_client.post(reverse('raffle_draw_spin'))

    assert list(RaffleTicket.objects.values_list('number', flat=True)) == ['000001', '000002']


def test_dashboard_lists_submissions_owed_tickets(admin_client, season):
    make_submission(season, 7, 30, locked=False)
    page = admin_client.get(reverse('dashboard')).content.decode()
    assert '1 submission has earned raffle tickets not yet issued' in page
    assert '#7</a> Bearer 7: 0 of 3 issued (never Save &amp; Exited)' in page


def test_no_warning_when_nothing_is_owed(admin_client, season):
    RaffleTicket.objects.ensure_for_submission(make_submission(season, 1, 10))
    assert 'not yet issued' not in admin_client.get(reverse('dashboard')).content.decode()


def test_button_and_dialog_say_what_happens(admin_client, season):
    page = admin_client.get(reverse('dashboard')).content.decode()
    assert 'Download Raffle Ticket List' in page and 'Ticket numbers are not changed.' in page
    assert 'Produce Raffle Tickets' not in page and 're-shuffles' not in page


def test_frozen_issues_no_new_tickets(frozen):
    submission = make_submission(frozen, 1, 20)
    assert RaffleTicket.objects.ensure_for_submission(submission) == []
    assert RaffleTicket.objects.issue_missing_for_season(frozen) == 0
    assert not RaffleTicket.objects.exists()
    with pytest.raises(CommandError, match='frozen'):
        call_command('issue_raffle_tickets', stdout=StringIO())


def test_frozen_blocks_saving_and_editing_even_for_superusers(admin_client, season, venues):
    submission = make_submission(season, 1, 10)
    RaffleTicket.objects.ensure_for_submission(submission)
    season.raffle_tickets_frozen = True
    season.save()

    resp = admin_client.post('/passports/submissions/save/', {
        'bearer_id': submission.bearer_id, 'submission_id': submission.pk,
        'venues_stamped': [v.pk for v in venues], 'date_received': '2026-06-01', 'notes': '', 'exit': 'true',
    })
    assert resp.status_code == 403
    assert 'frozen' in resp.json()['errors']['permission'][0]
    assert submission.venues_stamped.count() == 10
    assert RaffleTicket.objects.count() == 1
    page = admin_client.get(f'/admin/passports/passportsubmission/{submission.pk}/change/')
    assert b'name="_save"' not in page.content


def test_frozen_refuses_voiding(django_user_model, season):
    submission = make_submission(season, 1, 10)
    RaffleTicket.objects.ensure_for_submission(submission)
    season.raffle_tickets_frozen = True
    season.save()
    admin = django_user_model.objects.create_superuser(username='admin', password='x')
    with pytest.raises(ValueError, match='frozen'):
        submission.void(admin, 'duplicate passport')
    assert not RaffleTicket.objects.exclude(voided_at=None).exists()


def test_frozen_draw_still_runs(admin_client, season):
    submission = make_submission(season, 1, 10)
    RaffleTicket.objects.ensure_for_submission(submission)
    season.raffle_tickets_frozen = True
    season.save()
    resp = admin_client.post(reverse('raffle_draw_spin'))
    assert resp.json()['ok'] and resp.json()['winner']['ticket_number'] == '000001'


def test_unfreezing_lifts_it(frozen):
    submission = make_submission(frozen, 1, 10)
    frozen.raffle_tickets_frozen = False
    frozen.save()
    submission.season.refresh_from_db()
    assert [t.number for t in RaffleTicket.objects.ensure_for_submission(submission)] == ['000001']


def test_raffle_concluded_closes_the_draw(admin_client, season):
    RaffleTicket.objects.ensure_for_submission(make_submission(season, 1, 10))
    page = admin_client.get(reverse('dashboard')).content.decode()
    assert 'Run Raffle Draw' in page and 'Raffle Complete' not in page

    season.raffle_concluded_at = '2026-11-28'
    season.save()
    page = admin_client.get(reverse('dashboard')).content.decode()
    assert 'Season 2026 Raffle Complete' in page and 'Run Raffle Draw' not in page
    assert admin_client.get(reverse('raffle_draw')).url == reverse('dashboard')
    resp = admin_client.post(reverse('raffle_draw_spin'))
    assert resp.status_code == 400 and resp.json()['errors']['season'] == ['The 2026 raffle is complete.']
    assert not RaffleWinner.objects.exists()
