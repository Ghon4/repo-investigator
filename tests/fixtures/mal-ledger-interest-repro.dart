import 'dart:io';

import 'package:mal_ledger/mal_ledger.dart';

/// Prints the marker when Day 6 reports the capitalisation credit instead of
/// the day's own observational interest.
void main() {
  final result = ReplayRunner().run();
  var wrong = false;
  for (final accountId in <String>['ACC-001', 'ACC-002']) {
    final day6 = result.asKnownByDay[6]![accountId]!;
    final credit = result.capitalised[accountId]!.minorUnits;
    final restated = result.restatedDailyInterest[accountId]![5].minorUnits;
    if (day6.observationalInterest.minorUnits != restated &&
        day6.observationalInterest.minorUnits == credit) {
      wrong = true;
      print(
        'MAL_LEDGER_DAY6_INTEREST_BUG $accountId day6='
        '${day6.observationalInterest.minorUnits} credit=$credit restated=$restated',
      );
    }
  }
  if (wrong) {
    exit(255);
  }
}
