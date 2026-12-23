import 'package:autointel/models/vehicle.dart';
import 'package:autointel/providers/vehicle_provider.dart';
import 'package:autointel/services/api_service.dart';
import 'package:autointel/services/data_repository.dart';
import 'package:autointel/utils/currency.dart';
import 'package:flutter_test/flutter_test.dart';

class _TwoCars extends DataRepository {
  @override
  Future<List<Vehicle>> fetchVehicles() async => [
    Vehicle(id: 'a', make: 'Toyota', model: 'Fielder', year: 2012),
    Vehicle(id: 'b', make: 'Mazda', model: 'Demio', year: 2015),
  ];
}

void main() {
  group('chat history sent to the server', () {
    List<Map<String, String>> turns(int n) => [
      for (var i = 0; i < n; i++)
        {'role': i.isEven ? 'user' : 'assistant', 'content': 'm$i'},
    ];

    test('a long conversation sends only the newest messages', () {
      final sent = ApiService.chatWindow(turns(151));
      expect(sent, hasLength(ApiService.chatHistoryLimit));
      expect(sent.last['content'], 'm150');
    });

    test('a short conversation is sent whole', () {
      expect(ApiService.chatWindow(turns(5)), hasLength(5));
    });

    test('a very long reply is cut to the server limit', () {
      final sent = ApiService.chatWindow([
        {'role': 'assistant', 'content': 'x' * 9000},
        {'role': 'user', 'content': 'and?'},
      ]);
      expect(sent.first['content'], hasLength(ApiService.chatMessageChars));
      expect(sent.last['content'], 'and?');
    });
  });

  group('the car the app shows', () {
    test('is the first car until another is picked', () async {
      final provider = VehicleProvider(repository: _TwoCars());
      expect(provider.selected, isNull);
      await provider.load();
      expect(provider.selected!.id, 'a');
      provider.select('b');
      expect(provider.selected!.id, 'b');
    });

    test('resets on sign-out', () async {
      final provider = VehicleProvider(repository: _TwoCars());
      await provider.load();
      provider.select('b');
      provider.setVehicles([]);
      expect(provider.selected, isNull);
    });
  });

  group('prices', () {
    test('show the chosen currency', () {
      expect(AppCurrency.format(1250, currency: 'KES'), 'Ksh 1,250.00');
      expect(AppCurrency.format(12, currency: 'USD'), r'$12.00');
    });

    test('are plain numbers when no currency is chosen', () {
      AppCurrency.code.value = null;
      expect(AppCurrency.format(1250), '1,250.00');
    });
  });
}
