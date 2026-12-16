import 'package:autointel/services/api_service.dart';
import 'package:autointel/services/auth_service.dart';
import 'package:autointel/services/firebase_auth_service.dart';
import 'package:autointel/services/google_id_token_source.dart';
import 'package:firebase_auth/firebase_auth.dart';
import 'package:firebase_auth_mocks/firebase_auth_mocks.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mock_exceptions/mock_exceptions.dart';

UserInfo _provider(String providerId, String uid) => UserInfo.fromJson({
      'providerId': providerId,
      'uid': uid,
      'isAnonymous': false,
      'isEmailVerified': false,
    });

/// Stands in for the phone's Google account picker.
class _FakeGoogle implements GoogleIdTokenSource {
  _FakeGoogle({this.token, this.error});

  final String? token; // null = the user backed out
  final AuthException? error;
  int signOuts = 0;

  @override
  Future<String?> idToken() async {
    if (error != null) throw error!;
    return token;
  }

  @override
  Future<void> signOut() async => signOuts++;
}

void main() {
  tearDown(() => ApiService.tokenProvider = null);

  group('FirebaseAuthService', () {
    test('maps a verified password user and serves its token', () async {
      final auth = MockFirebaseAuth(
        signedIn: true,
        mockUser: MockUser(uid: 'u1', email: 'a@b.co', isEmailVerified: true),
      );
      final service = FirebaseAuthService(auth: auth);
      expect(service.currentUser?.id, 'u1');
      expect(service.currentUser?.emailVerified, isTrue);
      expect(ApiService.tokenProvider, isNotNull);
      expect(await ApiService.tokenProvider!(forceRefresh: false), isNotNull);
    });

    test('an unverified password account needs verification', () {
      final user = MockUser(
        uid: 'u2',
        email: 'new@b.co',
        isEmailVerified: false,
        providerData: [_provider('password', 'u2')],
      );
      final app = FirebaseAuthService.toAppUser(user)!;
      expect(app.emailVerified, isFalse);
      expect(app.hasPassword, isTrue);
    });

    test('a Google-only account counts as verified and has no password', () {
      final user = MockUser(
        uid: 'g1',
        email: 'g@b.co',
        isEmailVerified: false,
        providerData: [_provider('google.com', 'g1')],
      );
      final app = FirebaseAuthService.toAppUser(user)!;
      expect(app.emailVerified, isTrue);
      expect(app.hasPassword, isFalse);
    });

    test('sign in and sign out emit on the auth stream', () async {
      final auth = MockFirebaseAuth(
        mockUser: MockUser(uid: 'u1', email: 'a@b.co', isEmailVerified: true),
      );
      final service = FirebaseAuthService(auth: auth);
      expect(service.currentUser, isNull);
      expect(await service.getIdToken(), isNull);

      await service.signInWithEmail(' a@b.co ', 'secret123');
      expect(service.currentUser?.id, 'u1');

      await service.signOut();
      expect(service.currentUser, isNull);
    });

    test('turns Firebase errors into safe messages', () async {
      final auth = MockFirebaseAuth();
      whenCalling(Invocation.method(#signInWithEmailAndPassword, null))
          .on(auth)
          .thenThrow(FirebaseAuthException(code: 'wrong-password'));
      final service = FirebaseAuthService(auth: auth);
      await expectLater(
        service.signInWithEmail('a@b.co', 'bad'),
        throwsA(isA<AuthException>()
            .having((e) => e.message, 'message', 'Wrong email or password.')),
      );
    });

    test('password reset for an unknown address still succeeds', () async {
      final auth = MockFirebaseAuth();
      whenCalling(Invocation.method(#sendPasswordResetEmail, null))
          .on(auth)
          .thenThrow(FirebaseAuthException(code: 'user-not-found'));
      final service = FirebaseAuthService(auth: auth);
      await expectLater(service.sendPasswordReset('nobody@b.co'), completes);
    });

    test('deleting a password account needs the password first', () async {
      final auth = MockFirebaseAuth(
        signedIn: true,
        mockUser: MockUser(
          uid: 'u1',
          email: 'a@b.co',
          providerData: [_provider('password', 'u1')],
        ),
      );
      final service = FirebaseAuthService(auth: auth);
      await expectLater(
        service.deleteAccount(),
        throwsA(isA<AuthException>()
            .having((e) => e.message, 'message', contains('password'))),
      );
      expect(service.currentUser, isNotNull);
    });

    test('Google sign-in uses the picked account, no browser', () async {
      final auth = MockFirebaseAuth(
        mockUser: MockUser(
          uid: 'g1',
          email: 'g@b.co',
          providerData: [_provider('google.com', 'g1')],
        ),
      );
      final google = _FakeGoogle(token: 'google-id-token');
      final service = FirebaseAuthService(auth: auth, google: google);

      await service.signInWithGoogle();
      expect(service.currentUser?.id, 'g1');
      expect(service.currentUser?.emailVerified, isTrue);

      await service.signOut();
      expect(service.currentUser, isNull);
      expect(google.signOuts, 1, reason: 'next sign-in shows the picker again');
    });

    test('backing out of the Google picker is a cancel, not an error',
        () async {
      final auth = MockFirebaseAuth(mockUser: MockUser(uid: 'g1'));
      final service = FirebaseAuthService(auth: auth, google: _FakeGoogle());
      await expectLater(
          service.signInWithGoogle(), throwsA(isA<AuthCancelled>()));
      expect(service.currentUser, isNull);
    });

    test('a Google picker failure keeps its safe message', () async {
      final auth = MockFirebaseAuth(mockUser: MockUser(uid: 'g1'));
      final service = FirebaseAuthService(
        auth: auth,
        google: _FakeGoogle(error: const AuthException('Google sign-in failed.')),
      );
      await expectLater(
        service.signInWithGoogle(),
        throwsA(isA<AuthException>()
            .having((e) => e.message, 'message', 'Google sign-in failed.')),
      );
    });

    test('sign-out still works when Google sign-out fails', () async {
      final auth = MockFirebaseAuth(
          signedIn: true, mockUser: MockUser(uid: 'u1', email: 'a@b.co'));
      final service =
          FirebaseAuthService(auth: auth, google: _ThrowingSignOutGoogle());
      await service.signOut();
      expect(service.currentUser, isNull);
    });
  });
}

class _ThrowingSignOutGoogle extends _FakeGoogle {
  @override
  Future<void> signOut() async => throw StateError('plugin missing');
}
