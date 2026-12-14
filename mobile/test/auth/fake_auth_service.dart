import 'dart:async';

import 'package:autointel/models/app_user.dart';
import 'package:autointel/services/auth_service.dart';

/// In-memory [AuthService] for provider and widget tests.
class FakeAuthService implements AuthService {
  final _controller = StreamController<AppUser?>.broadcast();
  AppUser? _user;

  /// Set to make the next call fail with this error.
  Object? nextError;
  bool verifyOnReload = false;
  final calls = <String>[];

  FakeAuthService({AppUser? user}) : _user = user;

  void emit(AppUser? user) {
    _user = user;
    _controller.add(user);
  }

  Future<void> _call(String name, [void Function()? effect]) async {
    calls.add(name);
    final error = nextError;
    if (error != null) {
      nextError = null;
      throw error;
    }
    effect?.call();
  }

  @override
  Stream<AppUser?> get authStateChanges => _controller.stream;

  @override
  AppUser? get currentUser => _user;

  @override
  Future<void> signInWithEmail(String email, String password) =>
      _call('signIn:$email', () => emit(AppUser(id: 'u1', email: email)));

  @override
  Future<void> registerWithEmail(String email, String password, {String? displayName}) =>
      _call('register:$email',
          () => emit(AppUser(id: 'u1', email: email, emailVerified: false)));

  @override
  Future<void> signInWithGoogle() => _call(
      'google', () => emit(const AppUser(id: 'g1', email: 'g@example.com', hasPassword: false)));

  @override
  Future<void> sendPasswordReset(String email) => _call('reset:$email');

  @override
  Future<void> sendEmailVerification() => _call('resend');

  @override
  Future<bool> reloadUser() async {
    await _call('reload');
    if (verifyOnReload && _user != null) {
      emit(AppUser(id: _user!.id, email: _user!.email));
    }
    return _user?.emailVerified ?? false;
  }

  @override
  Future<void> deleteAccount({String? password}) =>
      _call('delete:${password ?? '-'}', () => emit(null));

  @override
  Future<void> signOutEverywhere() => _call('everywhere', () => emit(null));

  @override
  Future<void> signOut() => _call('signOut', () => emit(null));

  @override
  Future<String?> getIdToken({bool forceRefresh = false}) async => _user == null ? null : 'token';

  Future<void> close() => _controller.close();
}
