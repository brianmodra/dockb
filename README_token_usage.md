# Token Usage and the Admin Page

## Executive Summary

This document describes how DockB records what each account uses on OpenAI, and how an administrator reports on
it. The report shows which people, which kinds of AI work and which models use the most, and how much of it ran at half
price. That is needed to set prices and to notice waste.

Every OpenAI call adds one timestamped row to the account store. An administrator, a role granted only from the
command line, opens the token usage page from the editor's menu and totals those rows for any people, purposes and period.
It is separate from the credits that writers are charged, which are in [`README_billing.md`](README_billing.md).

## 1. Scope

The report answers how many tokens were used, by whom, for what, and when. It covers one account, several,
or all of them; one purpose, several, or all of them; and any period down to the minute.

Outside this design:

- **Money.** The report shows tokens only. Prices differ by model and change, so costs need a price list
  that somebody maintains. Each row stores its model, tier and token counts, so costs can be added
  later for usage already recorded. The tiers are in
  [`README_model_costs.md`](src/dockb/services/README_model_costs.md).
- **Limits.** Refusing a call when an account has no credits left belongs to `README_billing.md` §2.
- **Account management.** Creating, blocking and deleting accounts stays in the CLI.
- **Usage shown to writers.** Only administrators can see usage.

## 2. Recording usage

### The table

`model_usage` in `dockb_app.db` holds one row per OpenAI reply that reports its usage, and one per call that
times out:

| Column | Purpose |
|--------|---------|
| `id` | Integer primary key. |
| `occurred_at` | When the reply arrived or the call timed out, in UTC milliseconds since the epoch. |
| `account_id` | The account's internal `users.id`, which does not change when a username does. |
| `purpose` | What the call was for, from `UsagePurpose`. |
| `model` | The model that was asked for. |
| `service_tier` | The tier OpenAI says it used, such as `default` or `flex`, or the tier asked for if the call timed out, which is `auto` when none was. Flex costs half as much. |
| `document_id`, `chapter_id` | What the call was about, where that is known. Otherwise empty. |
| `timed_out` | Whether DockB stopped waiting before the answer came. The token columns are then empty. |
| `input_tokens` | All input tokens, including the cached ones. |
| `cached_tokens` | The part of `input_tokens` that OpenAI served from its cache. |
| `output_tokens` | All output tokens, including the reasoning ones. |
| `reasoning_tokens` | The part of `output_tokens` spent on reasoning. |

Cached and reasoning tokens are already inside the input and output counts, so a total is
`input_tokens + output_tokens`.

Two indexes serve the reports: `(occurred_at)` for all accounts, and `(account_id, occurred_at)` for
chosen ones. Purpose has no index of its own, because the period has already narrowed the rows and there
are only a few purposes.

`account_id` has no foreign key. Usage outlives an erased account, so that past totals stay true, and the
report shows such rows as "Deleted account". An account that is only soft-deleted keeps its name.

### Purposes

`UsagePurpose` in `infrastructure/accounts/model_usage.py` is the one list of them, and the report's validation
and the page's filter use it too. The chapter goes in `chapter_id` and never in the purpose, or every chapter would be a purpose of its
own. The table has no `CHECK` on `purpose`, because SQLite cannot alter one when a purpose is added.

### Where a row is written

`openai_reply` and `openai_complete` are the only two functions that call OpenAI. Both require the
account and the purpose, with no default, so a new call cannot be added without attribution. This
includes the background work that runs after hours and `dockb mentions sweep`, which spends on the
`--owner` account.

- The row is written before the reply is checked, because a refused or cut-off answer is billed too.
- `wire()` and `dockb mentions sweep` each name the account store that their process records in. A process
  that names none only logs its usage, with a warning.
- A failed write is logged and the reply is still returned, because the call has already been paid for.
- A call that times out waiting for its answer leaves a row without token counts, because OpenAI may bill it
  although its usage never arrives. It also logs a warning. A call that never reached OpenAI leaves no row. OpenAI's own bill can therefore be higher than the report, and the number of timeouts
  shows where to look.
- A call that fails in any other way without reporting usage leaves no row.
- The existing log line stays.

Usage from before the table existed is not in it, so early periods report too little.

## 3. The admin role

`users.is_admin` holds the role. The commands are in [`src/dockb/cli/README.md`](src/dockb/cli/README.md), and what
the API answers is in [`README_API.md`](src/dockb/controllers/README_API.md) under "Administrators".

- `dockb users grant-admin` and `revoke-admin` are the only ways to change it. No route can, so a stolen admin
  session cannot create another administrator.
- `get_current_admin` reads the flag on every request, so revoking it takes effect at once and neither command
  has to end a session.
- Deleting an administrator keeps the flag, so `undelete` brings the role back; `revoke-admin` removes it for
  good.
- `is_admin` in the session responses only decides whether the editor shows the link. The routes make their own
  check.

An administrator sees usernames and usage totals, and does not pay for AI
([`README_billing.md`](README_billing.md) §2). The role gives no access to another account's manuscripts, because
manuscript routes are still scoped by `get_owner`.

## 4. The report API

Both routes are under `/api/admin`, whose router is registered with `get_current_admin`. The session
cookie is scoped to `/api`, so it reaches them.

`GET /api/admin/usage/filters` returns the accounts and purposes to choose from. Soft-deleted accounts
are included and marked. Erased accounts cannot be chosen, but their usage counts in every report that is not
limited to chosen accounts. The reply has no email addresses.

`GET /api/admin/usage` returns the report:

| Parameter | Meaning |
|-----------|---------|
| `start`, `end` | Required instants with a UTC offset. The period is `start <= occurred_at < end`. |
| `account_id` | Repeatable. Left out, it means every account. |
| `purpose` | Repeatable. Left out, it means every purpose. |
| `group_by` | Repeatable: `account`, `purpose`, `model`, `tier`, and at most one of `hour`, `day` or `month`. |
| `time_zone` | An IANA name such as `Africa/Johannesburg`, used to decide where an hour, day or month begins. Required when grouping by one of them, because assuming a zone would put calls on the wrong day. |

Different filters combine with "and", and several values of one filter with "or": two accounts and two
purposes report what either account spent on either purpose.

Each row of the reply carries its group, the number of calls, how many of those timed out, and the four
token counts, to which a timed-out call adds nothing. The number of calls includes the timed-out ones. The
reply also has a total for the whole selection. A period with no usage returns no rows and a total of zero, and
a report without `group_by` returns only the total. An hour, day or month without calls has no row.

A row's `time` is `2026-12-24T09:00+10:00` for an hour, `2026-12-24` for a day and `2026-12` for a month. The
offset tells apart the two hours of the same name when the clocks go back. Rows are ordered by time, username,
purpose, model and tier. An erased account has an `account_id` and no `username`. A row's `service_tier` is the stored
one, so `auto` and `default` are separate groups.

An `end` that is not after `start`, an instant without an offset, or an unknown purpose, grouping or time
zone answers `422`. An unknown account matches nothing.

The end is excluded so that consecutive periods never count a call twice. SQLite has no time zone data,
so it adds the calls up by quarter-hour and Python sorts those into local hours, days and months. That is exact,
because every time zone's offset is a multiple of 15 minutes.

## 5. The admin page

The page is a second entry in the frontend build, `admin.html`, served at `/editor/admin.html` beside the
editor. It uses the editor's API client and sign-in form but does not load the editor. The
editor's menu shows an "Admin" link to administrators only.

The page's files are public, like the editor's. They hold no data, and the API refuses everyone else. A
visitor who is not signed in sees the sign-in form, and one who is not an administrator, or stops being one while the
page is open, sees a message saying so in place of the report. Cancelling the sign-in form leaves a button that opens
it again. When a session expires the form comes back over the page: the same administrator keeps their filters, and
anyone else starts afresh.

A failed request, or a period that is not usable, removes the table, so that no numbers stand beside filters they do
not match.

```
Token usage                                                 Signed in: brian

Users [All v]   Purposes [Chat, POV v]   Period [Last 7 days v]
Group by [x] User  [x] Purpose  [ ] Model  [ ] Tier   Time [None v]

User     Purpose   Calls  Timed out      Input     Cached     Output   Reasoning
anna     Chat        140          0    510,000    380,000     61,000      20,000
anna     POV          72          2    330,120    230,000     31,400      11,000
brian    Chat         87          0    301,554    120,300     40,018      12,250
Total                299          2  1,141,674    730,300    132,418      43,250
```

A "Timed out" count above zero is highlighted, with a note that OpenAI may have billed those calls and that
their tokens are not in the totals.

The tier `default` is shown as "Standard", `flex` as "Flex", and `auto` as "Not known", because OpenAI never said which
tier it used. Any other tier is shown as OpenAI names it. Costs need the report grouped by model and tier, because flex
tokens cost half as much.

Users and Purposes each accept any number of choices, and choosing none means all. The filters sit at the
top and apply to the rows and the total alike.

| Period | Range |
|--------|-------|
| A date | Local midnight to the next local midnight. |
| Last 24 hours, or last N hours, days or weeks | Now, minus that length. A day is 24 hours. |
| Last month | The same time one calendar month ago until now, or that month's last day if it is shorter. |
| Custom | The chosen start and end, each a date and time. |

N is a whole number from 1 to 9,999. A period that is unfinished, or whose end is not after its start, shows what is
wrong with it and asks the server for nothing.

The page opens on the last 7 days, for all users and purposes, grouped by user. It turns every period into
`start` and `end` in the browser's time zone, and names that zone beside the period.

The report is asked for again whenever a filter, the period or the grouping changes, and by a Refresh button, which
also moves a period that ends now. Only the reply to the latest request is shown, because replies can arrive out of
order. The table shows the first 1,000 rows and says how many more there are, because an hourly report over a long
period would freeze the browser. The total always covers every row.

The link and the page use one window, because the desktop app opens no others. The editor asks about unsaved work
before it leaves, and the page links back to the editor.

## 6. Alternatives

- **Usage in Neo4j.** Usage belongs to an account, and accounts are in the account store. The graph holds
  manuscripts.
- **Daily totals instead of a row per call.** Smaller, but unable to answer for a range of hours or for a
  different time zone.
- **A dialog inside the editor.** Cramped for a table, and it would load admin code for every writer.
- **HTML rendered by the backend.** It would need its own sign-in handling and styling beside the
  editor's.
