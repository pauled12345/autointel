import 'package:autointel/app.dart';
import 'package:autointel/models/app_user.dart';
import 'package:autointel/providers/auth_provider.dart';
import 'package:autointel/screens/login_screen.dart';
import 'package:autointel/screens/verify_email_screen.dart';
import 'package:autointel/services/auth_service.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:provider/provider.dart';

import 'fake_auth_service.dart';

Widget _wrap(AuthService service, {Widget home = const AuthGate()}) {
  return ChangeNotifierProvider(
    create: (_) => AuthProvider(service),
    child: MaterialApp(home: home),
  );
}

void main() {
  group('password rules', () {
    test('passwordProblem', () {
      expect(passwordProblem('short1'), 'At least 8 characters');
      expect(passwordProblem('allletters'), 'Use letters and numbers');
      expect(passwordProblem('12345678'), 'Use letters and numbers');
      expect(passwordProblem('letters123'), isNull);
    });

    test('isValidEmail', () {
      expect(isValidEmail('a@b.co'), isTrue);
      expect(isValidEmail('a@b'), isFalse);
      expect(isValidEmail('no at.co'), isFalse);
    });
  });

  group('AuthGate', () {
    testWidgets('signed out shows the sign-in screen', (tester) async {
      await tester.pumpWidget(_wrap(FakeAuthService()));
      expect(find.byType(LoginScreen), findsOneWidget);
    });

    testWidgets('unverified account shows the verify screen', (tester) async {
      final service = FakeAuthService(
          user: const AppUser(id: 'u1', email: 'a@b.co', emailVerified: false));
      await tester.pumpWidget(_wrap(service));
      expect(find.byType(VerifyEmailScreen), findsOneWidget);
      expect(find.textContaining('a@b.co'), findsOneWidget);
    });
  });

  group('LoginScreen', () {
    testWidgets('validates before calling the service', (tester) async {
      final service = FakeAuthService();
      await tester.pumpWidget(_wrap(service, home: const LoginScreen()));
      await tester.tap(find.byKey(const Key('submit')));
      await tester.pump();
      expect(find.text('Enter a valid email'), findsOneWidget);
      expect(find.text('Enter your password'), findsOneWidget);
      expect(service.calls, isEmpty);
    });

    testWidgets('signs in and shows server errors', (tester) async {
      final service = FakeAuthService()
        ..nextError = const AuthException('Wrong email or password.');
      await tester.pumpWidget(_wrap(service, home: const LoginScreen()));
      await tester.enterText(find.byKey(const Key('email')), 'a@b.co');
      await tester.enterText(find.byKey(const Key('password')), 'whatever');
      await tester.tap(find.byKey(const Key('submit')));
      await tester.pumpAndSettle();
      expect(service.calls, ['signIn:a@b.co']);
      expect(find.text('Wrong email or password.'), findsOneWidget);
    });

    testWidgets('create-account mode enforces the password rules', (tester) async {
      final service = FakeAuthService();
      await tester.pumpWidget(_wrap(service, home: const LoginScreen()));
      await tester.tap(find.text("Don't have an account? Create one"));
      await tester.pump();
      await tester.enterText(find.byKey(const Key('email')), 'new@b.co');
      await tester.enterText(find.byKey(const Key('password')), 'short');
      await tester.tap(find.byKey(const Key('submit')));
      await tester.pump();
      expect(find.text('At least 8 characters'), findsOneWidget);
      expect(service.calls, isEmpty);

      await tester.enterText(find.byKey(const Key('password')), 'letters123');
      await tester.tap(find.byKey(const Key('submit')));
      await tester.pumpAndSettle();
      expect(service.calls, ['register:new@b.co']);
    });

    testWidgets('forgot password sends the link and shows a notice', (tester) async {
      final service = FakeAuthService();
      await tester.pumpWidget(_wrap(service, home: const LoginScreen()));
      await tester.enterText(find.byKey(const Key('email')), 'a@b.co');
      await tester.tap(find.text('Forgot password?'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Send link'));
      await tester.pumpAndSettle();
      expect(service.calls, ['reset:a@b.co']);
      expect(find.textContaining('reset link is on its way'), findsOneWidget);
    });

    testWidgets('Google button calls Google sign-in', (tester) async {
      final service = FakeAuthService();
      await tester.pumpWidget(_wrap(service, home: const LoginScreen()));
      await tester.ensureVisible(find.byKey(const Key('google')));
      await tester.tap(find.byKey(const Key('google')));
      await tester.pumpAndSettle();
      expect(service.calls, ['google']);
    });
  });

  group('VerifyEmailScreen', () {
    testWidgets('resend shows a notice', (tester) async {
      final service = FakeAuthService(
          user: const AppUser(id: 'u1', email: 'a@b.co', emailVerified: false));
      await tester.pumpWidget(_wrap(service));
      await tester.tap(find.byKey(const Key('resend')));
      await tester.pumpAndSettle();
      expect(service.calls, ['resend']);
      expect(find.textContaining('Verification email sent'), findsOneWidget);
    });

    testWidgets('"I\'ve verified" before clicking the link shows an error', (tester) async {
      final service = FakeAuthService(
          user: const AppUser(id: 'u1', email: 'a@b.co', emailVerified: false));
      await tester.pumpWidget(_wrap(service));
      await tester.tap(find.byKey(const Key('verified')));
      await tester.pumpAndSettle();
      expect(find.textContaining('Not verified yet'), findsOneWidget);
      expect(find.byType(VerifyEmailScreen), findsOneWidget);
    });

    testWidgets('use a different account signs out', (tester) async {
      final service = FakeAuthService(
          user: const AppUser(id: 'u1', email: 'a@b.co', emailVerified: false));
      await tester.pumpWidget(_wrap(service));
      await tester.tap(find.text('Use a different account'));
      await tester.pumpAndSettle();
      expect(find.byType(LoginScreen), findsOneWidget);
    });
  });
}
