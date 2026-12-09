import 'package:flutter/material.dart';

import 'app.dart';
import 'providers/vehicle_provider.dart';
import 'services/backend_auth_service.dart';
import 'services/billing_service.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  final authService = BackendAuthService();
  final vehicleProvider = VehicleProvider();

  // Load the user's vehicles when they sign in, clear them when they sign out.
  authService.authStateChanges.listen((user) {
    if (user != null) {
      vehicleProvider.load();
      BillingService.instance.refresh();
    } else {
      vehicleProvider.setVehicles([]);
    }
  });

  // Purchases made while the app was closed arrive on this stream.
  BillingService.instance.start();

  // Before the first frame, so a returning driver lands on Home, not Sign in.
  await authService.restoreSession();

  runApp(
    AutoIntelApp(
      authService: authService,
      vehicleProvider: vehicleProvider,
    ),
  );
}
