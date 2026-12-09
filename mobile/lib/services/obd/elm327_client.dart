import 'dart:async';

import 'obd_transport.dart';

/// The outcome of the ELM327 init sequence.
class Elm327InitResult {
  /// Adapter banner returned by `ATZ`, e.g. `ELM327 v1.5`.
  final String banner;

  /// Response to `ATE0` (echo off), normally `OK`.
  final String echoOff;

  /// Response to `ATSP0` (auto-detect protocol), normally `OK`.
  final String protocol;

  /// Response to the first real request (`0100`), which is what makes the
  /// adapter search for and lock onto the car's protocol.
  final String probe;

  /// Protocol the adapter settled on, from `ATDPN` (e.g. `A6` = auto, CAN
  /// 11-bit 500 kbaud). Empty if the adapter didn't say.
  final String protocolNumber;

  const Elm327InitResult({
    required this.banner,
    required this.echoOff,
    required this.protocol,
    this.probe = '',
    this.protocolNumber = '',
  });

  @override
  String toString() =>
      'ATZ="$banner" ATE0="$echoOff" ATSP0="$protocol" 0100="$probe" ATDPN="$protocolNumber"';
}

/// The adapter answered, but could not talk to the car.
class VehicleNotRespondingException extends ObdTransportException {
  VehicleNotRespondingException(super.message);
}

/// Speaks the ELM327 AT-command protocol over any [ObdTransport].
///
/// Responsibilities (all of which are worth explaining in a viva):
/// - Terminate commands with `\r` and wait for the `>` prompt.
/// - Buffer across packets, because a response can arrive in several chunks.
/// - Strip the echoed command: after `ATZ` the adapter echoes by default, so
///   the reply to `ATE0` literally comes back as `ATE0\rOK\r>`.
/// - Enforce a timeout so a missing adapter can't hang the app.
/// - Run one command at a time. The adapter answers strictly in order and
///   this client has a single reply slot, so overlapping callers (a live-data
///   poll firing while the previous one is still running) are queued rather
///   than allowed to steal each other's replies.
class Elm327Client {
  final ObdTransport transport;

  /// Receives human-readable log lines, e.g. `> ATZ` / `< ELM327 v1.5`.
  final void Function(String line)? onLog;

  final Duration commandTimeout;

  /// The first OBD request triggers the adapter's protocol search
  /// (`SEARCHING...`), which takes up to ~10 s on slow K-line cars.
  final Duration protocolSearchTimeout;

  StreamSubscription<String>? _subscription;
  final StringBuffer _buffer = StringBuffer();
  Completer<String>? _pending;
  String _lastCommand = '';

  /// Set after a timeout: the late reply to the abandoned command is still on
  /// its way, and must not be mistaken for the reply to the next command.
  bool _discardNextPrompt = false;

  /// Completes when that late reply has arrived and been discarded.
  Completer<void>? _latePrompt;

  /// Completes when the previous queued command has finished.
  Future<void> _tail = Future<void>.value();
  bool _disposed = false;

  Elm327Client(
    this.transport, {
    this.onLog,
    this.commandTimeout = const Duration(seconds: 5),
    this.protocolSearchTimeout = const Duration(seconds: 20),
  });

  /// Runs the ELM327 initialisation sequence: `ATZ` → `ATE0` → `ATSP0`.
  ///
  /// `ATZ` resets the adapter, `ATE0` disables command echo (so later replies
  /// are clean), and `ATSP0` lets the adapter auto-detect the car's protocol.
  Future<Elm327InitResult> initialize({
    Duration settleAfterReset = const Duration(seconds: 1),
  }) async {
    final banner = await sendCommand('ATZ');
    // Give the adapter a moment to finish settling after its reset.
    await Future.delayed(settleAfterReset);
    final echoOff = await sendCommand('ATE0');
    final protocol = await sendCommand('ATSP0');

    // ATSP0 only arms auto-detection; the search happens on the first real
    // request. Doing it here, with a long timeout, means the first scan the
    // user starts doesn't time out, and a dead link is reported clearly.
    final probe = await sendCommand('0100', timeout: protocolSearchTimeout);
    final upper = probe.toUpperCase();
    if (upper.contains('UNABLE TO CONNECT') ||
        upper.contains('NO DATA') ||
        (upper.contains('BUS INIT') && upper.contains('ERROR')) ||
        upper.contains('CAN ERROR')) {
      throw VehicleNotRespondingException(
        'The adapter is working but the car did not answer ($probe). '
        'Turn the ignition to ON (or start the engine) and try again.',
      );
    }

    var protocolNumber = '';
    try {
      protocolNumber = await sendCommand('ATDPN');
    } on ObdTransportException {
      // Informational only; some clones don't implement ATDPN.
    }

    return Elm327InitResult(
      banner: banner,
      echoOff: echoOff,
      protocol: protocol,
      probe: probe,
      protocolNumber: protocolNumber,
    );
  }

  /// Sends a single [command] and returns the adapter's cleaned response.
  ///
  /// Calls are serialised: a command issued while another is in flight waits
  /// for it to finish (or time out) before being written.
  Future<String> sendCommand(String command, {Duration? timeout}) {
    final run = _tail.then((_) => _send(command, timeout: timeout));
    // Keep the chain alive whatever this command's outcome is.
    _tail = run.then((_) {}, onError: (_) {});
    return run;
  }

  Future<String> _send(String command, {Duration? timeout}) async {
    if (_disposed) throw ObdTransportException('Adapter connection closed');
    _ensureListening();

    // The adapter answers strictly in order: after a timeout, its late reply
    // to the abandoned command comes before any reply to this one. Let it
    // drain first (bounded), so it can't be mistaken for this reply and this
    // reply can't be thrown away in its place.
    final late = _latePrompt;
    if (_discardNextPrompt && late != null) {
      await late.future.timeout(timeout ?? commandTimeout, onTimeout: () {});
      _discardNextPrompt = false;
      _latePrompt = null;
    }

    final cmd = command.trim().toUpperCase();
    _lastCommand = cmd;
    _buffer.clear();
    _pending = Completer<String>();

    onLog?.call('> $cmd');
    await transport.writeRaw('$cmd\r');

    final completer = _pending!;
    final response = await completer.future.timeout(
      timeout ?? commandTimeout,
      onTimeout: () {
        _pending = null;
        _discardNextPrompt = true;
        _latePrompt = Completer<void>();
        throw ObdTimeoutException('Timeout waiting for "$cmd" response');
      },
    );

    _logResponse(response);
    return response;
  }

  void _ensureListening() {
    _subscription ??= transport.input.listen(
      _onData,
      onError: (Object error) {
        final completer = _pending;
        _pending = null;
        if (completer != null && !completer.isCompleted) {
          completer.completeError(ObdTransportException('Transport error: $error'));
        }
      },
    );
  }

  void _onData(String chunk) {
    _buffer.write(chunk);
    final text = _buffer.toString();
    final promptIndex = text.indexOf('>');
    if (promptIndex == -1) return; // still waiting for the prompt

    final raw = text.substring(0, promptIndex);
    final remainder = text.substring(promptIndex + 1);
    _buffer
      ..clear()
      ..write(remainder);

    if (_discardNextPrompt) {
      // This prompt closes the reply to a command that already timed out.
      _discardNextPrompt = false;
      final late = _latePrompt;
      _latePrompt = null;
      if (late != null && !late.isCompleted) late.complete();
      onLog?.call('< (discarded late reply: ${_clean(raw).replaceAll('\n', ' | ')})');
      if (_buffer.toString().contains('>')) _onData('');
      return;
    }

    final completer = _pending;
    _pending = null;
    if (completer != null && !completer.isCompleted) {
      completer.complete(_clean(raw));
    }
  }

  /// Turns the raw reply into clean text: splits on line breaks, trims, drops
  /// blank lines, and drops the echoed command (if echo was on).
  String _clean(String raw) {
    final echoedUpper = _lastCommand.toUpperCase();
    final lines = raw
        .split(RegExp(r'[\r\n]+'))
        .map((line) => line.trim())
        .where((line) => line.isNotEmpty)
        .where((line) => line.toUpperCase() != echoedUpper);
    return lines.join('\n');
  }

  void _logResponse(String response) {
    if (response.trim().isEmpty) {
      onLog?.call('< (no data)');
      return;
    }
    for (final line in response.split('\n')) {
      onLog?.call('< $line');
    }
  }

  Future<void> dispose() async {
    _disposed = true;
    final pending = _pending;
    _pending = null;
    if (pending != null && !pending.isCompleted) {
      pending.completeError(ObdTransportException('Adapter connection closed'));
    }
    await _subscription?.cancel();
    _subscription = null;
  }
}
