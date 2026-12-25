# Day 6 as-known interest reports the six-day capitalisation credit

- repository: `Ghon4/mal-ledger` at `1ca271b`
- compared with: `eff6d23`
- branch: `feat/day-6-as-known-interest-reports`
- commit message: `feat: day 6 as-known interest reports the six-day capitalisation credit`
- diff: 5 lines in 1 file(s), cap 40 / 3

## The defect

After capitalisation the Day 6 as-known snapshot is rebuilt with observationalInterest set to the capitalised credit, so the day's own interest is replaced by the six-day total: ACC-001 reports 102 minor units on a day whose interest is 19, ACC-002 reports 8 against 4.

The right behaviour: The Day 6 snapshot keeps the day's observational interest from before capitalisation; only closing and available are refreshed by the credit.

## The reproduction

`stages/s3/repro_fix_eff6d235.dart`, pinned to `1ca271b`:

```
MAL_LEDGER_DAY6_INTEREST_BUG ACC-001 day6=102 credit=102 restated=19
MAL_LEDGER_DAY6_INTEREST_BUG ACC-002 day6=8 credit=8 restated=4
```

exit code 255.

On `eff6d23`:

```
(nothing printed)
```

exit code 0.

## The failing test

`test/replay_day6_interest_test.dart` on the pinned commit: None failed, None errors. With the change applied: passed.

## The suite

| | passed | failed | errors |
| --- | --- | --- | --- |
| pinned commit | 26 | 1 | 0 |
| with the change | 27 | 1 | 0 |

Failures that were already in the repo, and are not blamed on this change: INTENTIONAL FAIL: Auth-B decision is path-dependent

## The change

```diff
diff --git a/lib/replay/runner.dart b/lib/replay/runner.dart
index c00022d..29ce6da 100644
--- a/lib/replay/runner.dart
+++ b/lib/replay/runner.dart
@@ -299,7 +299,8 @@ final class ReplayRunner {
         accountId: accountId,
         capitalisationDay: kWindowEndDay,
       );
-      // Refresh Day 6 as-known after capitalisation.
+      // Refresh Day 6 closing/available after capitalisation; the day's
+      // observational interest stays as it was known before the credit.
       final closing = ledger.balance(accountId, asOfDay: kWindowEndDay);
       final avail = auths.available(ledger, accountId, asOfDay: kWindowEndDay);
       final prev = asKnown[kWindowEndDay]![accountId]!;
@@ -309,7 +310,7 @@ final class ReplayRunner {
         closing: closing,
         available: avail,
         feesBookedToday: prev.feesBookedToday,
-        observationalInterest: capitalised[accountId]!,
+        observationalInterest: prev.observationalInterest,
         authSummary: prev.authSummary,
         errors: prev.errors,
       );
```

## The run

- run folder: `mal-ledger-interest`
