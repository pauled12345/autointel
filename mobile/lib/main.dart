import 'package:firebase_core/firebase_core.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import 'app.dart';
import 'firebase_options.dart';
import 'models/app_user.dart';
import 'providers/notification_provider.dart';
import 'providers/vehicle_provider.dart';
import 'services/billing_service.dart';
import 'services/firebase_auth_service.dart';
import 'services/push_service.dart';
import 'theme/app_theme.dart';
import 'utils/currency.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  registerAssetLicenses();
  // Photos run under the status bar, so let them show through it.
  SystemChrome.setSystemUIOverlayStyle(
    const SystemUiOverlayStyle(
      statusBarColor: Colors.transparent,
      statusBarIconBrightness: Brightness.light,
      systemNavigationBarColor: AppColors.panel,
      systemNavigationBarIconBrightness: Brightness.light,
    ),
  );

  try {
    await Firebase.initializeApp(
      options: DefaultFirebaseOptions.currentPlatform,
    );
  } catch (e) {
    runApp(FirebaseSetupErrorApp(error: e));
    return;
  }

  // Firebase restores the last session itself before the first auth event.
  final authService = FirebaseAuthService();
  final vehicleProvider = VehicleProvider();
  final notificationProvider = NotificationProvider();
  final pushService = PushService();
  pushService.foregroundAlerts.listen(notificationProvider.addFromPush);

  // Load data only for accounts the API will accept (verified email), and
  // clear it on sign-out.
  String? loadedFor;
  authService.authStateChanges.listen((AppUser? user) {
    final ready = user != null && user.emailVerified;
    if (ready && loadedFor != user.id) {
      loadedFor = user.id;
      vehicleProvider.load();
      BillingService.instance
        ..reset()
        ..refresh();
      notificationProvider.refresh();
      pushService.enable();
    } else if (!ready && loadedFor != null) {
      loadedFor = null;
      vehicleProvider.setVehicles([]);
      BillingService.instance.reset();
      notificationProvider.clear();
    }
  });

  await AppCurrency.load();

  // Purchases made while the app was closed arrive on this stream.
  BillingService.instance.start();

  runApp(
    AutoIntelApp(
      authService: authService,
      vehicleProvider: vehicleProvider,
      notificationProvider: notificationProvider,
      beforeSignOut: pushService.disable,
    ),
  );
}

/// Shown when the build has no Firebase configuration, instead of a crash.
class FirebaseSetupErrorApp extends StatelessWidget {
  final Object error;

  const FirebaseSetupErrorApp({super.key, required this.error});

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      debugShowCheckedModeBanner: false,
      theme: buildAppTheme(),
      home: Scaffold(
        body: SafeArea(
          child: Padding(
            padding: const EdgeInsets.all(24),
            child: Column(
              mainAxisAlignment: MainAxisAlignment.center,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const Icon(Icons.cloud_off, size: 40),
                const SizedBox(height: 16),
                Text(
                  'Sign-in is not set up',
                  style: Theme.of(context).textTheme.headlineSmall,
                ),
                const SizedBox(height: 8),
                const Text(
                  'This build has no Firebase configuration. Run `flutterfire configure` '
                  'in the mobile folder and rebuild the app.',
                ),
                const SizedBox(height: 16),
                Text('$error', style: Theme.of(context).textTheme.bodySmall),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

/// Lists the bundled fonts (SIL Open Font License, which asks for its text to
/// travel with the fonts) and the photo credits on the app's licences page.
void registerAssetLicenses() {
  LicenseRegistry.addLicense(() async* {
    yield LicenseEntryWithLineBreaks([
      'Barlow',
      'Barlow Condensed',
    ], await rootBundle.loadString('assets/fonts/OFL.txt'));
    yield LicenseEntryWithLineBreaks([
      'Photos',
    ], await rootBundle.loadString('assets/images/CREDITS.md'));
  });
}
