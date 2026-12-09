import 'dart:async';

import 'package:autointel/services/diagnostics_service.dart';
import 'package:autointel/services/obd/elm327_client.dart';
import 'package:autointel/services/obd/obd_transport.dart';
import 'package:autointel/services/obd/pid_parser.dart';
import 'package:flutter_test/flutter_test.dart';

/// Adapter that answers after a delay, optionally in several fragments, the
/// way Bluetooth SPP actually delivers data.
class ChunkyAdapter implements ObdTransport {
  ChunkyAdapter(this.replies, {this.chunkSize = 0});

  final Map<String, (String, Duration)> replies;
  final int chunkSize;
  final _controller = StreamController<String>.broadcast();
  final sent = <String>[];
  int inFlight = 0;
  int maxInFlight = 0;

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
    inFlight++;
    if (inFlight > maxInFlight) maxInFlight = inFlight;
    final (reply, delay) = replies[cmd] ?? ('NO DATA', Duration.zero);
    final full = '$reply\r\r>';
    Timer(delay, () {
      inFlight--;
      if (chunkSize <= 0) {
        _controller.add(full);
        return;
      }
      for (var i = 0; i < full.length; i += chunkSize) {
        _controller.add(full.substring(i, i + chunkSize > full.length ? full.length : i + chunkSize));
      }
    });
  }
}

Elm327Client _client(ObdTransport adapter) =>
    Elm327Client(adapter, commandTimeout: const Duration(milliseconds: 300));

PidSpec _spec(String pid) => kLivePids.firstWhere((p) => p.pid == pid);

void main() {
  group('command queue', () {
    test('overlapping callers each get their own reply', () async {
      final adapter = ChunkyAdapter({
        '010C': ('41 0C 1A F8', const Duration(milliseconds: 80)),
        '010D': ('41 0D 32', Duration.zero),
      });
      final client = _client(adapter);
      final results = await Future.wait([client.sendCommand('010C'), client.sendCommand('010D')]);
      expect(results, ['41 0C 1A F8', '41 0D 32']);
      expect(adapter.maxInFlight, 1, reason: 'the second command must wait for the first reply');
    });

    test('a timed-out command does not block the queue', () async {
      final adapter = ChunkyAdapter({
        '0105': ('41 05 7B', const Duration(seconds: 1)), // far too slow
        '010D': ('41 0D 32', Duration.zero),
      });
      final client = _client(adapter);
      final slow = client.sendCommand('0105');
      final next = client.sendCommand('010D');
      await expectLater(slow, throwsA(isA<ObdTimeoutException>()));
      // The late reply never shows up within the grace period: the queue
      // moves on and 010D still gets its own answer.
      expect(await next.timeout(const Duration(seconds: 3)), '41 0D 32');
    });

    test('a late reply is drained before the next command is written', () async {
      final adapter = ChunkyAdapter({
        '0105': ('41 05 7B', const Duration(milliseconds: 450)), // arrives after the 300 ms timeout
        '010D': ('41 0D 32', Duration.zero),
      });
      final client = _client(adapter);
      final slow = client.sendCommand('0105');
      final next = client.sendCommand('010D');
      await expectLater(slow, throwsA(isA<ObdTimeoutException>()));
      expect(await next, '41 0D 32');
      expect(adapter.maxInFlight, 1);
    });

    test('commands after dispose fail instead of hanging', () async {
      final client = _client(ChunkyAdapter({}));
      await client.dispose();
      await expectLater(client.sendCommand('010C'), throwsA(isA<ObdTransportException>()));
    });
  });

  test('fragmented replies are reassembled', () async {
    final adapter = ChunkyAdapter({'010C': ('41 0C 1A F8', Duration.zero)}, chunkSize: 3);
    expect(await _client(adapter).sendCommand('010C'), '41 0C 1A F8');
  });

  group('PID decoding', () {
    test('decodes the standard formulas', () {
      expect(decodePid(_spec('010C'), '41 0C 1A F8')!.value, 1726);
      expect(decodePid(_spec('010D'), '41 0D 32')!.value, 50);
      expect(decodePid(_spec('0105'), '41 05 7B')!.value, 83);
      expect(decodePid(_spec('015E'), '41 5E 00 64')!.value, 5);
    });

    test('a reply for a different PID is rejected', () {
      // e.g. a late 010D reply arriving while 010C was asked for
      expect(decodePid(_spec('010C'), '41 0D 32'), isNull);
    });

    test('a non-Mode-01 reply is rejected', () {
      expect(decodePid(_spec('010C'), '7F 01 12'), isNull);
      expect(decodePid(_spec('010C'), '43 0C 1A F8'), isNull);
    });

    test('truncated replies are rejected', () {
      expect(decodePid(_spec('010C'), '41 0C 1A'), isNull);
      expect(decodePid(_spec('015E'), '41 5E'), isNull);
    });

    test('error and unsupported replies give no reading', () {
      for (final reply in ['NO DATA', '?', 'STOPPED', 'CAN ERROR', 'UNABLE TO CONNECT', 'SEARCHING...', '']) {
        expect(decodePid(_spec('010C'), reply), isNull, reason: reply);
      }
    });

    test('the first valid ECU line wins; a bad line is skipped', () {
      expect(decodePid(_spec('010D'), '41 0D\n41 0D 3C'), isNotNull);
      expect(decodePid(_spec('010D'), '41 0D\n41 0D 3C')!.value, 60);
      expect(decodePid(_spec('010D'), 'SEARCHING...\n41 0D 28\n41 0D 3C')!.value, 40);
    });

    test('a data byte equal to 0x41 is not mistaken for the mode byte', () {
      expect(decodePid(_spec('010D'), '41 0D 41')!.value, 65);
    });

    test('coolant can be below zero', () {
      expect(decodePid(_spec('0105'), '41 05 00')!.value, -40);
    });
  });

  group('live data', () {
    test('one unsupported or slow PID does not stop the others', () async {
      final adapter = ChunkyAdapter({
        '010C': ('41 0C 0C 80', Duration.zero),
        '010D': ('41 0D 00', Duration.zero),
        '0105': ('41 05 5A', Duration.zero),
        '0104': ('41 04 33', Duration.zero),
        '012F': ('NO DATA', Duration.zero),
        '015E': ('41 5E 00 14', const Duration(seconds: 1)), // times out
      });
      final readings = await DiagnosticsService(_client(adapter)).readLiveData();
      final names = readings.map((r) => r.spec.name).toList();
      expect(names, containsAll(['RPM', 'Speed', 'Coolant Temp', 'Engine Load']));
      expect(names, isNot(contains('Fuel Level')));
      expect(names, isNot(contains('Fuel Economy')), reason: 'no fuel rate, no economy');
    });

    test('economy is not derived from a near-zero fuel rate', () async {
      final adapter = ChunkyAdapter({
        '010D': ('41 0D 64', Duration.zero), // 100 km/h
        '015E': ('41 5E 00 01', Duration.zero), // 0.05 L/h (fuel cut)
      });
      final readings = await DiagnosticsService(_client(adapter)).readLiveData();
      expect(readings.map((r) => r.spec.name), isNot(contains('Fuel Economy')));
    });

    test('economy is derived when both values are sane', () async {
      final adapter = ChunkyAdapter({
        '010D': ('41 0D 3C', Duration.zero), // 60 km/h
        '015E': ('41 5E 00 50', Duration.zero), // 4 L/h
      });
      final readings = await DiagnosticsService(_client(adapter)).readLiveData();
      expect(readings.firstWhere((r) => r.spec.name == 'Fuel Economy').value, 15);
    });
  });
}
