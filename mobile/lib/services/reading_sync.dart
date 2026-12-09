import 'dart:convert';
import 'dart:math';

import 'package:shared_preferences/shared_preferences.dart';

import 'obd/pid_parser.dart';

/// The server permanently refused an upload (bad data, session gone).
/// Retrying can't help, so those readings are dropped.
class SyncRejected implements Exception {
  final String message;
  SyncRejected(this.message);
  @override
  String toString() => 'SyncRejected: $message';
}

/// Uploads readings for one session. Throws [SyncRejected] for permanent
/// failures; anything else is treated as "offline, try later".
typedef ReadingUploader = Future<void> Function(
  String sessionId,
  List<Map<String, dynamic>> readings,
);

/// Where unsent readings survive an app restart.
abstract class PendingStore {
  Future<String?> read();
  Future<void> write(String? value);
}

class PrefsPendingStore implements PendingStore {
  static const _key = 'sync.pending_readings';

  @override
  Future<String?> read() async => (await SharedPreferences.getInstance()).getString(_key);

  @override
  Future<void> write(String? value) async {
    final prefs = await SharedPreferences.getInstance();
    if (value == null) {
      await prefs.remove(_key);
    } else {
      await prefs.setString(_key, value);
    }
  }
}

class MemoryPendingStore implements PendingStore {
  String? value;
  @override
  Future<String?> read() async => value;
  @override
  Future<void> write(String? value) async => this.value = value;
}

/// Buffers live readings and uploads them in batches.
///
/// Safe to retry: every reading carries a random `client_id`, and the backend
/// skips ids it already stored, so an upload whose response was lost (the
/// classic "did it go through?" after a network drop) never duplicates data.
class ReadingSync {
  final ReadingUploader upload;
  final PendingStore store;

  /// Oldest readings are dropped beyond this, so a long offline drive can't
  /// grow storage without bound.
  final int maxPending;

  /// The backend accepts at most this many per request.
  static const int batchSize = 500;

  final List<Map<String, dynamic>> _pending = [];
  bool _flushing = false;
  final Random _random = Random.secure();

  ReadingSync({required this.upload, PendingStore? store, this.maxPending = 5000})
      : store = store ?? PrefsPendingStore();

  int get pendingCount => _pending.length;

  /// Loads readings left over from a previous run.
  Future<void> restore() async {
    try {
      final raw = await store.read();
      if (raw == null) return;
      final items = (jsonDecode(raw) as List).whereType<Map>().map((e) => Map<String, dynamic>.from(e));
      _pending.insertAll(0, items);
      _trim();
    } catch (_) {
      await store.write(null); // unreadable: start clean rather than crash
    }
  }

  void add(String sessionId, PidReading reading, {DateTime? at}) {
    if (!reading.value.isFinite) return;
    _pending.add({
      'session_id': sessionId,
      'client_id': _newId(),
      'pid': reading.spec.name,
      'value': reading.value,
      'unit': reading.spec.unit,
      'recorded_at': (at ?? DateTime.now()).toUtc().toIso8601String(),
    });
    _trim();
  }

  /// Uploads everything pending. Returns how many readings left the queue
  /// (uploaded or permanently rejected). Never throws.
  Future<int> flush() async {
    if (_flushing || _pending.isEmpty) return 0;
    _flushing = true;
    var done = 0;
    try {
      while (_pending.isNotEmpty) {
        final sessionId = _pending.first['session_id'] as String;
        final batch = _pending
            .where((item) => item['session_id'] == sessionId)
            .take(batchSize)
            .toList();
        final body = [
          for (final item in batch) Map<String, dynamic>.from(item)..remove('session_id'),
        ];
        try {
          await upload(sessionId, body);
        } on SyncRejected {
          // Permanent: drop this batch and move on.
        } catch (_) {
          break; // offline: keep the rest for later
        }
        final sent = batch.toSet();
        _pending.removeWhere(sent.contains);
        done += batch.length;
      }
    } finally {
      _flushing = false;
      await _persist();
    }
    return done;
  }

  Future<void> _persist() async {
    try {
      await store.write(_pending.isEmpty ? null : jsonEncode(_pending));
    } catch (_) {
      // Storage failure: readings stay in memory for this run.
    }
  }

  void _trim() {
    if (_pending.length > maxPending) {
      _pending.removeRange(0, _pending.length - maxPending);
    }
  }

  String _newId() {
    final bytes = List<int>.generate(16, (_) => _random.nextInt(256));
    return bytes.map((b) => b.toRadixString(16).padLeft(2, '0')).join();
  }
}
