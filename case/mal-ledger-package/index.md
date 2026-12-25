# The restated per-value-day table counts authorisations booked after that day

- repository: `Ghon4/mal-ledger` at `55f85dd`
- compared with: `94bd0c4`
- branch: `docs/the-restated-per-value-day-table`
- commit message: `docs: the restated per-value-day table counts authorisations booked after that day`
- diff: 3 lines in 1 file(s), cap 40 / 3

## The defect

RestatedDayRow.authSummary for a given day lists every authorisation on the account, including ones whose bookingDay is later than that day, so the Day 1 row reports authorisations that did not exist yet.

The right behaviour: Each day's restated row lists only authorisations with bookingDay <= that day.

## The reproduction

`stages/s3/repro_fix_94bd0c4.dart`, pinned to `55f85dd`:

```
MAL_LEDGER_AUTH_SUMMARY_BUG
Unhandled exception:
Exception: Wrong behaviour present
#0      main (file:///home/runner/work/repo-investigator/repo-investigator/runs/mal-ledger-package/work/repo/tool/repro_fix_94bd0c4.dart:13:13)
#1      _delayEntrypointInvocation.<anonymous closure> (dart:isolate-patch/isolate_patch.dart:313:19)
#2      _RawReceivePort._handleMessage (dart:isolate-patch/isolate_patch.dart:192:12)
```

exit code 255.

On `94bd0c4`:

```
(nothing printed)
```

exit code 0.

## The failing test

`test/replay_auth_summary_test.dart` on the pinned commit: None failed, None errors. With the change applied: passed.

## The suite

| | passed | failed | errors |
| --- | --- | --- | --- |
| pinned commit | 27 | 1 | 0 |
| with the change | 28 | 1 | 0 |

Failures that were already in the repo, and are not blamed on this change: INTENTIONAL FAIL: Auth-B decision is path-dependent

## The change

```diff
--- a/lib/replay/runner.dart
+++ b/lib/replay/runner.dart
@@ -358,8 +358,9 @@ final class ReplayRunner {
           }
         }
         final daily = restatedDaily[accountId]![day - 1];
+        // Only auths that already existed as of this value day (by booking day).
         final authLines = auths.all.values
-            .where((a) => a.accountId == accountId)
+            .where((a) => a.accountId == accountId && a.bookingDay <= day)
             .map(auths.describe)
             .join('; ');
         restatedByDay[day]![accountId] = RestatedDayRow(
```

## The run

- run folder: `mal-ledger-package`
