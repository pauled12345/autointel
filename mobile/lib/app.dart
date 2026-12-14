import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import 'providers/auth_provider.dart';
import 'providers/notification_provider.dart';
import 'providers/vehicle_provider.dart';
import 'screens/login_screen.dart';
import 'screens/shell_screen.dart';
import 'screens/verify_email_screen.dart';
import 'services/auth_service.dart';
import 'theme/app_theme.dart';

class AutoIntelApp extends StatelessWidget {
  final AuthService authService;
  final VehicleProvider vehicleProvider;
  final NotificationProvider? notificationProvider;
  final Future<void> Function()? beforeSignOut;

  const AutoIntelApp({
    super.key,
    required this.authService,
    required this.vehicleProvider,
    this.notificationProvider,
    this.beforeSignOut,
  });

  @override
  Widget build(BuildContext context) {
    return MultiProvider(
      providers: [
        ChangeNotifierProvider(create: (_) => AuthProvider(authService, beforeSignOut: beforeSignOut)),
        ChangeNotifierProvider<VehicleProvider>.value(value: vehicleProvider),
        ChangeNotifierProvider<NotificationProvider>.value(
            value: notificationProvider ?? NotificationProvider()),
      ],
      child: MaterialApp(
        title: 'AutoIntel',
        debugShowCheckedModeBanner: false,
        theme: buildAppTheme(),
        home: const AuthGate(),
      ),
    );
  }
}

/// Sign in, then verify the email, then the app.
class AuthGate extends StatelessWidget {
  const AuthGate({super.key});

  @override
  Widget build(BuildContext context) {
    final auth = context.watch<AuthProvider>();
    if (!auth.isSignedIn) return const LoginScreen();
    if (auth.needsEmailVerification) return const VerifyEmailScreen();
    return const ShellScreen();
  }
}
