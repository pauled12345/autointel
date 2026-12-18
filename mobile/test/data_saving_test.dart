import 'dart:convert';
import 'dart:typed_data';

import 'package:autointel/models/fuel_log.dart';
import 'package:autointel/models/maintenance_log.dart';
import 'package:autointel/models/vehicle.dart';
import 'package:autointel/providers/vehicle_provider.dart';
import 'package:autointel/screens/diagnostics_screen.dart';
import 'package:autointel/screens/garage_screen.dart';
import 'package:autointel/screens/maintenance_screen.dart';
import 'package:autointel/services/api_service.dart';
import 'package:autointel/services/data_repository.dart';
import 'package:autointel/utils/format.dart';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:provider/provider.dart';

/// A server that is down: every save and load fails until [up] is true.
class FakeRepository extends DataRepository {
  bool up;
  final List<Vehicle> serverVehicles;
  final List<MaintenanceLog> serverServices = [];
  int vehicleSaves = 0;

  FakeRepository({this.up = true, List<Vehicle>? vehicles})
    : serverVehicles = vehicles ?? [];

  void _check(String what) {
    if (!up) {
      throw DataException(
        "$what The server took too long to respond. Please try again.",
      );
    }
  }

  @override
  Future<List<Vehicle>> fetchVehicles() async {
    _check("Couldn't load your cars.");
    return List.of(serverVehicles);
  }

  @override
  Future<Vehicle> createVehicle(Vehicle vehicle) async {
    vehicleSaves++;
    _check("Couldn't save the car.");
    final saved = Vehicle(
      id: 'server-uuid-${serverVehicles.length + 1}',
      make: vehicle.make,
      model: vehicle.model,
      year: vehicle.year,
      nickname: vehicle.nickname,
    );
    serverVehicles.add(saved);
    return saved;
  }

  @override
  Future<List<MaintenanceLog>> fetchMaintenance(String vehicleId) async {
    _check("Couldn't load the service history.");
    return List.of(serverServices);
  }

  @override
  Future<MaintenanceLog> createMaintenance(
    String vehicleId,
    MaintenanceLog log,
  ) async {
    _check("Couldn't save the service.");
    final saved = MaintenanceLog(
      id: 'svc-${serverServices.length + 1}',
      type: log.type,
      date: log.date,
      mileageKm: log.mileageKm,
      cost: log.cost,
      notes: log.notes,
    );
    serverServices.add(saved);
    return saved;
  }
}

Vehicle _car(String id) =>
    Vehicle(id: id, make: 'Toyota', model: 'Fielder', year: 2012);

Widget _app(VehicleProvider provider, Widget child) =>
    ChangeNotifierProvider<VehicleProvider>.value(
      value: provider,
      child: MaterialApp(home: child),
    );

/// Answers every request with [status] and a FastAPI-style detail.
class _FailingAdapter implements HttpClientAdapter {
  final int status;
  _FailingAdapter(this.status);

  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<Uint8List>? requestStream,
    Future<void>? cancelFuture,
  ) async {
    return ResponseBody.fromString(
      jsonEncode({'detail': 'Vehicle not found'}),
      status,
      headers: {
        Headers.contentTypeHeader: [Headers.jsonContentType],
      },
    );
  }

  @override
  void close({bool force = false}) {}
}

void main() {
  group('DataRepository', () {
    test(
      'a failed save throws with the reason instead of pretending it worked',
      () async {
        final dio = Dio(BaseOptions(baseUrl: 'http://test'))
          ..httpClientAdapter = _FailingAdapter(404);
        final repo = DataRepository(ApiService(dio: dio));
        final log = MaintenanceLog(
          id: '',
          type: 'oil_change',
          date: DateTime(2026, 12, 1),
          mileageKm: 1000,
          cost: 20,
        );

        await expectLater(
          repo.createMaintenance('some-car', log),
          throwsA(
            isA<DataException>().having(
              (e) => e.message,
              'message',
              "Couldn't save the service. Vehicle not found",
            ),
          ),
        );
        await expectLater(repo.fetchVehicles(), throwsA(isA<DataException>()));
      },
    );
  });

  group('VehicleProvider', () {
    test(
      'a car is added only once the server has saved it, with the server id',
      () async {
        final provider = VehicleProvider(repository: FakeRepository());
        expect(await provider.addVehicle(_car('')), isNull);
        expect(provider.vehicles.single.id, 'server-uuid-1');
      },
    );

    test('a failed save adds nothing and says why', () async {
      final provider = VehicleProvider(repository: FakeRepository(up: false));
      final error = await provider.addVehicle(_car(''));
      expect(error, startsWith("Couldn't save the car."));
      expect(provider.vehicles, isEmpty);
    });

    test('a failed load keeps the cars it had and reports the error', () async {
      final repo = FakeRepository(vehicles: [_car('a')]);
      final provider = VehicleProvider(repository: repo);
      await provider.load();
      repo.up = false;
      await provider.load();
      expect(provider.vehicles.single.id, 'a');
      expect(provider.loadError, startsWith("Couldn't load your cars."));
      expect(provider.loading, isFalse);
    });

    test('a load that finishes after sign-out is dropped', () async {
      final provider = VehicleProvider(
        repository: FakeRepository(vehicles: [_car('a')]),
      );
      final pending = provider.load();
      provider.setVehicles([]); // signed out meanwhile
      await pending;
      expect(provider.vehicles, isEmpty);
    });
  });

  group('Garage screen', () {
    testWidgets('a failed load offers Retry instead of "No vehicles yet"', (
      tester,
    ) async {
      final repo = FakeRepository(up: false, vehicles: [_car('a')]);
      final provider = VehicleProvider(repository: repo);
      await provider.load();
      await tester.pumpWidget(_app(provider, const GarageScreen()));

      expect(find.text('No vehicles yet'), findsNothing);
      expect(find.textContaining("Couldn't load your cars."), findsOneWidget);

      repo.up = true;
      await tester.tap(find.text('Retry'));
      await tester.pumpAndSettle();
      expect(find.text('Toyota Fielder · 2012'), findsOneWidget);
    });

    testWidgets('a failed save keeps the dialog open with what was typed', (
      tester,
    ) async {
      final repo = FakeRepository(up: false);
      final provider = VehicleProvider(repository: repo);
      await tester.pumpWidget(_app(provider, const GarageScreen()));

      await tester.tap(find.text('Add Vehicle'));
      await tester.pumpAndSettle();
      await tester.enterText(find.widgetWithText(TextField, 'Make'), 'Mazda');
      await tester.enterText(find.widgetWithText(TextField, 'Model'), 'Demio');
      await tester.enterText(find.widgetWithText(TextField, 'Year'), '2014');
      await tester.tap(find.text('Save'));
      await tester.pumpAndSettle();

      expect(find.byType(AddVehicleDialog), findsOneWidget);
      expect(find.byKey(const Key('save-error')), findsOneWidget);
      expect(find.text('Mazda'), findsOneWidget);
      expect(provider.vehicles, isEmpty);

      repo.up = true;
      await tester.tap(find.text('Save'));
      await tester.pumpAndSettle();
      expect(find.byType(AddVehicleDialog), findsNothing);
      expect(provider.vehicles.single.id, 'server-uuid-1');
      expect(repo.vehicleSaves, 2);
    });
  });

  group('Maintenance screen', () {
    Future<(FakeRepository, VehicleProvider)> setUp(WidgetTester tester) async {
      final repo = FakeRepository(vehicles: [_car('car-1')]);
      final provider = VehicleProvider(repository: repo);
      await provider.load();
      return (repo, provider);
    }

    testWidgets('a failed save keeps the dialog open and logs nothing', (
      tester,
    ) async {
      final (repo, provider) = await setUp(tester);
      await tester.pumpWidget(
        _app(provider, MaintenanceScreen(repository: repo)),
      );
      await tester.pumpAndSettle();

      repo.up = false;
      await tester.tap(find.byTooltip('Log Service'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Save'));
      await tester.pumpAndSettle();

      expect(find.byType(AddServiceDialog), findsOneWidget);
      expect(find.textContaining("Couldn't save the service."), findsOneWidget);
      expect(repo.serverServices, isEmpty);

      repo.up = true;
      await tester.tap(find.text('Save'));
      await tester.pumpAndSettle();
      expect(find.byType(AddServiceDialog), findsNothing);
      expect(find.text('Oil & Filter Change'), findsOneWidget);
      expect(repo.serverServices, hasLength(1));
    });

    testWidgets(
      'a failed load offers Retry instead of "No service history yet"',
      (tester) async {
        final (repo, provider) = await setUp(tester);
        repo.up = false;
        await tester.pumpWidget(
          _app(provider, MaintenanceScreen(repository: repo)),
        );
        await tester.pumpAndSettle();

        expect(find.text('No service history yet'), findsNothing);
        expect(find.text('Retry'), findsOneWidget);

        repo.up = true;
        await tester.tap(find.text('Retry'));
        await tester.pumpAndSettle();
        expect(find.text('No service history yet'), findsOneWidget);
      },
    );
  });

  group('Fuel economy', () {
    FuelLog fill(int odometer, double liters) => FuelLog(
      id: 'f$odometer',
      date: DateTime(2026),
      odometerKm: odometer,
      liters: liters,
      totalCost: 0,
    );

    test('fills without an odometer reading are left out', () {
      // 500 km on 40 L = 12.5 km/l. The fill with no reading (0) used to count
      // as "driven from 0 km", giving ~1,000 km/l.
      expect(
        averageFuelEconomyKml([fill(0, 30), fill(40000, 35), fill(40500, 40)]),
        12.5,
      );
    });

    test('needs two fills with readings', () {
      expect(averageFuelEconomyKml([fill(0, 30), fill(40000, 35)]), 0);
    });
  });

  group('Clear codes', () {
    Future<bool?> ask(WidgetTester tester, String button) async {
      bool? result;
      await tester.pumpWidget(
        MaterialApp(
          home: Builder(
            builder: (context) => TextButton(
              onPressed: () async => result = await confirmClearCodes(context),
              child: const Text('open'),
            ),
          ),
        ),
      );
      await tester.tap(find.text('open'));
      await tester.pumpAndSettle();
      expect(find.text('Clear fault codes?'), findsOneWidget);
      expect(find.textContaining('cannot be undone'), findsOneWidget);
      await tester.tap(find.text(button));
      await tester.pumpAndSettle();
      return result;
    }

    testWidgets('asks first, and Cancel clears nothing', (tester) async {
      expect(await ask(tester, 'Cancel'), isFalse);
    });

    testWidgets('clears only after the driver confirms', (tester) async {
      expect(await ask(tester, 'Clear codes'), isTrue);
    });
  });
}
