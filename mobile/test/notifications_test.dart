import 'dart:convert';
import 'dart:typed_data';

import 'package:autointel/models/app_alert.dart';
import 'package:autointel/models/notification_settings.dart';
import 'package:autointel/providers/notification_provider.dart';
import 'package:autointel/services/api_service.dart';
import 'package:autointel/services/push_service.dart';
import 'package:dio/dio.dart';
import 'package:firebase_messaging/firebase_messaging.dart' hide NotificationSettings;
import 'package:flutter_test/flutter_test.dart';

/// A tiny in-memory stand-in for the /notifications API.
class _FakeServer implements HttpClientAdapter {
  final requests = <String>[];
  bool down = false;
  Map<String, dynamic> settings = {'maintenance_reminders': true, 'critical_alerts': true, 'fuel_tips': false};
  List<Map<String, dynamic>> inbox = [
    {
      'id': 'n1',
      'kind': 'fault',
      'title': 'Serious fault found',
      'body': 'P0301 on 2012 Toyota Vitz.',
      'severity': 'high',
      'created_at': '2026-12-14T05:00:00Z',
      'read': false,
    },
    {
      'id': 'n2',
      'kind': 'maintenance',
      'title': 'Oil and filter change due',
      'body': 'It was due on 01 Dec 2026.',
      'severity': 'medium',
      'created_at': '2026-12-13T05:00:00Z',
      'read': true,
    },
  ];

  @override
  Future<ResponseBody> fetch(
      RequestOptions options, Stream<Uint8List>? requestStream, Future<void>? cancelFuture) async {
    requests.add('${options.method} ${options.path}');
    if (down) throw DioException.connectionError(requestOptions: options, reason: 'down');
    Object? body;
    if (options.path == '/notifications/' && options.method == 'GET') body = inbox;
    if (options.path == '/notifications/settings') {
      if (options.method == 'PUT') settings = Map<String, dynamic>.from(options.data as Map);
      body = settings;
    }
    if (body == null) return ResponseBody.fromString('', 204);
    return ResponseBody.fromString(jsonEncode(body), 200, headers: {
      Headers.contentTypeHeader: [Headers.jsonContentType],
    });
  }

  @override
  void close({bool force = false}) {}
}

void main() {
  late _FakeServer server;
  late NotificationProvider provider;

  setUp(() {
    server = _FakeServer();
    final api = ApiService(dio: Dio(BaseOptions(baseUrl: 'http://test'))..httpClientAdapter = server);
    provider = NotificationProvider(api: api);
  });

  group('NotificationProvider', () {
    test('loads the inbox and settings', () async {
      await provider.refresh();
      expect(provider.alerts.map((a) => a.id), ['n1', 'n2']);
      expect(provider.unreadCount, 1);
      expect(provider.alerts.first.message, 'P0301 on 2012 Toyota Vitz.');
      expect(provider.settings, const NotificationSettings());
    });

    test('keeps the last list when offline', () async {
      await provider.refresh();
      server.down = true;
      await provider.refresh();
      expect(provider.alerts, hasLength(2));
      expect(provider.loading, isFalse);
    });

    test('mark read updates at once and tells the server', () async {
      await provider.refresh();
      await provider.markRead('n1');
      expect(provider.unreadCount, 0);
      expect(server.requests, contains('POST /notifications/n1/read'));
    });

    test('mark all read', () async {
      await provider.refresh();
      await provider.markAllRead();
      expect(provider.unreadCount, 0);
      expect(server.requests, contains('POST /notifications/read-all'));
    });

    test('a push while open is added once', () async {
      await provider.refresh();
      final alert = AppAlert(
        id: 'n3',
        title: 'Stop and check your car',
        message: 'P0302',
        severity: 'critical',
        kind: 'fault',
        timestamp: DateTime(2026, 12, 14),
      );
      provider.addFromPush(alert);
      provider.addFromPush(alert);
      expect(provider.alerts.first.id, 'n3');
      expect(provider.unreadCount, 2);
    });

    test('settings save to the server', () async {
      final ok = await provider.updateSettings(const NotificationSettings(criticalAlerts: false));
      expect(ok, isTrue);
      expect(server.settings['critical_alerts'], isFalse);
      expect(provider.settings.criticalAlerts, isFalse);
    });

    test('a failed save puts the old settings back', () async {
      server.down = true;
      final ok = await provider.updateSettings(const NotificationSettings(fuelTips: true));
      expect(ok, isFalse);
      expect(provider.settings.fuelTips, isFalse);
    });

    test('clear forgets the account', () async {
      await provider.refresh();
      provider.clear();
      expect(provider.alerts, isEmpty);
    });
  });

  group('PushService.alertFromMessage', () {
    test('maps an AutoIntel push', () {
      final alert = PushService.alertFromMessage(RemoteMessage(
        data: const {'id': 'n9', 'kind': 'maintenance', 'severity': 'medium'},
        notification: const RemoteNotification(title: 'Tire rotation due', body: 'It was due on 01 Dec.'),
        sentTime: DateTime(2026, 12, 14),
      ));
      expect(alert, isNotNull);
      expect(alert!.id, 'n9');
      expect(alert.kind, 'maintenance');
      expect(alert.title, 'Tire rotation due');
      expect(alert.read, isFalse);
    });

    test('ignores messages without an id', () {
      expect(PushService.alertFromMessage(const RemoteMessage(data: {})), isNull);
    });
  });

  test('AppAlert.fromJson reads the server shape', () {
    final a = AppAlert.fromJson(const {
      'id': 'x',
      'kind': 'fault',
      'title': 't',
      'body': 'b',
      'severity': 'high',
      'created_at': '2026-12-14T05:00:00Z',
      'read': true,
    });
    expect(a.message, 'b');
    expect(a.read, isTrue);
    expect(a.timestamp.toUtc(), DateTime.utc(2026, 12, 14, 5));
  });
}
