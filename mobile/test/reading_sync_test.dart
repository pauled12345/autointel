import 'package:autointel/services/obd/pid_parser.dart';
import 'package:autointel/services/reading_sync.dart';
import 'package:flutter_test/flutter_test.dart';

PidReading _rpm(double value) => PidReading(kLivePids.first, value);

void main() {
  test('readings are uploaded in batches with unique client ids', () async {
    final uploads = <List<Map<String, dynamic>>>[];
    final sync = ReadingSync(upload: (session, readings) async => uploads.add(readings), store: MemoryPendingStore());
    for (var i = 0; i < 1200; i++) {
      sync.add('s1', _rpm(800 + i.toDouble()));
    }
    expect(await sync.flush(), 1200);
    expect(uploads.map((batch) => batch.length), [500, 500, 200]);
    final ids = uploads.expand((batch) => batch.map((r) => r['client_id'])).toSet();
    expect(ids.length, 1200);
    expect(uploads.first.first.containsKey('session_id'), isFalse);
    expect(sync.pendingCount, 0);
  });

  test('offline: readings are kept and persisted, then sent with the same ids', () async {
    final store = MemoryPendingStore();
    var online = false;
    final received = <String>[];
    Future<void> upload(String session, List<Map<String, dynamic>> readings) async {
      if (!online) throw Exception('no network');
      received.addAll(readings.map((r) => r['client_id'] as String));
    }

    final sync = ReadingSync(upload: upload, store: store);
    sync.add('s1', _rpm(900));
    sync.add('s1', _rpm(910));
    expect(await sync.flush(), 0);
    expect(store.value, isNotNull);

    // App restarts: a new instance restores from storage.
    final restored = ReadingSync(upload: upload, store: store);
    await restored.restore();
    expect(restored.pendingCount, 2);
    online = true;
    expect(await restored.flush(), 2);
    expect(store.value, isNull);
    expect(received.length, 2);
  });

  test('permanently rejected batches are dropped, not retried forever', () async {
    final sync = ReadingSync(
      upload: (session, readings) async => throw SyncRejected('HTTP 404'),
      store: MemoryPendingStore(),
    );
    sync.add('gone-session', _rpm(900));
    expect(await sync.flush(), 1);
    expect(sync.pendingCount, 0);
  });

  test('sessions are uploaded separately', () async {
    final sessions = <String>[];
    final sync = ReadingSync(upload: (session, readings) async => sessions.add(session), store: MemoryPendingStore());
    sync.add('a', _rpm(900));
    sync.add('b', _rpm(900));
    sync.add('a', _rpm(910));
    await sync.flush();
    expect(sessions, ['a', 'b']);
  });

  test('the queue is bounded', () async {
    final sync = ReadingSync(upload: (s, r) async => throw Exception('offline'), store: MemoryPendingStore(), maxPending: 10);
    for (var i = 0; i < 25; i++) {
      sync.add('s', _rpm(i.toDouble()));
    }
    expect(sync.pendingCount, 10);
  });

  test('non-finite values are never queued', () {
    final sync = ReadingSync(upload: (s, r) async {}, store: MemoryPendingStore());
    sync.add('s', _rpm(double.nan));
    sync.add('s', _rpm(double.infinity));
    expect(sync.pendingCount, 0);
  });
}
