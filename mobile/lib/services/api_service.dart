import 'package:dio/dio.dart';

import '../models/auth_result.dart';
import '../models/fault_code.dart';
import '../models/fuel_log.dart';
import '../models/maintenance_log.dart';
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

/// Thin wrapper around Dio for the AutoIntel FastAPI backend.
class ApiService {
  /// Shared JWT attached to every request once the user signs in. Kept static
  /// so all ApiService instances (repository, auth, screens) stay in sync.
  static String? token;

  /// Called when the server rejects our token (expired, revoked by a logout
  /// elsewhere or a password change, account deleted). The auth service
  /// registers this to drop back to the sign-in screen.
  static void Function()? onUnauthorized;

  final Dio _dio;

  ApiService({String baseUrl = ApiConfig.baseUrl})
      : _dio = Dio(BaseOptions(
          baseUrl: baseUrl,
          // Render's free tier sleeps after 15 min idle and takes 30-60 s to
          // wake; an AI diagnosis can take ~10 s. Shorter limits made the
          // first request of the day fail.
          connectTimeout: const Duration(seconds: 30),
          receiveTimeout: const Duration(seconds: 75),
        )) {
    _dio.interceptors.add(InterceptorsWrapper(
      onRequest: (options, handler) {
        final t = token;
        if (t != null) options.headers['Authorization'] = 'Bearer $t';
        handler.next(options);
      },
      onError: (error, handler) {
        final path = error.requestOptions.path;
        final sentToken = error.requestOptions.headers.containsKey('Authorization');
        if (error.response?.statusCode == 401 && sentToken && !path.startsWith('/auth/login') &&
            !path.startsWith('/auth/register') && !path.startsWith('/auth/logout')) {
          onUnauthorized?.call();
        }
        handler.next(error);
      },
    ));
  }

  /// Retries an idempotent request on network errors, timeouts and 502-504
  /// (Render waking up). Only use it for calls the backend de-duplicates.
  static Future<T> retrying<T>(Future<T> Function() call, {int attempts = 3}) async {
    for (var attempt = 1;; attempt++) {
      try {
        return await call();
      } on DioException catch (e) {
        final status = e.response?.statusCode;
        final transient = status == null || status == 502 || status == 503 || status == 504;
        if (!transient || attempt >= attempts) rethrow;
        await Future.delayed(Duration(seconds: attempt * 2));
      }
    }
  }

  /// Signs out everywhere: every token for this account stops working.
  Future<void> logout() async {
    await _dio.post('/auth/logout');
  }

  Future<AuthResult> register(String email, String password, {String? displayName}) async {
    final response = await _dio.post('/auth/register', data: {
      'email': email,
      'password': password,
      if (displayName != null) 'display_name': displayName,
    });
    return AuthResult.fromJson(response.data as Map<String, dynamic>);
  }

  Future<AuthResult> login(String email, String password) async {
    final response = await _dio.post('/auth/login', data: {
      'email': email,
      'password': password,
    });
    return AuthResult.fromJson(response.data as Map<String, dynamic>);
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

  Future<MaintenanceLog> createMaintenance(
      String vehicleId, MaintenanceLog log) async {
    final response = await _dio.post('/maintenance/', data: {
      'vehicle_id': vehicleId,
      ...log.toJson(),
    });
    return MaintenanceLog.fromJson(response.data as Map<String, dynamic>);
  }

  Future<FuelLog> createFuel(String vehicleId, FuelLog log) async {
    final response = await _dio.post('/fuel/', data: {
      'vehicle_id': vehicleId,
      ...log.toJson(),
    });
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

  /// [clientId] makes a retried start return the same session.
  Future<String> startDiagnosticsSession(String vehicleId, {String? clientId}) async {
    final response = await retrying(() => _dio.post(
          '/diagnostics/sessions',
          data: {'vehicle_id': vehicleId, if (clientId != null) 'client_id': clientId},
        ));
    return (response.data as Map<String, dynamic>)['id'] as String;
  }

  /// Safe to retry: the backend returns the stored record for a code it has
  /// already seen in this session.
  Future<FaultCode> reportFaultCode(String sessionId, String code) async {
    final response = await retrying(() => _dio.post(
          '/diagnostics/fault-codes',
          data: {'session_id': sessionId, 'code': code},
        ));
    return FaultCode.fromJson(response.data as Map<String, dynamic>);
  }

  /// Up to 500 readings; each carries a client_id so a retry never duplicates.
  Future<void> reportSensorReadings(String sessionId, List<Map<String, dynamic>> readings) async {
    await _dio.post(
      '/diagnostics/sensor-readings/batch',
      data: {'session_id': sessionId, 'readings': readings},
    );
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

  Future<String> chat(List<Map<String, String>> messages) async {
    try {
      final response = await _dio.post('/chat/', data: {'messages': messages});
      return (response.data as Map<String, dynamic>)['reply'] as String;
    } on DioException catch (e) {
      if (e.response?.statusCode == 402) throw const ProRequiredException();
      rethrow;
    }
  }

  /// Permanently deletes the signed-in account (password re-checked server-side).
  Future<void> deleteAccount(String password) async {
    await _dio.delete('/auth/me', data: {'password': password});
  }

  /// `{"plan": "free"|"pro", "expires_at": ..., "reason": ...}`
  Future<Map<String, dynamic>> getPlan() async {
    final response = await _dio.get('/billing/plan');
    return response.data as Map<String, dynamic>;
  }

  /// Sends a Google Play purchase to the server, which verifies it with Google
  /// before granting Pro. Returns the resulting plan.
  Future<Map<String, dynamic>> verifyPlayPurchase(String productId, String purchaseToken) async {
    final response = await _dio.post('/billing/play/verify', data: {
      'product_id': productId,
      'purchase_token': purchaseToken,
    });
    return response.data as Map<String, dynamic>;
  }
}

/// The server answered 402: the feature needs AutoIntel Pro.
class ProRequiredException implements Exception {
  const ProRequiredException();
}
