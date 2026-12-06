# Email, privacy and consent

How the fixture alerts handle people's email addresses, and why. This is a good-faith summary
written while building the app, not legal advice. If the service grows or becomes
commercial, have it checked properly.

## The rules being followed

**Spam Act 2003 (Australia).** Strictly, it covers *commercial* electronic messages, and
fixture alerts that sell nothing arguably fall outside it. The app follows its three rules
anyway, because they are also what a well-behaved mailing list should do:

| Rule | How the app meets it |
| --- | --- |
| **Consent** | Double opt-in. Nobody gets alerts until they click a link in a confirmation email and press a button. The stored `created_at` / `confirmed_at` timestamps are the record of consent. |
| **Identify the sender** | Every email ends with the operator's name and contact address (`OPERATOR_NAME`, `CONTACT_EMAIL`), says the service is unofficial, and links to the privacy page. The app refuses to start with a mail server configured but no `OPERATOR_NAME`. |
| **Functional unsubscribe** | Every alert has an unsubscribe link and `List-Unsubscribe` / `List-Unsubscribe-Post` headers, so mail apps can show their own Unsubscribe button (RFC 8058 one-click). It takes effect immediately; the Act allows up to 5 business days. Links never expire; the Act requires at least 30 days. |

**Privacy.** Small operators (under $3M turnover) are generally exempt from the Privacy Act
1988's Australian Privacy Principles, but the app follows their spirit:

- **Collect the minimum.** Email address, team, and three timestamps. No names, IP addresses,
  cookies, tracking pixels or analytics.
- **Use it only for what it was given for.** Alerts for the chosen team. No newsletters or
  marketing; never sold or shared, except with the SMTP provider that delivers the mail.
- **Be open about it.** `/privacy` explains all of this in plain language. It is linked from
  every page footer, the sign-up form, and every email.
- **Don't keep it longer than needed.** See retention below.
- **Let people leave and ask questions.** One-click unsubscribe, "stop alerts for all teams",
  and a contact address for access or deletion requests.

## Retention

| Data | Deleted when |
| --- | --- |
| Unconfirmed sign-up | 7 days after sign-up (when its confirmation link expires) |
| Subscription | Immediately on unsubscribe |
| All subscriptions for a team | 14 days after the team's last listed game (the season is over) |

The deletions run as part of every `flask check-fixtures` run.

## Other ethical choices

- **No dark patterns.** The download prompt has a plain "No thanks", doesn't reappear once
  dismissed on that page view, and the download works whether or not anyone signs up.
- **No account enumeration.** The sign-up form shows the same "check your inbox" page
  whether or not the address was already subscribed.
- **Can't be used to spam others.** Confirmation emails are limited to one per address and
  team per hour and five per address per day, so a stranger can't use the form to flood
  someone's inbox.
- **Only as much email as needed.** The calendar subscription is offered first, because it
  needs no email at all. Alerts are sent about two days before an affected game rather than
  for every edit, wait for a change to settle, and are combined into one email per person.
  A circuit breaker stops a site glitch from becoming a mass mailing.
- **Honest content.** Subjects say exactly what the email is ("Short Kings: fixture
  changed"), and every alert reminds people to double-check the official site.
- **Unofficial and says so.** The site and emails make clear they aren't run by Sydney
  Social Basketball.

## What the operator still has to do

- Set `FLASK_OPERATOR_NAME` and `FLASK_CONTACT_EMAIL`, and actually read that inbox.
- Deal with access and deletion requests sent there, using `flask find-subscriber` and
  `flask delete-subscriber` (see [deployment.md](deployment.md#day-to-day-operations)).
- Set up SPF, DKIM and DMARC for the sending domain. Gmail and Yahoo require them, and DKIM
  is what makes one-click unsubscribe headers trusted.
- Remove addresses that hard-bounce, so the service doesn't keep mailing dead inboxes. This
  is not automated yet.
- Keep `SECRET_KEY` stable: rotating it breaks the unsubscribe links in emails already sent.
