import 'dart:async';

import 'package:autointel/services/obd/live_data_poller.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  group('LiveDataPoller', () {
    test('never starts a read while one is still running', () async {
      var inFlight = 0;
      var maxInFlight = 0;
      var reads = 0;
      late LiveDataPoller<int> poller;
      poller = LiveDataPoller<int>(
        read: () async {
          inFlight++;
          maxInFlight = inFlight > maxInFlight ? inFlight : maxInFlight;
          await Future<void>.delayed(const Duration(milliseconds: 5));
          inFlight--;
          return ++reads;
        },
        onData: (n) {
          if (n == 5) poller.stop();
        },
        onStopped: (_) => fail('should not stop on its own'),
        interval: Duration.zero,
      );

      await poller.start();
      expect(reads, 5);
      expect(maxInFlight, 1);
      expect(poller.isRunning, isFalse);
    });

    test('waits only the rest of the interval after a slow read', () async {
      final waits = <Duration>[];
      var clock = DateTime(2026);
      var reads = 0;
      late LiveDataPoller<int> poller;
      poller = LiveDataPoller<int>(
        read: () async {
          clock = clock.add(Duration(milliseconds: reads == 0 ? 300 : 1500));
          return ++reads;
        },
        onData: (n) {
          if (n == 2) poller.stop();
        },
        onStopped: (_) {},
        now: () => clock,
        delay: (d) async => waits.add(d),
      );

      await poller.start();
      // 300 ms read -> wait 700 ms; the 1.5 s read is stopped before waiting.
      expect(waits, [const Duration(milliseconds: 700)]);
    });

    test('rides out a dropped reply but stops after 3 failures in a row', () async {
      final script = <Object>[1, StateError('x'), 2, StateError('a'), StateError('b'), StateError('c')];
      final data = <int>[];
      Object? stoppedWith;
      final poller = LiveDataPoller<int>(
        read: () async {
          final next = script.removeAt(0);
          if (next is Error) throw next;
          return next as int;
        },
        onData: data.add,
        onStopped: (e) => stoppedWith = e,
        delay: (_) async {},
      );

      await poller.start();
      expect(data, [1, 2]);
      expect(stoppedWith, isA<StateError>());
      expect(poller.isRunning, isFalse);
    });

    test('drops the result of a read that finishes after stop()', () async {
      final gate = Completer<int>();
      final data = <int>[];
      final poller = LiveDataPoller<int>(
        read: () => gate.future,
        onData: data.add,
        onStopped: (_) {},
      );

      final run = poller.start();
      poller.stop();
      gate.complete(7);
      await run;
      expect(data, isEmpty);
    });

    test('start twice runs one loop', () async {
      var reads = 0;
      late LiveDataPoller<int> poller;
      poller = LiveDataPoller<int>(
        read: () async => ++reads,
        onData: (n) {
          if (n >= 3) poller.stop();
        },
        onStopped: (_) {},
        delay: (_) async {},
      );
      final a = poller.start();
      final b = poller.start();
      await Future.wait([a, b]);
      expect(reads, 3);
    });
  });

  group('Throttle', () {
    test('lets one call through per period', () {
      var clock = DateTime(2026);
      final throttle = Throttle(const Duration(seconds: 10), now: () => clock);
      expect(throttle.allow(), isTrue);
      clock = clock.add(const Duration(seconds: 3));
      expect(throttle.allow(), isFalse);
      clock = clock.add(const Duration(seconds: 7));
      expect(throttle.allow(), isTrue);
      throttle.reset();
      expect(throttle.allow(), isTrue);
    });
  });
}
