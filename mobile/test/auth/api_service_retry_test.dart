import 'dart:convert';
import 'dart:typed_data';

import 'package:autointel/services/api_service.dart';
import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';

/// Answers 401 to any token in [rejected], 200 otherwise, and records the
/// Authorization header of each request.
class _Adapter implements HttpClientAdapter {
  final Set<String> rejected;
  final seen = <String?>[];

  _Adapter(this.rejected);

  @override
  Future<ResponseBody> fetch(
      RequestOptions options, Stream<Uint8List>? requestStream, Future<void>? cancelFuture) async {
    final header = options.headers['Authorization'] as String?;
    seen.add(header);
    final token = header?.replaceFirst('Bearer ', '');
    final ok = token != null && !rejected.contains(token);
    return ResponseBody.fromString(
      jsonEncode(ok ? {'id': 'u1'} : {'detail': 'Your session has expired. Please sign in again.'}),
      ok ? 200 : 401,
      headers: {
        Headers.contentTypeHeader: [Headers.jsonContentType],
      },
    );
  }

  @override
  void close({bool force = false}) {}
}

ApiService _api(_Adapter adapter) {
  final dio = Dio(BaseOptions(baseUrl: 'http://test'))..httpClientAdapter = adapter;
  return ApiService(dio: dio);
}

void main() {
  tearDown(() => ApiService.tokenProvider = null);

  group('ApiService auth', () {
    test('sends the Firebase token as a bearer header', () async {
      ApiService.tokenProvider = ({bool forceRefresh = false}) async => 'fresh';
      final adapter = _Adapter({});
      expect(await _api(adapter).getMe(), {'id': 'u1'});
      expect(adapter.seen, ['Bearer fresh']);
    });

    test('retries once with a refreshed token after a 401', () async {
      final refreshes = <bool>[];
      ApiService.tokenProvider = ({bool forceRefresh = false}) async {
        refreshes.add(forceRefresh);
        return forceRefresh ? 'fresh' : 'stale';
      };
      final adapter = _Adapter({'stale'});
      expect(await _api(adapter).getMe(), {'id': 'u1'});
      expect(adapter.seen, ['Bearer stale', 'Bearer fresh']);
      expect(refreshes, [false, true]);
    });

    test('gives up after one retry', () async {
      ApiService.tokenProvider = ({bool forceRefresh = false}) async => 'revoked';
      final adapter = _Adapter({'revoked'});
      await expectLater(
        _api(adapter).getMe(),
        throwsA(isA<DioException>().having((e) => e.response?.statusCode, 'status', 401)),
      );
      expect(adapter.seen, hasLength(2));
    });

    test('signed out: no header and no retry', () async {
      ApiService.tokenProvider = ({bool forceRefresh = false}) async => null;
      final adapter = _Adapter({});
      await expectLater(_api(adapter).getMe(), throwsA(isA<DioException>()));
      expect(adapter.seen, [null]);
    });

    test('describeError prefers the server detail', () {
      final e = DioException(
        requestOptions: RequestOptions(),
        response: Response(
          requestOptions: RequestOptions(),
          statusCode: 403,
          data: {'detail': 'Verify your email address to continue.'},
        ),
      );
      expect(ApiService.describeError(e, fallback: 'x'), 'Verify your email address to continue.');
      expect(
        ApiService.describeError(
          DioException(requestOptions: RequestOptions(), type: DioExceptionType.connectionError),
          fallback: 'x',
        ),
        contains('Cannot reach the server'),
      );
    });
  });
}
