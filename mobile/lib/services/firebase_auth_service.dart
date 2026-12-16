import 'dart:async';

import 'package:dio/dio.dart';
import 'package:firebase_auth/firebase_auth.dart';

import '../models/app_user.dart';
import 'api_service.dart';
import 'auth_service.dart';
import 'google_id_token_source.dart';

/// Sign-in with Firebase Authentication: email/password (with verification
/// and reset emails) and Google. The API verifies the Firebase ID token on
/// every request, so this class also hands [ApiService] a fresh token.
class FirebaseAuthService implements AuthService {
  FirebaseAuthService(
      {FirebaseAuth? auth, ApiService? api, GoogleIdTokenSource? google})
      : _auth = auth ?? FirebaseAuth.instance,
        _api = api ?? ApiService(),
        _google = google ?? NativeGoogleIdTokenSource() {
    ApiService.tokenProvider = getIdToken;
  }

  final FirebaseAuth _auth;
  final ApiService _api;
  final GoogleIdTokenSource _google;

  @override
  Stream<AppUser?> get authStateChanges =>
      // userChanges also fires when reload() finds the email now verified.
      _auth.userChanges().map(toAppUser).distinct();

  @override
  AppUser? get currentUser => toAppUser(_auth.currentUser);

  static AppUser? toAppUser(User? user) {
    if (user == null) return null;
    final providers = user.providerData.map((p) => p.providerId).toSet();
    final hasPassword = providers.contains('password') || providers.isEmpty;
    return AppUser(
      id: user.uid,
      email: user.email,
      displayName: user.displayName,
      // Google accounts arrive verified; only password accounts need the link.
      emailVerified: user.emailVerified || !hasPassword,
      hasPassword: hasPassword,
    );
  }

  @override
  Future<void> signInWithEmail(String email, String password) => _guard(
        () => _auth.signInWithEmailAndPassword(
            email: email.trim(), password: password),
      );

  @override
  Future<void> registerWithEmail(String email, String password,
          {String? displayName}) =>
      _guard(() async {
        final credential = await _auth.createUserWithEmailAndPassword(
          email: email.trim(),
          password: password,
        );
        final user = credential.user;
        if (user == null) return;
        final name = displayName?.trim();
        if (name != null && name.isNotEmpty) await user.updateDisplayName(name);
        await user.sendEmailVerification();
      });

  @override
  Future<void> signInWithGoogle() => _guard(() async {
        await _auth.signInWithCredential(await _googleCredential());
      });

  /// Native account picker -> Google ID token -> Firebase credential.
  Future<AuthCredential> _googleCredential() async {
    final idToken = await _google.idToken();
    if (idToken == null) throw const AuthCancelled();
    return GoogleAuthProvider.credential(idToken: idToken);
  }

  /// Best effort: a failure here must never block signing out of Firebase.
  Future<void> _forgetGoogleAccount() async {
    try {
      await _google.signOut();
    } catch (_) {}
  }

  @override
  Future<void> sendPasswordReset(String email) => _guard(() async {
        try {
          await _auth.sendPasswordResetEmail(email: email.trim());
        } on FirebaseAuthException catch (e) {
          // Same answer for unknown addresses: don't reveal who has an account.
          if (e.code == 'user-not-found') return;
          rethrow;
        }
      });

  @override
  Future<void> sendEmailVerification() => _guard(() async {
        await _auth.currentUser?.sendEmailVerification();
      });

  @override
  Future<bool> reloadUser() async {
    final user = _auth.currentUser;
    if (user == null) return false;
    await _guard(user.reload);
    final fresh = _auth.currentUser;
    if (fresh?.emailVerified == true) {
      // The old token still says unverified; the API reads the token.
      await fresh!.getIdToken(true);
    }
    return toAppUser(fresh)?.emailVerified ?? false;
  }

  @override
  Future<void> deleteAccount({String? password}) async {
    final user = _auth.currentUser;
    if (user == null) return;
    await _reauthenticate(user, password);
    try {
      await _api.deleteAccount();
    } on DioException catch (e) {
      throw AuthException(ApiService.describeError(
        e,
        fallback: 'Could not delete the account right now. Please try again.',
      ));
    }
    await _auth.signOut();
    await _forgetGoogleAccount();
  }

  /// Firebase only lets an account be deleted after a recent real sign-in;
  /// the API checks the same thing.
  Future<void> _reauthenticate(User user, String? password) => _guard(() async {
        final app = toAppUser(user)!;
        if (app.hasPassword) {
          if (password == null || password.isEmpty) {
            throw const AuthException('Enter your password to continue.');
          }
          await user.reauthenticateWithCredential(
            EmailAuthProvider.credential(
                email: user.email ?? '', password: password),
          );
        } else {
          await user.reauthenticateWithCredential(await _googleCredential());
        }
        await user.getIdToken(true); // carries the new sign-in time
      });

  @override
  Future<void> signOutEverywhere() async {
    try {
      await _api.signOutEverywhere();
    } on DioException catch (e) {
      throw AuthException(ApiService.describeError(
        e,
        fallback: 'Could not sign out other devices. Please try again.',
      ));
    }
    await _auth.signOut();
    await _forgetGoogleAccount();
  }

  @override
  Future<void> signOut() async {
    await _auth.signOut();
    await _forgetGoogleAccount();
  }

  @override
  Future<String?> getIdToken({bool forceRefresh = false}) async {
    final user = _auth.currentUser;
    if (user == null) return null;
    try {
      return await user.getIdToken(forceRefresh);
    } on FirebaseAuthException {
      return null;
    }
  }

  /// Runs [action], turning Firebase errors into messages safe to show.
  Future<T> _guard<T>(Future<T> Function() action) async {
    try {
      return await action();
    } on FirebaseAuthException catch (e) {
      if (_cancelCodes.contains(e.code)) throw const AuthCancelled();
      throw AuthException(describeAuthError(e.code));
    }
  }

  static const _cancelCodes = {
    'canceled',
    'cancelled',
    'web-context-canceled',
    'web-context-cancelled',
    'popup-closed-by-user',
    'user-cancelled',
  };
}

/// Plain-English text for a Firebase Auth error code.
String describeAuthError(String code) {
  switch (code) {
    case 'invalid-email':
      return "That email address doesn't look right.";
    case 'user-disabled':
      return 'This account has been disabled.';
    case 'user-not-found':
    case 'wrong-password':
    case 'invalid-credential':
    case 'INVALID_LOGIN_CREDENTIALS':
      return 'Wrong email or password.';
    case 'email-already-in-use':
      return 'An account with this email already exists. Sign in instead.';
    case 'weak-password':
    case 'password-does-not-meet-requirements':
      return 'Choose a stronger password: at least 8 characters with letters and numbers.';
    case 'too-many-requests':
      return 'Too many attempts. Wait a few minutes and try again.';
    case 'network-request-failed':
      return 'No internet connection. Check your connection and try again.';
    case 'requires-recent-login':
    case 'user-mismatch':
      return 'For your security, please sign in again to continue.';
    case 'account-exists-with-different-credential':
    case 'credential-already-in-use':
      return 'This email already signs in another way. Use your password, or the method you used before.';
    case 'operation-not-allowed':
      return "This sign-in method isn't turned on yet.";
    case 'expired-action-code':
    case 'invalid-action-code':
      return 'That link has expired. Ask for a new one.';
    default:
      return 'Something went wrong. Please try again.';
  }
}
