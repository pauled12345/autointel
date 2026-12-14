import 'dart:async';

/// Polls live sensor data one read at a time.
///
/// A fixed `Timer.periodic` starts a new read every tick even when the last one
/// is still running. Over Bluetooth a full read of the live PIDs takes longer
/// than a second on many cars, so reads piled up and commands collided on the
/// adapter. This poller waits for each read to finish, then waits out the rest
/// of [interval] before the next one.
class LiveDataPoller<T> {
  LiveDataPoller({
    required this.read,
    required this.onData,
    required this.onStopped,
    this.interval = const Duration(seconds: 1),
    this.maxConsecutiveFailures = 3,
    Future<void> Function(Duration)? delay,
    DateTime Function()? now,
  })  : _delay = delay ?? Future<void>.delayed,
        _now = now ?? DateTime.now;

  /// Reads one batch of readings.
  final Future<T> Function() read;

  final void Function(T data) onData;

  /// Called once when polling stops by itself, with the last error.
  final void Function(Object error) onStopped;

  /// Minimum time from the start of one read to the start of the next.
  final Duration interval;

  /// A dropped packet is normal; this many failures in a row is not.
  final int maxConsecutiveFailures;

  final Future<void> Function(Duration) _delay;
  final DateTime Function() _now;

  bool _running = false;
  int _generation = 0;

  bool get isRunning => _running;

  /// Starts polling; does nothing if already running. The returned future
  /// completes when this polling run ends.
  Future<void> start() {
    if (_running) return Future<void>.value();
    _running = true;
    return _loop(++_generation);
  }

  /// Stops after the read in progress, if any; its result is dropped.
  void stop() {
    _running = false;
    _generation++;
  }

  Future<void> _loop(int generation) async {
    var failures = 0;
    while (_isCurrent(generation)) {
      final started = _now();
      try {
        final data = await read();
        if (!_isCurrent(generation)) return;
        failures = 0;
        onData(data);
      } catch (error) {
        if (!_isCurrent(generation)) return;
        failures++;
        if (failures >= maxConsecutiveFailures) {
          stop();
          onStopped(error);
          return;
        }
      }
      final elapsed = _now().difference(started);
      final wait = interval - elapsed;
      if (wait > Duration.zero) await _delay(wait);
    }
  }

  bool _isCurrent(int generation) => _running && generation == _generation;
}

/// Lets an action through at most once per [period]. Used so live polling
/// sends readings to the server every few seconds, not every second.
class Throttle {
  Throttle(this.period, {DateTime Function()? now}) : _now = now ?? DateTime.now;

  final Duration period;
  final DateTime Function() _now;
  DateTime? _last;

  /// True when enough time has passed since the last allowed call.
  bool allow() {
    final now = _now();
    final last = _last;
    if (last != null && now.difference(last) < period) return false;
    _last = now;
    return true;
  }

  void reset() => _last = null;
}
