import '../models/app_user.dart';

/// A user-facing authentication error. The UI shows [message] directly, so it
/// must never contain raw exception text such as "[firebase_auth/...]".
class AuthException implements Exception {
  final String message;

  const AuthException(this.message);

  @override
  String toString() => message;
}

/// The driver closed the Google sign-in sheet. Not an error worth showing.
class AuthCancelled implements Exception {
  const AuthCancelled();
}

/// Authentication backend. The UI depends on this interface rather than on a
/// specific provider. The production implementation is [FirebaseAuthService].
abstract class AuthService {
  /// Emits on sign-in, sign-out and when the account changes (e.g. the email
  /// gets verified). Never emits the same user twice in a row.
  Stream<AppUser?> get authStateChanges;

  AppUser? get currentUser;

  Future<void> signInWithEmail(String email, String password);

  /// Creates the account and sends the verification email.
  Future<void> registerWithEmail(String email, String password, {String? displayName});

  Future<void> signInWithGoogle();

  /// Sends a reset link. Completes normally even when no account uses
  /// [email], so the app can't be used to find out who has an account.
  Future<void> sendPasswordReset(String email);

  Future<void> sendEmailVerification();

  /// Re-reads the account from Firebase; returns whether the email is now
  /// verified.
  Future<bool> reloadUser();

  /// Permanently deletes the account and all its data. Asks Firebase to
  /// confirm who the driver is first ([password] for password accounts).
  Future<void> deleteAccount({String? password});

  /// Signs out on every device, then on this one.
  Future<void> signOutEverywhere();

  Future<void> signOut();

  /// A fresh Firebase ID token for the API, or null when signed out.
  Future<String?> getIdToken({bool forceRefresh = false});
}
