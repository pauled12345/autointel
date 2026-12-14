import 'dart:async';

import 'package:autointel/services/obd/elm327_client.dart';
import 'package:autointel/services/obd/obd_transport.dart';
import 'package:flutter_test/flutter_test.dart';

/// Scripted adapter: replies to each command after an optional delay.
class FakeAdapter implements ObdTransport {
  FakeAdapter(this.replies);

  /// command -> (reply, delay). Reply excludes the trailing `>` prompt.
  final Map<String, (String, Duration)> replies;
  final _controller = StreamController<String>.broadcast();
  final sent = <String>[];

  @override
  bool get isConnected => true;

  @override
  Stream<String> get input => _controller.stream;

  @override
  Future<void> connect(ObdDevice device) async {}

  @override
  Future<void> disconnect() async => _controller.close();

  @override
  Future<void> writeRaw(String data) async {
    final cmd = data.trim();
    sent.add(cmd);
    final (reply, delay) = replies[cmd] ?? ('?', Duration.zero);
    Timer(delay, () => _controller.add('$reply\r\r>'));
  }
}

const _fast = Duration.zero;
Map<String, (String, Duration)> _healthy({Duration search = _fast, String probe = '41 00 BE 3F A8 13'}) => {
      'ATZ': ('ELM327 v1.5', _fast),
      'ATE0': ('ATE0\rOK', _fast),
      'ATSP0': ('OK', _fast),
      '0100': ('SEARCHING...\r$probe', search),
      'ATDPN': ('A6', _fast),
    };

Elm327Client _client(FakeAdapter adapter) => Elm327Client(
      adapter,
      commandTimeout: const Duration(milliseconds: 200),
      protocolSearchTimeout: const Duration(seconds: 2),
    );

void main() {
  test('slow protocol search during init does not time out', () async {
    final adapter = FakeAdapter(_healthy(search: const Duration(milliseconds: 800)));
    final result = await _client(adapter).initialize(settleAfterReset: Duration.zero);

    expect(result.probe, contains('41 00'));
    expect(result.protocolNumber, 'A6');
    expect(adapter.sent, ['ATZ', 'ATE0', 'ATSP0', '0100', 'ATDPN']);
  });

  test('ignition off is reported as the car not answering', () async {
    final adapter = FakeAdapter(_healthy(probe: 'UNABLE TO CONNECT'));
    expect(
      _client(adapter).initialize(settleAfterReset: Duration.zero),
      throwsA(isA<VehicleNotRespondingException>()),
    );
  });

  test('a late reply is not handed to the next command', () async {
    final adapter = FakeAdapter({
      '010C': ('41 0C 1A F8', const Duration(milliseconds: 350)), // arrives after timeout
      '0105': ('41 05 7B', const Duration(milliseconds: 400)),
    });
    final client = _client(adapter);

    await expectLater(client.sendCommand('010C'), throwsA(isA<ObdTransportException>()));
    // Without the guard, 0105 would receive the RPM reply "41 0C 1A F8".
    expect(await client.sendCommand('0105', timeout: const Duration(seconds: 1)), '41 05 7B');
  });

  test('commands sent at the same time are queued, each gets its own reply', () async {
    final adapter = FakeAdapter({
      '010C': ('41 0C 1A F8', const Duration(milliseconds: 60)),
      '010D': ('41 0D 32', const Duration(milliseconds: 10)),
      '0105': ('41 05 7B', Duration.zero),
    });
    final client = _client(adapter);

    final replies = await Future.wait([
      client.sendCommand('010C'),
      client.sendCommand('010D'),
      client.sendCommand('0105'),
    ]);

    expect(replies, ['41 0C 1A F8', '41 0D 32', '41 05 7B']);
    expect(adapter.sent, ['010C', '010D', '0105']);
  });

  test('a failed command does not block the ones queued behind it', () async {
    final adapter = FakeAdapter({
      // A real adapter answers in order: SLOW's late reply (at 250 ms)
      // arrives before 010D's (sent at the 200 ms timeout, answers at 350 ms).
      'SLOW': ('late', const Duration(milliseconds: 250)),
      '010D': ('41 0D 32', const Duration(milliseconds: 150)),
    });
    final client = _client(adapter);

    final slow = client.sendCommand('SLOW');
    final next = client.sendCommand('010D');

    await expectLater(slow, throwsA(isA<ObdTransportException>()));
    // The late reply to SLOW is discarded, not handed to 010D.
    expect(await next, '41 0D 32');
  });
}
