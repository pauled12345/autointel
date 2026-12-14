import 'dart:async';

import 'package:firebase_messaging/firebase_messaging.dart';
import 'package:flutter/foundation.dart';

import '../models/app_alert.dart';
import 'api_service.dart';

/// Push notifications through Firebase Cloud Messaging.
///
/// [enable] runs after a verified sign-in: it asks for permission (Android 13+
/// shows a prompt), saves this phone's token on the server and keeps it fresh.
/// [disable] runs before sign-out, so a shared phone stops getting the
/// previous driver's alerts.
class PushService {
  PushService({FirebaseMessaging? messaging, ApiService? api})
      : _messagingOverride = messaging,
        _api = api ?? ApiService();

  final FirebaseMessaging? _messagingOverride;
  final ApiService _api;
  StreamSubscription<String>? _refreshSub;
  StreamSubscription<RemoteMessage>? _messageSub;
  String? _token;

  FirebaseMessaging get _messaging => _messagingOverride ?? FirebaseMessaging.instance;

  /// Alerts that arrive while the app is open (in the background, Android
  /// shows them in the system tray by itself).
  final _alerts = StreamController<AppAlert>.broadcast();
  Stream<AppAlert> get foregroundAlerts => _alerts.stream;

  Future<void> enable() async {
    try {
      final permission = await _messaging.requestPermission();
      if (permission.authorizationStatus == AuthorizationStatus.denied) return;
      final token = await _messaging.getToken();
      if (token != null) await _register(token);
      _refreshSub ??= _messaging.onTokenRefresh.listen(_register);
      _messageSub ??= FirebaseMessaging.onMessage.listen((message) {
        final alert = alertFromMessage(message);
        if (alert != null) _alerts.add(alert);
      });
    } catch (e) {
      // No Play services, no network: the app works without pushes.
      debugPrint('Push setup failed: $e');
    }
  }

  Future<void> disable() async {
    await _refreshSub?.cancel();
    _refreshSub = null;
    final token = _token;
    _token = null;
    try {
      if (token != null) await _api.unregisterDevice(token);
    } catch (_) {
      // The server also drops tokens FCM reports as gone.
    }
    try {
      await _messaging.deleteToken(); // this install gets a new token next time
    } catch (_) {}
  }

  Future<void> _register(String token) async {
    _token = token;
    try {
      await _api.registerDevice(token, platform: defaultTargetPlatform == TargetPlatform.iOS ? 'ios' : 'android');
    } catch (e) {
      debugPrint('Could not save push token: $e');
    }
  }

  /// Turns an FCM message from the AutoIntel server into an alert.
  static AppAlert? alertFromMessage(RemoteMessage message) {
    final data = message.data;
    final notification = message.notification;
    final id = data['id']?.toString();
    if (id == null || id.isEmpty) return null;
    return AppAlert(
      id: id,
      title: notification?.title ?? 'AutoIntel',
      message: notification?.body ?? '',
      severity: data['severity']?.toString() ?? 'medium',
      kind: data['kind']?.toString() ?? 'fault',
      timestamp: message.sentTime ?? DateTime.now(),
    );
  }
}
