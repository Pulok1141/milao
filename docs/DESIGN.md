# Design notes

Why Milao is built the way it is, and what went wrong on the way.

Developer: Mahmudul Hasan Pulok (mahmudulhasanpulok33@gmail.com)

## Asking is a result

A wrong match does two kinds of damage: one customer's order is released on another's money, and the real problem is hidden. So the engine has three answers, not two: matched, problem, or *a person should look*.

## How confidence is calculated

1. **Candidates.** Each order is compared only with payments that share a TrxID (allowing for lookalikes such as O and 0), part of one, a phone number, or an amount within a time window.
2. **Score.** Logistic regression on eight features turns each pair into log-odds. It has nine numbers in total, all readable in `model.json`.
3. **Assignment.** The Hungarian algorithm picks the best one-to-one pairing within each group of competing orders and payments. Matching greedily, one order at a time, can take a payment that another order needed.
4. **Confidence.** The pair's probability, including against "no payment exists", multiplied by its lead over the nearest rival.

The lead matters. In an earlier version, two orders with two equally good payments were both accepted: average error was under target only because thousands of easy matches hid the coin flips. `test_two_strangers_paying_the_same_amount_are_not_guessed` keeps that from coming back.

## How the threshold is chosen

On 40 simulated shops the model never trained on, the threshold is lowered step by step. At each step a Clopper-Pearson bound gives the highest error rate consistent with the errors seen, at 95% confidence. The walk stops at the first step where that bound passes 0.05%, or where the 300 least certain accepted matches are less than 95% right.

Two caveats. The bound treats matches as independent, and matches inside one live sale are not quite. It also covers only data like the calibration data: the "careless customers" benchmark breaks that on purpose and misses the target.

## Running twice must change nothing

The first version removed matched payments before scoring the rest. On the second run there was less competition, so confidence rose, and it accepted what it had been unsure about an hour earlier. Now earlier automatic matches stay in the competition, and only a person's decision removes a rival. `test_a_second_run_adds_nothing` checks this.

## Money

- Amounts are whole paisa. There are no floats.
- Every entry balances to zero, and its `source` is unique, so the same event cannot be booked twice.
- All money received starts in "received, not yet explained" and leaves when an order explains it. That balance always equals the total of unmatched payments, and a test checks it.
- Entries are never edited. A withdrawn claim is a new, opposite entry.
- Each entry's hash includes the previous one. This shows edits, but someone able to rewrite the whole table could rebuild the chain. The monthly Excel report carries the latest hash, so a copy kept elsewhere closes that.

## Arriving twice, or at the same time

Providers resend webhooks. The database's unique keys, not an earlier lookup, decide which copy wins, so two simultaneous copies cannot both be stored. A repeat with different content is refused, not overwritten.

Runs and decisions share one PostgreSQL advisory lock. A shop has few of either, so simple and correct beats fast here.

## The engine is a pure function

`reconcile()` takes records and returns matches and cases. It knows nothing about the database or the web, which is why it can be tested with four lines of data and benchmarked on 120,000 simulated orders.

## Reasons that add up

"14% sure" is not useful on its own, so every suggested payment shows its reasons. The model is linear in log-odds, so its score splits exactly into one part per clue. The first version measured each clue against an average wrong pair, and "TrxID typed" counted strongly *for* a payment when the customer had typed nothing: compared with a wrong TrxID, silence is good news. It is true and useless to a shopkeeper. Now the comparison is a stranger who typed no TrxID, so silence counts for nothing.

## An assistant that cannot make up a number

"Ask Milao" works without any AI service. A question in English, Bangla or Bangla typed in English letters is matched to one of a few topics, and each topic is answered by a query.

Claude is optional and only words the answer. It sees the question with phone numbers, TrxIDs and email addresses removed, and a sheet of totals. Every number in its reply must be on that sheet, or the reply is thrown away and the plain answer is shown. So the worst it can do is phrase something badly.

## Accounts

- **Sessions, not JWTs.** The first version used JWTs. They cannot be taken back, so a lost phone stayed signed in. A session is a row in the database, and signing a device out deletes it.
- **Argon2id, not scrypt.** Both are sound. At the strength I wanted, scrypt took 1.2 seconds on my computer and Argon2id under 0.2, and a slow sign-in is a way to overload a small server. Older hashes still work, and are replaced the next time the person signs in.
- **An unknown address takes as long as a wrong password.** Otherwise the time would tell a stranger who has an account.

## Encryption, and what it costs

Phone numbers are sealed before they reach the database, so the database cannot search them. Finding a customer opens every record and compares. For a shop's few thousand orders that takes a moment and happens rarely, so I kept it simple instead of storing a searchable fingerprint beside each number, which would let someone with a stolen database see which orders belong to the same person.

One fingerprint is kept on purpose: that of a number a customer asked to have erased. It is keyed, so it cannot be turned back into the number, and it stops the number from returning when an old file is imported again.

## A demo and a real shop never meet

The demo's password is public and its "start over" erases everything. Setting one variable wrongly could have opened a real shop to anybody, or left the demo's accounts inside a real one. Milao looks at the database first and refuses to start in either case.

## One set of tests for both languages

Each browser test runs twice: in English, light, on a computer, and in Bangla, dark, on a phone. That finds more than running one look twice as often. It found a menu that stayed open over the page, and a panel that crashed in new versions of Chrome.

## Things I chose not to use

- **A language model for matching.** The evidence is short IDs, amounts and times. A nine-number model is faster, repeatable and explainable to an accountant.
- **Microservices, a message broker, Kubernetes.** One program and one database do all of this for a shop with 100,000 orders. Each extra part would be one more thing that breaks at night.
- **A task queue.** A run takes under a second for a normal shop. A timer inside the program is enough, and a database lock makes sure only one copy runs it.
- **A UI or chart library.** The pages load under a strict security policy with no outside files, and the charts are small enough to draw by hand.
