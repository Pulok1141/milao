# Security and privacy

Found a weakness? Please write to Mahmudul Hasan Pulok at mahmudulhasanpulok33@gmail.com before telling anyone else.

## What is protected, and how

| Risk | What Milao does |
|---|---|
| A stolen database or backup | Phone numbers, case evidence and two-step secrets are sealed with AES-256-GCM before they are stored. The key is never in the database. Backups are encrypted whole. |
| A guessed password | Argon2id hashing (19 MB, three passes), short and easy passwords refused, and a limit on tries per person, per address and per person at one address. |
| A stolen password | Two-step sign-in with any authenticator app. Each code works once. Eight recovery codes. |
| A stolen session | The session is an HttpOnly, SameSite=Strict cookie that scripts cannot read. Only its hash is stored. It ends after 12 idle hours or 7 days, and any device can be signed out from Settings. |
| Another website acting for you | Every change needs a header that other sites cannot send. |
| Injected scripts | A strict Content-Security-Policy: only Milao's own files run, with no inline scripts. |
| One dishonest person | Decisions above a limit need a second person. Nobody can approve their own. |
| Quiet edits to the past | The books and the history are hash chains. A changed or missing entry is found by "Check for tampering". |
| Curious staff | Phone numbers are hidden. Showing one is written in the history under that person's name. |
| A forged payment message | Webhooks are signed with HMAC-SHA256 and refused after five minutes. |
| A dangerous file | Uploads are limited in size, read as text and taken whole or not at all. Cells that a spreadsheet would run as a formula are made harmless on the way out. |
| A demo mistaken for a real shop | Milao refuses to start a real shop on a demo's database, or a demo on a real shop's. |

## What leaves your server

Nothing, unless you switch it on.

- **Claude** (`MILAO_AI=claude`) receives the question with phone numbers, TrxIDs and email addresses taken out, and the shop's totals. It never receives customers, orders or payments. Anthropic keeps requests to the default model for 30 days.
- **Cloud backup** sends one encrypted file to the store you choose. Whoever runs the store cannot read it.

The pages load no outside fonts, scripts or trackers.

## Erasing a customer

An owner can find a customer by phone number and erase it for good. Amounts and TrxIDs stay, because the books need them. The number does not come back if the same file is imported again.

## Known limits

- Someone who can rewrite the whole database and holds the key could rebuild both chains. The Excel report carries the latest seal of each, so a copy kept elsewhere would show it.
- If the encryption key is lost, sealed data is lost with it.
- No outside security review has been done.
