import 'package:mal_ledger/mal_ledger.dart';
import 'package:test/test.dart';

void main() {
  test(
    'RestatedDayRow authSummary does not include authorisations booked after that day',
    () {
      final result = ReplayRunner().run();
      for (final entry in result.restatedByDay.entries) {
        final day = entry.key;
        for (final row in entry.value.values) {
          for (final auth in result.auths.all.values) {
            if (auth.accountId == row.accountId && auth.bookingDay > day) {
              expect(
                row.authSummary.contains(auth.id),
                isFalse,
                reason: 'Day row should not contain auth booked on a later day',
              );
            }
          }
        }
      }
    },
  );
}
