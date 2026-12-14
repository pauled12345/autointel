import 'package:flutter/foundation.dart';

import '../models/app_alert.dart';
import '../models/notification_settings.dart';
import '../services/api_service.dart';

/// The driver's alerts (from the server, plus pushes that arrive while the app
/// is open), the unread count for the dashboard bell, and push settings.
class NotificationProvider extends ChangeNotifier {
  NotificationProvider({ApiService? api}) : _api = api ?? ApiService();

  final ApiService _api;
  List<AppAlert> _alerts = [];
  NotificationSettings _settings = const NotificationSettings();
  bool _loading = false;

  List<AppAlert> get alerts => List.unmodifiable(_alerts);

  int get unreadCount => _alerts.where((a) => !a.read).length;

  NotificationSettings get settings => _settings;

  bool get loading => _loading;

  /// Loads alerts and settings. Keeps what it has if the server can't be
  /// reached.
  Future<void> refresh() async {
    _loading = true;
    notifyListeners();
    try {
      final results = await Future.wait([_api.getNotifications(), _api.getNotificationSettings()]);
      _alerts = results[0] as List<AppAlert>;
      _settings = results[1] as NotificationSettings;
    } catch (_) {
      // offline or server asleep; the bell keeps the last known list
    } finally {
      _loading = false;
      notifyListeners();
    }
  }

  /// A push that arrived while the app was open.
  void addFromPush(AppAlert alert) {
    if (_alerts.any((a) => a.id == alert.id)) return;
    _alerts = [alert, ..._alerts];
    notifyListeners();
  }

  Future<void> markRead(String id) async {
    _alerts = _alerts.map((a) => a.id == id ? a.copyWith(read: true) : a).toList();
    notifyListeners();
    try {
      await _api.markNotificationRead(id);
    } catch (_) {
      // best effort; the next refresh shows the server's state
    }
  }

  Future<void> markAllRead() async {
    _alerts = _alerts.map((a) => a.copyWith(read: true)).toList();
    notifyListeners();
    try {
      await _api.markAllNotificationsRead();
    } catch (_) {}
  }

  /// Saves new settings; returns false and keeps the old ones if it fails.
  Future<bool> updateSettings(NotificationSettings next) async {
    final previous = _settings;
    _settings = next;
    notifyListeners();
    try {
      _settings = await _api.saveNotificationSettings(next);
      notifyListeners();
      return true;
    } catch (_) {
      _settings = previous;
      notifyListeners();
      return false;
    }
  }

  /// Signed out: forget this account's alerts.
  void clear() {
    _alerts = [];
    _settings = const NotificationSettings();
    notifyListeners();
  }
}
