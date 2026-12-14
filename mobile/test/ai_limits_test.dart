import 'dart:convert';
import 'dart:typed_data';

import 'package:autointel/models/ai_diagnosis.dart';
import 'package:autointel/services/api_service.dart';
import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';

class _StatusAdapter implements HttpClientAdapter {
  _StatusAdapter(this.status, this.body);

  final int status;
  final Map<String, dynamic> body;

  @override
  Future<ResponseBody> fetch(
          RequestOptions options, Stream<Uint8List>? requestStream, Future<void>? cancelFuture) async =>
      ResponseBody.fromString(jsonEncode(body), status, headers: {
        Headers.contentTypeHeader: [Headers.jsonContentType],
      });

  @override
  void close({bool force = false}) {}
}

ApiService _api(int status, Map<String, dynamic> body) =>
    ApiService(dio: Dio(BaseOptions(baseUrl: 'http://test'))..httpClientAdapter = _StatusAdapter(status, body));

void main() {
  group('chat limits', () {
    test('429 becomes ChatLimitException with the server message', () async {
      final api = _api(429, {'detail': "You've used today's 50 AI chat messages."});
      await expectLater(
        api.chat([
          {'role': 'user', 'content': 'hi'}
        ]),
        throwsA(isA<ChatLimitException>()
            .having((e) => e.message, 'message', "You've used today's 50 AI chat messages.")),
      );
    });

    test('402 still means Pro is required', () async {
      final api = _api(402, {'detail': 'AI chat is part of AutoIntel Pro.'});
      await expectLater(
        api.chat([
          {'role': 'user', 'content': 'hi'}
        ]),
        throwsA(isA<ProRequiredException>()),
      );
    });
  });

  group('AiDiagnosis daily limit', () {
    test('a Pro driver over the limit is not offered the upgrade', () {
      final d = AiDiagnosis.fromJson({
        'plain_explanation': 'Lean mixture.',
        'tier': 'free',
        'limit_reached': true,
        'limit_message': "You've used today's 100 AI diagnoses.",
      });
      expect(d.limitMessage, "You've used today's 100 AI diagnoses.");
      expect(d.isFree, isFalse);
    });

    test('a free-plan answer has no limit message', () {
      final d = AiDiagnosis.fromJson({'plain_explanation': 'x', 'tier': 'free'});
      expect(d.limitMessage, isNull);
      expect(d.isFree, isTrue);
    });
  });
}
