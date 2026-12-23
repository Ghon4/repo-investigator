import 'package:mal_ledger/mal_ledger.dart';
import 'package:test/test.dart';

void main() {
  test('Day 6 as-known interest is that day\'s interest, not the credit', () {
    final result = ReplayRunner().run();
    for (final accountId in <String>['ACC-001', 'ACC-002']) {
      final day6 = result.asKnownByDay[6]![accountId]!;
      final restated = result.restatedDailyInterest[accountId]![5];
      expect(
        day6.observationalInterest.minorUnits,
        restated.minorUnits,
        reason: 'Day 6 reports the six-day capitalisation credit, not the day',
      );
    }
  });
}
