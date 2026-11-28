# Bike + Brew 2026 raffle: record of the ticket table

A fingerprint of the full raffle ticket table as it stood after the 2026 draw, so the
extract can be proved unchanged later. The extract itself holds bearers' personal data,
so it is **not** in this repository (which is public): Steve holds it privately.

## The extract

| | |
|---|---|
| File | `raffle_tickets_2026_20261128_2259.csv` |
| Taken | 28 Nov 2026, 22:59, from the live system (Krystal), with a read-only query |
| SHA-256 | `058f1b1b84b53aeadf1e3a7bfe0b3105e71a82591b1194e9a1c9d652ecea0b78` |
| Columns | ticket number, season, issued at, voided at, intake number, bearer name, email, phone, winner, drawn at, drawn by |

To check a copy: `sha256sum raffle_tickets_2026_20261128_2259.csv` (Git Bash, Linux) or
`Get-FileHash raffle_tickets_2026_20261128_2259.csv` (PowerShell) must print the SHA-256 above.
Any change to the file, however small, gives a different value.

## What it contains

- **8,060 tickets**, numbered `000001` to `008060` with no gaps, issued to **2,653 submissions**
  between 28 Sep and 28 Nov 2026 (the last at 12:34 on 28 Nov, before the draw).
- **5 voided** tickets (a voided submission's tickets keep their numbers but were out of the draw).
- **5 winning tickets**, drawn on 28 Nov 2026:

| Drawn at | Ticket |
|---|---|
| 15:10:22 | 000796 |
| 15:12:01 | 001570 |
| 15:13:20 | 007549 |
| 15:14:19 | 000023 |
| 15:15:19 | 001256 |

## Keeping the extract

It contains personal data, so keep it only as long as MARK needs it as the raffle record,
in private storage (not email, not this repository), then delete it.
