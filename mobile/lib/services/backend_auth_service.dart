import 'dart:async';
import 'dart:convert';

import 'package:dio/dio.dart';
import 'package:shared_preferences/shared_preferences.dart';

import '../models/app_user.dart';
import '../models/auth_result.dart';
import 'api_service.dart';
import 'auth_service.dart';

/// Real authentication against the AutoIntel FastAPI backend (email/password
/// with a JWT). Replaces the old Firebase/mock implementations.
class BackendAuthService implements AuthService {
  final ApiService _api = ApiService();

  BackendAuthService() {
    // Token expired, revoked (logout elsewhere, password change) or account
    // deleted: return to sign-in instead of failing every request.
    ApiService.onUnauthorized = () {
      if (_currentUser != null) _signOutLocally();
    };
  }
  final StreamController<AppUser?> _controller =
      StreamController<AppUser?>.broadcast();

  AppUser? _currentUser;

  @override
  AppUser? get currentUser => _currentUser;

  @override
  Stream<AppUser?> get authStateChanges => _controller.stream;

  @override
  Future<void> signInWithEmail(String email, String password) async {
    final result = await _guard(() => _api.login(email, password), 'sign in');
    _setSession(result);
  }

  @override
  Future<void> registerWithEmail(String email, String password) async {
    final result =
        await _guard(() => _api.register(email, password), 'create an account');
    _setSession(result);
  }

  @override
  Future<void> signOut() async {
    // Revoke the token on the server too, so a copy of it (another device, a
    // backup) stops working. Best effort: signing out must work offline.
    if (ApiService.token != null) {
      try {
        await _api.logout();
      } catch (_) {}
    }
    _signOutLocally();
  }

  /// Drops the session without calling the server (the server already
  /// rejected the token).
  void _signOutLocally() {
    _currentUser = null;
    ApiService.token = null;
    _controller.add(null);
    _clearStoredSession();
  }

  /// Restores the last session at startup if its token has not expired, so
  /// the driver isn't signed out every time Android kills the app.
  Future<void> restoreSession() async {
    try {
      final prefs = await SharedPreferences.getInstance();
      final token = prefs.getString(_tokenKey);
      final userJson = prefs.getString(_userKey);
      if (token == null || userJson == null || _isExpired(token)) {
        await _clearStoredSession();
        return;
      }
      ApiService.token = token;
      _currentUser = AppUser.fromJson(jsonDecode(userJson) as Map<String, dynamic>);
      _controller.add(_currentUser);
    } catch (_) {
      // Corrupt or unreadable storage: start signed out rather than crash.
      await _clearStoredSession();
    }
  }

  static const _tokenKey = 'auth.token';
  static const _userKey = 'auth.user';

  /// Reads the JWT `exp` claim. Signature checks stay on the server; this only
  /// avoids restoring a session the server would reject anyway.
  static bool _isExpired(String token) {
    try {
      final parts = token.split('.');
      if (parts.length != 3) return true;
      final payload = jsonDecode(utf8.decode(base64Url.decode(base64Url.normalize(parts[1]))));
      final exp = (payload as Map<String, dynamic>)['exp'];
      if (exp is! num) return true;
      final expiry = DateTime.fromMillisecondsSinceEpoch(exp.toInt() * 1000, isUtc: true);
      return DateTime.now().toUtc().isAfter(expiry.subtract(const Duration(minutes: 5)));
    } catch (_) {
      return true;
    }
  }

  Future<void> _storeSession(String token, AppUser user) async {
    try {
      final prefs = await SharedPreferences.getInstance();
      await prefs.setString(_tokenKey, token);
      await prefs.setString(
        _userKey,
        jsonEncode({'id': user.id, 'email': user.email, 'display_name': user.displayName}),
      );
    } catch (_) {}
  }

  Future<void> _clearStoredSession() async {
    try {
      final prefs = await SharedPreferences.getInstance();
      await prefs.remove(_tokenKey);
      await prefs.remove(_userKey);
    } catch (_) {}
  }

  @override
  Future<String?> getIdToken() async => ApiService.token;

  /// Runs [action], converting transport failures into an [AuthException] with
  /// a message that is safe to show in the UI.
  Future<AuthResult> _guard(
    Future<AuthResult> Function() action,
    String verb,
  ) async {
    try {
      return await action();
    } on DioException catch (e) {
      throw AuthException(_describe(e, verb));
    }
  }

  String _describe(DioException e, String verb) {
    final statusCode = e.response?.statusCode;
    final detail = _detail(e.response?.data);

    if (statusCode != null) {
      if (statusCode == 409) {
        return detail ?? 'An account with this email already exists.';
      }
      if (statusCode == 401) {
        return detail ?? 'Invalid email or password.';
      }
      if (statusCode == 422) {
        return detail ?? 'Please check the details you entered.';
      }
      return detail ?? 'Could not $verb right now. Please try again.';
    }

    switch (e.type) {
      case DioExceptionType.connectionTimeout:
      case DioExceptionType.receiveTimeout:
      case DioExceptionType.sendTimeout:
        return 'The server took too long to respond. Please try again.';
      case DioExceptionType.connectionError:
        return 'Cannot reach the server. Check your connection and that the '
            'API is running, then try again.';
      case DioExceptionType.badCertificate:
        return 'Could not establish a secure connection to the server.';
      case DioExceptionType.cancel:
        return 'Request cancelled.';
      case DioExceptionType.badResponse:
      case DioExceptionType.unknown:
      case DioExceptionType.transformTimeout:
        return 'Cannot reach the server. Check your connection and that the '
            'API is running, then try again.';
    }
  }

  /// FastAPI reports errors as `{"detail": "..."}`; validation failures use a
  /// list of per-field objects.
  String? _detail(dynamic data) {
    if (data is! Map) return null;
    final detail = data['detail'];
    if (detail is String && detail.trim().isNotEmpty) return detail.trim();
    if (detail is List && detail.isNotEmpty) {
      final messages = detail
          .whereType<Map>()
          .map((e) => e['msg'])
          .whereType<String>()
          .map((msg) => msg.replaceFirst(RegExp(r'^Value error,\s*'), ''))
          .toSet()
          .toList();
      if (messages.isNotEmpty) return messages.join('\n');
    }
    return null;
  }

  void _setSession(AuthResult result) {
    ApiService.token = result.accessToken;
    _currentUser = result.user;
    _controller.add(_currentUser);
    _storeSession(result.accessToken, result.user);
  }
}