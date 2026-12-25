import 'package:mal_ledger/mal_ledger.dart';
import 'package:test/test.dart';

void main() {
  test('available on a past day subtracts the hold that was open then', () {
    final ledger = Ledger(accountCurrencies: {'ACC-001': Currency.aed});
    ledger.registerAccount('ACC-001', Currency.aed);
    ledger.post(
      accountId: 'ACC-001',
      type: EntryType.credit,
      amount: Money.parse(Currency.aed, '1200.00'),
      bookingDay: 1,
      valueDate: 1,
    );
    final book = AuthorizationBook();
    book.requestHold(
      ledger: ledger,
      authId: 'Auth-A',
      accountId: 'ACC-001',
      holdAmount: Money.parse(Currency.aed, '200.00'),
      bookingDay: 2,
      valueDate: 2,
    );
    book.settle(
      ledger: ledger,
      authId: 'Auth-A',
      settleAmount: Money.parse(Currency.aed, '200.00'),
      bookingDay: 3,
      valueDate: 3,
    );
    final day2 = book.available(ledger, 'ACC-001', asOfDay: 2);
    expect(
      day2.minorUnits,
      100000,
      reason: 'the 200.00 hold was open on day 2, so available was 1000.00',
    );
  });
}
