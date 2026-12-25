import 'package:dio/dio.dart';

import '../models/app_alert.dart';
import '../models/chat_conversation.dart';
import '../models/fault_code.dart';
import '../models/fuel_log.dart';
import '../models/maintenance_log.dart';
import '../models/notification_settings.dart';
import '../models/vehicle.dart';

/// Backend connection settings.
class ApiConfig {
  /// The AutoIntel FastAPI base URL.
  ///
  /// Set at build time with the `--dart-define` flag:
  ///
  ///   flutter build apk --dart-define=API_BASE_URL=https://<service>.onrender.com
  ///
  /// When not set, falls back to the local-network address used for local dev.
  static const String baseUrl = String.fromEnvironment(
    'API_BASE_URL',
    // 127.0.0.1 works on a phone via `adb reverse tcp:8000 tcp:8000`; release
    // builds pass --dart-define=API_BASE_URL=https://... (see network_security_config).
    defaultValue: 'http://127.0.0.1:8000',
  );
}

/// Supplies the Firebase ID token for a request; `forceRefresh` asks
/// Firebase for a new one (used once after the API answers 401).
typedef TokenProvider = Future<String?> Function({bool forceRefresh});

/// Thin wrapper around Dio for the AutoIntel FastAPI backend.
class ApiService {
  /// Where requests get their sign-in token. Set by the auth service at
  /// startup; static so every ApiService instance stays in sync.
  static TokenProvider? tokenProvider;

  final Dio _dio;

  ApiService({String baseUrl = ApiConfig.baseUrl, Dio? dio})
    : _dio =
          dio ??
          Dio(
            BaseOptions(
              baseUrl: baseUrl,
              // Render's free tier sleeps after 15 min idle and takes 30-60 s to
              // wake; an AI diagnosis can take ~10 s. Shorter limits made the
              // first request of the day fail. The server stops retrying the
              // AI after 60 s, so wake-up plus a slow answer fits in 120 s.
              connectTimeout: const Duration(seconds: 30),
              receiveTimeout: const Duration(seconds: 120),
            ),
          ) {
    _dio.interceptors.add(
      InterceptorsWrapper(
        onRequest: (options, handler) async {
          // A retry already carries the refreshed token; keep it.
          if (options.extra['retried'] == true) return handler.next(options);
          final token = await tokenProvider?.call(forceRefresh: false);
          if (token != null) options.headers['Authorization'] = 'Bearer $token';
          handler.next(options);
        },
        onError: (error, handler) async {
          // Firebase tokens last an hour; if the API says ours is stale, get a
          // fresh one and try once more before giving up.
          final request = error.requestOptions;
          if (error.response?.statusCode != 401 ||
              request.extra['retried'] == true ||
              tokenProvider == null) {
            return handler.next(error);
          }
          final token = await tokenProvider!(forceRefresh: true);
          if (token == null) return handler.next(error);
          request.extra['retried'] = true;
          request.headers['Authorization'] = 'Bearer $token';
          try {
            handler.resolve(await _dio.fetch(request));
          } on DioException catch (retryError) {
            handler.next(retryError);
          }
        },
      ),
    );
  }

  /// A message safe to show for an API failure: the server's own `detail`
  /// when it sent one, otherwise a plain description of what went wrong.
  static String describeError(DioException e, {required String fallback}) {
    final data = e.response?.data;
    if (data is Map &&
        data['detail'] is String &&
        (data['detail'] as String).trim().isNotEmpty) {
      return (data['detail'] as String).trim();
    }
    switch (e.type) {
      case DioExceptionType.connectionTimeout:
      case DioExceptionType.receiveTimeout:
      case DioExceptionType.sendTimeout:
        return 'The server took too long to respond. Please try again.';
      case DioExceptionType.connectionError:
        return 'Cannot reach the server. Check your connection and try again.';
      default:
        return fallback;
    }
  }

  /// The signed-in driver's profile; the first call after sign-up creates it.
  Future<Map<String, dynamic>> getMe() async {
    final response = await _dio.get('/auth/me');
    return response.data as Map<String, dynamic>;
  }

  /// Ends the account's sessions on every device.
  Future<void> signOutEverywhere() async {
    await _dio.post('/auth/sign-out-everywhere');
  }

  Future<List<Vehicle>> getVehicles() async {
    final response = await _dio.get('/vehicles/');
    return (response.data as List)
        .map((e) => Vehicle.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  Future<Vehicle> createVehicle(Vehicle vehicle) async {
    final response = await _dio.post('/vehicles/', data: vehicle.toJson());
    return Vehicle.fromJson(response.data as Map<String, dynamic>);
  }

  /// Deletes the car and everything logged for it.
  Future<void> deleteVehicle(String id) async {
    await _dio.delete('/vehicles/$id');
  }

  Future<MaintenanceLog> createMaintenance(
    String vehicleId,
    MaintenanceLog log,
  ) async {
    final response = await _dio.post(
      '/maintenance/',
      data: {'vehicle_id': vehicleId, ...log.toJson()},
    );
    return MaintenanceLog.fromJson(response.data as Map<String, dynamic>);
  }

  Future<FuelLog> createFuel(String vehicleId, FuelLog log) async {
    final response = await _dio.post(
      '/fuel/',
      data: {'vehicle_id': vehicleId, ...log.toJson()},
    );
    return FuelLog.fromJson(response.data as Map<String, dynamic>);
  }

  Future<List<MaintenanceLog>> getMaintenance(String vehicleId) async {
    final response = await _dio.get('/maintenance/vehicle/$vehicleId');
    return (response.data as List)
        .map((e) => MaintenanceLog.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  Future<List<FuelLog>> getFuel(String vehicleId) async {
    final response = await _dio.get('/fuel/vehicle/$vehicleId');
    return (response.data as List)
        .map((e) => FuelLog.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  Future<String> startDiagnosticsSession(String vehicleId) async {
    final response = await _dio.post(
      '/diagnostics/sessions',
      data: {'vehicle_id': vehicleId},
    );
    return (response.data as Map<String, dynamic>)['id'] as String;
  }

  Future<FaultCode> reportFaultCode(String sessionId, String code) async {
    final response = await _dio.post(
      '/diagnostics/fault-codes',
      data: {'session_id': sessionId, 'code': code},
    );
    return FaultCode.fromJson(response.data as Map<String, dynamic>);
  }

  Future<void> reportSensorReading(
    String sessionId,
    String pid,
    double value,
    String unit,
  ) async {
    await _dio.post(
      '/diagnostics/sensor-readings',
      data: {
        'session_id': sessionId,
        'pid': pid,
        'value': value,
        'unit': unit,
        'recorded_at': DateTime.now().toUtc().toIso8601String(),
      },
    );
  }

  Future<void> endDiagnosticsSession(String sessionId) async {
    await _dio.post('/diagnostics/sessions/$sessionId/end');
  }

  /// The most messages one chat request carries. The server takes up to 100
  /// and only reads the last few, so a long conversation keeps working.
  static const chatHistoryLimit = 40;

  /// The server's limit for one message's length.
  static const chatMessageChars = 4000;

  /// The newest [chatHistoryLimit] messages, each cut to [chatMessageChars]
  /// (a long AI reply would otherwise be refused on the next turn).
  static List<Map<String, String>> chatWindow(
    List<Map<String, String>> messages,
  ) {
    final recent = messages.length > chatHistoryLimit
        ? messages.sublist(messages.length - chatHistoryLimit)
        : messages;
    return [
      for (final m in recent)
        {
          'role': m['role'] ?? 'user',
          'content': (m['content'] ?? '').length > chatMessageChars
              ? m['content']!.substring(0, chatMessageChars)
              : m['content'] ?? '',
        },
    ];
  }

  /// Sends the conversation and returns the answer. The server saves the
  /// exchange in [conversationId], or in a new conversation when it's null.
  Future<ChatReply> chat(
    List<Map<String, String>> messages, {
    String? conversationId,
  }) async {
    try {
      final response = await _dio.post(
        '/chat/',
        data: {
          'messages': chatWindow(messages),
          'save': true,
          'conversation_id': ?conversationId,
        },
      );
      final data = response.data as Map<String, dynamic>;
      return ChatReply(
        data['reply'] as String,
        conversationId: data['conversation_id'] as String? ?? conversationId,
      );
    } on DioException catch (e) {
      if (e.response?.statusCode == 402) throw const ProRequiredException();
      if (e.response?.statusCode == 429) {
        throw ChatLimitException(
          describeError(
            e,
            fallback:
                "You've reached the AI chat limit for now. Please try again later.",
          ),
        );
      }
      rethrow;
    }
  }

  // ------------------------------------------------------------- chat history

  /// Saved conversations, most recent first.
  Future<List<ChatConversationSummary>> listConversations() async {
    final response = await _dio.get('/chat/conversations');
    return [
      for (final c in response.data as List)
        ChatConversationSummary.fromJson(c as Map<String, dynamic>),
    ];
  }

  Future<SavedConversation> getConversation(String id) async {
    final response = await _dio.get('/chat/conversations/$id');
    return SavedConversation.fromJson(response.data as Map<String, dynamic>);
  }

  Future<void> deleteConversation(String id) async {
    await _dio.delete('/chat/conversations/$id');
  }

  // ------------------------------------------------------------ notifications

  Future<List<AppAlert>> getNotifications() async {
    final response = await _dio.get('/notifications/');
    return (response.data as List)
        .map((e) => AppAlert.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  Future<void> markNotificationRead(String id) async {
    await _dio.post('/notifications/$id/read');
  }

  Future<void> markAllNotificationsRead() async {
    await _dio.post('/notifications/read-all');
  }

  /// Saves this phone's push token so the server can reach it.
  Future<void> registerDevice(
    String token, {
    String platform = 'android',
  }) async {
    await _dio.post(
      '/notifications/devices',
      data: {'token': token, 'platform': platform},
    );
  }

  Future<void> unregisterDevice(String token) async {
    await _dio.delete('/notifications/devices/${Uri.encodeComponent(token)}');
  }

  Future<NotificationSettings> getNotificationSettings() async {
    final response = await _dio.get('/notifications/settings');
    return NotificationSettings.fromJson(response.data as Map<String, dynamic>);
  }

  Future<NotificationSettings> saveNotificationSettings(
    NotificationSettings settings,
  ) async {
    final response = await _dio.put(
      '/notifications/settings',
      data: settings.toJson(),
    );
    return NotificationSettings.fromJson(response.data as Map<String, dynamic>);
  }

  /// Permanently deletes the signed-in account and its Firebase login. The
  /// API requires a sign-in from the last few minutes.
  Future<void> deleteAccount() async {
    await _dio.delete('/auth/me');
  }

  /// `{"plan": "free"|"pro", "expires_at": ..., "reason": ...}`
  Future<Map<String, dynamic>> getPlan() async {
    final response = await _dio.get('/billing/plan');
    return response.data as Map<String, dynamic>;
  }

  /// Sends a Google Play purchase to the server, which verifies it with Google
  /// before granting Pro. Returns the resulting plan.
  Future<Map<String, dynamic>> verifyPlayPurchase(
    String productId,
    String purchaseToken,
  ) async {
    final response = await _dio.post(
      '/billing/play/verify',
      data: {'product_id': productId, 'purchase_token': purchaseToken},
    );
    return response.data as Map<String, dynamic>;
  }
}

/// The server answered 429: today's chat allowance is used up, or messages
/// came too fast. [message] is the server's own explanation.
class ChatLimitException implements Exception {
  final String message;

  const ChatLimitException(this.message);

  @override
  String toString() => message;
}

/// The server answered 402: the feature needs AutoIntel Pro.
class ProRequiredException implements Exception {
  const ProRequiredException();
}
