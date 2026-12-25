// Fixes for what the 2026-12-25 test on a real phone found.
import 'package:autointel/models/vehicle.dart';
import 'package:autointel/providers/vehicle_provider.dart';
import 'package:autointel/screens/garage_screen.dart';
import 'package:autointel/services/data_repository.dart';
import 'package:autointel/utils/chat_text.dart';
import 'package:autointel/utils/currency.dart';
import 'package:autointel/widgets/load_state.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:provider/provider.dart';

class _Repo extends DataRepository {
  _Repo(this.cars);

  final List<Vehicle> cars;
  final List<Vehicle> created = [];
  final List<String> deleted = [];
  bool failDelete = false;

  @override
  Future<List<Vehicle>> fetchVehicles() async => List.of(cars);

  @override
  Future<Vehicle> createVehicle(Vehicle vehicle) async {
    created.add(vehicle);
    final saved = Vehicle(
      id: 'new-${created.length}',
      make: vehicle.make,
      model: vehicle.model,
      year: vehicle.year,
      nickname: vehicle.nickname,
    );
    cars.add(saved);
    return saved;
  }

  @override
  Future<void> deleteVehicle(String id) async {
    if (failDelete) throw const DataException("Couldn't delete the car.");
    deleted.add(id);
    cars.removeWhere((v) => v.id == id);
  }
}

Vehicle _car(String id, String model) =>
    Vehicle(id: id, make: 'Toyota', model: model, year: 2012);

Future<(VehicleProvider, _Repo)> _garage(WidgetTester tester) async {
  final repo = _Repo([_car('a', 'Fielder'), _car('b', 'Harrier')]);
  final provider = VehicleProvider(repository: repo);
  await provider.load();
  await tester.pumpWidget(
    ChangeNotifierProvider<VehicleProvider>.value(
      value: provider,
      child: const MaterialApp(home: GarageScreen()),
    ),
  );
  await tester.pumpAndSettle();
  return (provider, repo);
}

void main() {
  group('Chat replies show formatting, not markdown symbols', () {
    String plain(TextSpan span) => span.toPlainText();

    List<TextSpan> boldParts(TextSpan span) => span.children!
        .whereType<TextSpan>()
        .where((s) => s.style?.fontWeight == FontWeight.w700)
        .toList();

    test('**bold** loses its asterisks and is bold', () {
      final span = chatReplySpan(
        'Yes. **Stop immediately** if it flashes.',
        const TextStyle(),
      );
      expect(plain(span), 'Yes. Stop immediately if it flashes.');
      expect(boldParts(span).single.text, 'Stop immediately');
    });

    test('"- " and "* " lines become bullets', () {
      final span = chatReplySpan(
        'Ask them:\n- Itemised quote\n* Old parts back',
        null,
      );
      expect(plain(span), 'Ask them:\n• Itemised quote\n• Old parts back');
    });

    test('a bullet that starts bold keeps both', () {
      final span = chatReplySpan('- **Can you drive?** Yes, short-term.', null);
      expect(plain(span), '• Can you drive? Yes, short-term.');
      expect(boldParts(span).single.text, 'Can you drive?');
    });

    test('headings lose their hashes and are bold', () {
      final span = chatReplySpan('## What to check\nThe O2 sensor.', null);
      expect(plain(span), 'What to check\nThe O2 sensor.');
      expect(boldParts(span).single.text, 'What to check');
    });

    test('plain text, codes and maths are left alone', () {
      const text = 'P0420 means 2 * 3 checks; see sensor_1 data.';
      expect(plain(chatReplySpan(text, null)), text);
      expect(boldParts(chatReplySpan(text, null)), isEmpty);
    });
  });

  group('Price fields name the chosen currency', () {
    test('shillings, dollars and plain numbers', () {
      expect(AppCurrency.fieldLabel('Cost', currency: 'KES'), 'Cost (Ksh)');
      expect(AppCurrency.fieldLabel('Cost', currency: 'USD'), r'Cost ($)');
      final saved = AppCurrency.code.value;
      AppCurrency.code.value = null;
      addTearDown(() => AppCurrency.code.value = saved);
      expect(AppCurrency.fieldLabel('Cost'), 'Cost');
    });
  });

  group('Add Vehicle checks what was typed', () {
    testWidgets('an empty form saves nothing and says what is missing', (
      tester,
    ) async {
      final (provider, repo) = await _garage(tester);
      await tester.tap(find.text('Add Vehicle'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Save'));
      await tester.pumpAndSettle();

      expect(repo.created, isEmpty);
      expect(provider.vehicles, hasLength(2));
      expect(find.byType(AddVehicleDialog), findsOneWidget);
      expect(find.text('Enter the make, e.g. Toyota'), findsOneWidget);
      expect(find.text('Enter the model, e.g. Fielder'), findsOneWidget);
      expect(find.textContaining('Enter a year from 1900'), findsOneWidget);

      // Fixing a field clears its message.
      await tester.enterText(find.widgetWithText(TextField, 'Make'), 'Mazda');
      await tester.pump();
      expect(find.text('Enter the make, e.g. Toyota'), findsNothing);
    });

    testWidgets('a year in the future is refused', (tester) async {
      final (_, repo) = await _garage(tester);
      await tester.tap(find.text('Add Vehicle'));
      await tester.pumpAndSettle();
      await tester.enterText(find.widgetWithText(TextField, 'Make'), 'Mazda');
      await tester.enterText(find.widgetWithText(TextField, 'Model'), 'Demio');
      await tester.enterText(find.widgetWithText(TextField, 'Year'), '2099');
      await tester.tap(find.text('Save'));
      await tester.pumpAndSettle();

      expect(repo.created, isEmpty);
      expect(find.textContaining('Enter a year from 1900'), findsOneWidget);
    });

    testWidgets('a complete form saves what was typed', (tester) async {
      final (provider, repo) = await _garage(tester);
      await tester.tap(find.text('Add Vehicle'));
      await tester.pumpAndSettle();
      await tester.enterText(find.widgetWithText(TextField, 'Make'), ' Mazda ');
      await tester.enterText(find.widgetWithText(TextField, 'Model'), 'Demio');
      await tester.enterText(find.widgetWithText(TextField, 'Year'), '2014');
      await tester.tap(find.text('Save'));
      await tester.pumpAndSettle();

      final saved = repo.created.single;
      expect((saved.make, saved.model, saved.year), ('Mazda', 'Demio', 2014));
      expect(find.byType(AddVehicleDialog), findsNothing);
      expect(provider.vehicles, hasLength(3));
    });
  });

  group('Deleting a car', () {
    Future<void> openDelete(WidgetTester tester, String name) async {
      await tester.tap(find.byTooltip('Options for $name'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Delete car'));
      await tester.pumpAndSettle();
    }

    testWidgets('asks first, and Cancel keeps the car', (tester) async {
      final (provider, repo) = await _garage(tester);
      await openDelete(tester, 'Toyota Fielder');

      expect(find.text('Delete car?'), findsOneWidget);
      await tester.tap(find.text('Cancel'));
      await tester.pumpAndSettle();
      expect(repo.deleted, isEmpty);
      expect(provider.vehicles, hasLength(2));
    });

    testWidgets('Delete removes only that car', (tester) async {
      final (provider, repo) = await _garage(tester);
      provider.select('a');
      await openDelete(tester, 'Toyota Fielder');
      await tester.tap(find.widgetWithText(TextButton, 'Delete'));
      await tester.pumpAndSettle();

      expect(repo.deleted, ['a']);
      expect(provider.vehicles.map((v) => v.id), ['b']);
      expect(provider.selected?.id, 'b');
      expect(find.text('Car deleted'), findsOneWidget);
      expect(find.text('Toyota Fielder'), findsNothing);
    });

    testWidgets('the menu does not start a scan', (tester) async {
      await _garage(tester);
      await tester.tap(find.byTooltip('Options for Toyota Harrier'));
      await tester.pumpAndSettle();
      expect(find.text('Delete car'), findsOneWidget);
      expect(find.byType(GarageScreen), findsOneWidget);
      expect(find.text('Diagnostics'), findsNothing);
    });

    testWidgets('a failed delete keeps the car and says why', (tester) async {
      final (provider, repo) = await _garage(tester);
      repo.failDelete = true;
      await openDelete(tester, 'Toyota Harrier');
      await tester.tap(find.widgetWithText(TextButton, 'Delete'));
      await tester.pumpAndSettle();

      expect(provider.vehicles, hasLength(2));
      expect(find.text("Couldn't delete the car."), findsOneWidget);
    });
  });

  group('Date row in the log dialogs', () {
    testWidgets('has its own Material, so it scrolls with the form', (
      tester,
    ) async {
      var taps = 0;
      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: DateRow(text: 'Date: Dec 25, 2026', onTap: () => taps++),
          ),
        ),
      );
      expect(
        find.ancestor(
          of: find.byType(ListTile),
          matching: find.byType(Material),
        ),
        findsWidgets,
      );
      final tile = tester.widget<ListTile>(find.byType(ListTile));
      expect(tile.tileColor, isNull);
      await tester.tap(find.text('Date: Dec 25, 2026'));
      expect(taps, 1);
    });
  });
}
