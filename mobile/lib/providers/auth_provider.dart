import 'dart:async';

import 'package:flutter/foundation.dart';

import '../models/app_user.dart';
import '../services/auth_service.dart';

/// Sign-in state for the UI: who is signed in, whether their email still
/// needs verifying, and the last error or notice to show.
class AuthProvider extends ChangeNotifier {
  final AuthService _authService;
  late final StreamSubscription<AppUser?> _subscription;
  AppUser? _user;
  String? _error;
  String? _notice;
  bool _busy = false;

  /// Runs before signing out while the account can still reach the API,
  /// e.g. to stop push notifications to this phone. Errors are ignored.
  final Future<void> Function()? beforeSignOut;

  AuthProvider(this._authService, {this.beforeSignOut}) : _user = _authService.currentUser {
    // A restored session may already exist before this provider does, hence
    // the initial value above.
    _subscription = _authService.authStateChanges.listen((user) {
      _user = user;
      notifyListeners();
    });
  }

  bool get isSignedIn => _user != null;

  /// Signed in with a password account whose email isn't verified yet.
  bool get needsEmailVerification => _user != null && !_user!.emailVerified;

  AppUser? get user => _user;
  String? get error => _error;

  /// A success message to show once, e.g. "Reset link sent".
  String? get notice => _notice;
  bool get busy => _busy;

  void clearMessages() {
    if (_error == null && _notice == null) return;
    _error = null;
    _notice = null;
    notifyListeners();
  }

  Future<bool> signIn(String email, String password) =>
      _run(() => _authService.signInWithEmail(email, password));

  Future<bool> register(String email, String password, {String? displayName}) =>
      _run(() => _authService.registerWithEmail(email, password,
          displayName: displayName));

  Future<bool> signInWithGoogle() => _run(_authService.signInWithGoogle);

  Future<bool> sendPasswordReset(String email) => _run(
        () => _authService.sendPasswordReset(email),
        notice:
            'If an account uses $email, a reset link is on its way. Check your inbox and spam.',
      );

  Future<bool> resendVerification() => _run(
        _authService.sendEmailVerification,
        notice: 'Verification email sent. Check your inbox and spam.',
      );

  /// Checks whether the driver has clicked the link yet.
  Future<bool> checkVerified() => _run(() async {
        final verified = await _authService.reloadUser();
        if (!verified) {
          throw const AuthException(
              'Not verified yet. Click the link in the email, then try again.');
        }
      });

  Future<bool> deleteAccount({String? password}) =>
      _run(() => _authService.deleteAccount(password: password));

  Future<bool> signOutEverywhere() => _run(_authService.signOutEverywhere);

  Future<void> signOut() async {
    _error = null;
    _notice = null;
    try {
      await beforeSignOut?.call();
    } catch (_) {}
    await _authService.signOut();
  }

  /// Runs [action]; returns true when it succeeded.
  Future<bool> _run(Future<void> Function() action, {String? notice}) async {
    _busy = true;
    _error = null;
    _notice = null;
    notifyListeners();
    var ok = false;
    try {
      await action();
      _notice = notice;
      ok = true;
    } on AuthCancelled {
      // The driver closed the sign-in sheet; nothing to report.
    } on AuthException catch (e) {
      _error = e.message;
    } catch (_) {
      _error = 'Something went wrong. Please try again.';
    } finally {
      _busy = false;
      notifyListeners();
    }
    return ok;
  }

  @override
  void dispose() {
    _subscription.cancel();
    super.dispose();
  }
}
