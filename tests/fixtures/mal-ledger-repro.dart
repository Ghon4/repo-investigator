import 'package:mal_ledger/replay/runner.dart';
import 'package:mal_ledger/authorization.dart';

void main() {
  final result = ReplayRunner().run();
  for (final entry in result.restatedByDay.entries) {
    final day = entry.key;
    for (final row in entry.value.values) {
      for (final auth in result.auths.all.values) {
        if (auth.accountId == row.accountId && auth.bookingDay > day) {
          if (row.authSummary.contains(auth.id)) {
            print('MAL_LEDGER_AUTH_SUMMARY_BUG');
            throw Exception('Wrong behaviour present');
          }
        }
      }
    }
  }
}
