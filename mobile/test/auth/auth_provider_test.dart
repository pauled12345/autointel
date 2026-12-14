import 'package:autointel/models/app_user.dart';
import 'package:autointel/providers/auth_provider.dart';
import 'package:autointel/services/auth_service.dart';
import 'package:flutter_test/flutter_test.dart';

import 'fake_auth_service.dart';

void main() {
  late FakeAuthService service;
  late AuthProvider provider;

  setUp(() {
    service = FakeAuthService();
    provider = AuthProvider(service);
  });

  tearDown(() async {
    provider.dispose();
    await service.close();
  });

  group('AuthProvider', () {
    test('starts from the restored session', () {
      final restored = FakeAuthService(user: const AppUser(id: 'r1'));
      final p = AuthProvider(restored);
      expect(p.isSignedIn, isTrue);
      expect(p.user?.id, 'r1');
      p.dispose();
    });

    test('signIn succeeds and follows the auth stream', () async {
      expect(await provider.signIn('a@b.co', 'secret123'), isTrue);
      await pumpEventQueue();
      expect(provider.isSignedIn, isTrue);
      expect(provider.needsEmailVerification, isFalse);
      expect(provider.error, isNull);
      expect(provider.busy, isFalse);
    });

    test('shows the AuthException message on failure', () async {
      service.nextError = const AuthException('Wrong email or password.');
      expect(await provider.signIn('a@b.co', 'bad'), isFalse);
      expect(provider.error, 'Wrong email or password.');
      expect(provider.isSignedIn, isFalse);
    });

    test('hides raw errors behind a generic message', () async {
      service.nextError = StateError('[firebase_auth/internal] boom');
      await provider.signIn('a@b.co', 'x');
      expect(provider.error, 'Something went wrong. Please try again.');
    });

    test('a cancelled Google sheet is not an error', () async {
      service.nextError = const AuthCancelled();
      expect(await provider.signInWithGoogle(), isFalse);
      expect(provider.error, isNull);
    });

    test('registering leaves the account waiting for verification', () async {
      await provider.register('new@b.co', 'secret123');
      await pumpEventQueue();
      expect(provider.isSignedIn, isTrue);
      expect(provider.needsEmailVerification, isTrue);
    });

    test('password reset sets a notice and never says who has an account', () async {
      expect(await provider.sendPasswordReset('a@b.co'), isTrue);
      expect(provider.notice, contains('If an account uses a@b.co'));
      provider.clearMessages();
      expect(provider.notice, isNull);
    });

    test('checkVerified reports when the link was not clicked', () async {
      await provider.register('new@b.co', 'secret123');
      expect(await provider.checkVerified(), isFalse);
      expect(provider.error, contains('Not verified yet'));
    });

    test('checkVerified moves on once the email is verified', () async {
      await provider.register('new@b.co', 'secret123');
      service.verifyOnReload = true;
      expect(await provider.checkVerified(), isTrue);
      await pumpEventQueue();
      expect(provider.needsEmailVerification, isFalse);
    });

    test('deleteAccount passes the password and signs out', () async {
      await provider.signIn('a@b.co', 'secret123');
      expect(await provider.deleteAccount(password: 'secret123'), isTrue);
      await pumpEventQueue();
      expect(service.calls, contains('delete:secret123'));
      expect(provider.isSignedIn, isFalse);
    });

    test('signOut clears messages', () async {
      service.nextError = const AuthException('nope');
      await provider.signIn('a@b.co', 'x');
      await provider.signOut();
      expect(provider.error, isNull);
    });
  });
}
