import 'dart:async';

import 'package:flutter/material.dart';

import '../models/ai_diagnosis.dart';
import '../models/dtc.dart';
import '../services/ai_service.dart';
import '../services/data_repository.dart';
import '../services/diagnostics_service.dart';
import '../services/obd_service.dart';
import '../services/obd/adapter_picker.dart';
import '../services/obd/live_data_poller.dart';
import '../services/obd/obd_transport.dart';
import '../services/obd/pid_parser.dart';
import '../utils/bluetooth_permissions.dart';
import '../utils/severity.dart';
import 'chat_screen.dart';
import 'paywall_screen.dart';

/// Asks before sending Mode 04. Clearing can't be undone: it erases the
/// stored codes and their freeze-frame data (what a mechanic uses to find the
/// cause), and resets the emissions readiness checks, so the car can fail an
/// inspection until it has been driven for a while. Returns true to go ahead.
Future<bool> confirmClearCodes(BuildContext context) async {
  final confirmed = await showDialog<bool>(
    context: context,
    builder: (context) => AlertDialog(
      title: const Text('Clear fault codes?'),
      content: const Text(
        'This turns off the check-engine light but does not fix anything. If the fault is '
        'still there, the code comes back.\n\n'
        'Clearing erases the stored codes and the data a mechanic uses to find the cause, '
        'and resets the emissions readiness checks: the car may fail an inspection until '
        'it has been driven for a few days. This cannot be undone.',
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.pop(context, false),
          child: const Text('Cancel'),
        ),
        TextButton(
          onPressed: () => Navigator.pop(context, true),
          child: Text(
            'Clear codes',
            style: TextStyle(color: Theme.of(context).colorScheme.error),
          ),
        ),
      ],
    ),
  );
  return confirmed == true;
}

/// Main diagnostics workflow: connect to a paired ELM327 adapter over
/// Bluetooth Classic, read/clear DTCs, watch live PIDs, and get an AI
/// explanation for each code.
class DiagnosticsScreen extends StatefulWidget {
  final String vehicleId;

  /// When true, runs the full flow (connect → read codes → live data) on first
  /// build.
  final bool autoRun;

  /// Injectable data layer (for tests). Defaults to a real [DataRepository].
  final DataRepository? repository;

  const DiagnosticsScreen({
    super.key,
    required this.vehicleId,
    this.autoRun = false,
    this.repository,
  });

  @override
  State<DiagnosticsScreen> createState() => _DiagnosticsScreenState();
}

class _DiagnosticsScreenState extends State<DiagnosticsScreen> {
  final ObdService _obd = ObdService();
  final AiService _ai = const AiService();
  late final DataRepository _repo = widget.repository ?? DataRepository();
  final List<String> _log = [];

  DiagnosticsService? _diagnostics;
  String? _sessionId;
  List<Dtc> _codes = [];
  List<PidReading> _live = [];
  late final LiveDataPoller<List<PidReading>> _poller = LiveDataPoller(
    read: () => _diagnostics!.readLiveData(),
    onData: _onLiveData,
    onStopped: (error) {
      _append('Live data stopped: $error');
      if (mounted) setState(() => _polling = false);
    },
  );

  /// Live readings go to the server every 10 s, not on every 1 s poll.
  final Throttle _reportThrottle = Throttle(const Duration(seconds: 10));

  bool _busy = false;
  bool _initialized = false;
  bool _polling = false;
  String _status = 'Not connected';

  @override
  void initState() {
    super.initState();
    if (widget.autoRun) {
      WidgetsBinding.instance.addPostFrameCallback((_) => _runFullDiagnostic());
    }
  }

  @override
  void dispose() {
    _poller.stop();
    _obd.disconnect();
    super.dispose();
  }

  // ---------------------------------------------------------------- connection

  Future<void> _connectAndInit() async {
    setState(() {
      _busy = true;
      _log.clear();
      _codes = [];
      _live = [];
      _initialized = false;
      _status = 'Connecting…';
    });
    try {
      final granted = await ensureBluetoothPermissions();
      if (!granted) {
        _append('Bluetooth permission denied');
        setState(() => _status = 'Permission denied');
        return;
      }
      final devices = await _obd.scanForAdapters();
      if (devices.isEmpty) {
        _append(
          'No paired ELM327 adapter found. Pair it in Android Bluetooth settings.',
        );
        setState(() => _status = 'No adapter found');
        return;
      }
      final adapter =
          autoSelectAdapter(
            devices,
            lastAddress: await loadLastAdapterAddress(),
          ) ??
          await _askForAdapter(devices);
      if (adapter == null) {
        setState(() => _status = 'No adapter selected');
        return;
      }
      _append('Using ${adapter.name} (${adapter.address})');
      await _obd.connect(adapter, onLog: _append);
      _append('Connected');
      setState(
        () => _status =
            'Initialising adapter and detecting the vehicle protocol (up to 20 s)…',
      );
      final result = await _obd.initialize();
      _append('Init complete → $result');
      _diagnostics = DiagnosticsService(_obd.client!);
      await saveLastAdapterAddress(adapter.address);
      setState(() {
        _initialized = true;
        _status = 'Initialized';
      });
    } catch (error) {
      _append(friendlyConnectionError(error));
      _append('Details: $error');
      setState(() => _status = 'Connection failed');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  /// Shown when the adapter can't be identified automatically.
  Future<ObdDevice?> _askForAdapter(List<ObdDevice> devices) {
    final ranked = rankAdapters(devices);
    return showDialog<ObdDevice>(
      context: context,
      builder: (context) => SimpleDialog(
        title: const Text('Which device is the OBD adapter?'),
        children: [
          for (final device in ranked)
            SimpleDialogOption(
              onPressed: () => Navigator.pop(context, device),
              child: Row(
                children: [
                  Icon(
                    looksLikeObdAdapter(device)
                        ? Icons.directions_car
                        : Icons.bluetooth,
                    size: 20,
                  ),
                  const SizedBox(width: 12),
                  Expanded(child: Text(device.name)),
                ],
              ),
            ),
        ],
      ),
    );
  }

  Future<void> _disconnect() async {
    _stopPolling();
    _endSession();
    await _obd.disconnect();
    setState(() {
      _diagnostics = null;
      _initialized = false;
      _status = 'Not connected';
      _codes = [];
      _live = [];
    });
  }

  Future<void> _endSession() async {
    final sessionId = _sessionId;
    _sessionId = null;
    if (sessionId == null) return;
    try {
      await _repo.endDiagnosticsSession(sessionId);
    } catch (_) {
      // best-effort — ignore end-session failures
    }
  }

  // ---------------------------------------------------------------- operations

  /// The one-tap flow: connect + init, read codes with AI explanations, then
  /// start streaming live data.
  Future<void> _runFullDiagnostic() async {
    await _connectAndInit();
    if (!_initialized) return;
    await _readCodes();
    if (mounted) _togglePolling(true);
  }

  Future<void> _readCodes() async {
    final service = _diagnostics;
    if (service == null) return;
    setState(() => _busy = true);
    try {
      final codes = await service.readFaultCodes();
      final enriched = await _explainCodes(codes);
      setState(() => _codes = enriched);
      _append('Read ${enriched.length} fault code(s): ${codes.join(', ')}');
    } catch (error) {
      _append('Read failed: $error');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  /// Explains codes via the backend (which caches the AI result), falling back
  /// to the offline knowledge base when the backend is unreachable.
  Future<List<Dtc>> _explainCodes(List<String> codes) async {
    try {
      final sessionId = await _repo.startDiagnosticsSession(widget.vehicleId);
      _sessionId = sessionId;
      final enriched = <Dtc>[];
      for (final code in codes) {
        final fault = await _repo.reportFaultCode(sessionId, code);
        enriched.add(
          Dtc(
            code: code,
            severity: fault.severity ?? 'medium',
            diagnosis: fault.diagnosis,
          ),
        );
      }
      return enriched;
    } catch (_) {
      // backend unreachable — use the local AI knowledge base
      final enriched = <Dtc>[];
      for (final code in codes) {
        final ai = await _ai.explain(code);
        enriched.add(Dtc(code: code, severity: ai.severity, diagnosis: ai));
      }
      return enriched;
    }
  }

  Future<void> _clearCodes() async {
    final service = _diagnostics;
    if (service == null) return;
    if (!await confirmClearCodes(context) || !mounted) return;
    setState(() => _busy = true);
    try {
      final ok = await service.clearFaultCodes();
      setState(() => _codes = []);
      _append(
        ok ? 'Fault codes cleared (Mode 04)' : 'Clear codes not confirmed',
      );
    } catch (error) {
      _append('Clear failed: $error');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  /// One manual read. Skipped while live polling is on, which already reads.
  Future<void> _refreshLive() async {
    final service = _diagnostics;
    if (service == null || _poller.isRunning) return;
    try {
      _onLiveData(await service.readLiveData());
    } catch (error) {
      _append('Live data failed: $error');
    }
  }

  void _onLiveData(List<PidReading> readings) {
    if (mounted) setState(() => _live = readings);
    if (_reportThrottle.allow()) _reportSensorReadings(readings);
  }

  void _reportSensorReadings(List<PidReading> readings) {
    final sessionId = _sessionId;
    if (sessionId == null) return;
    for (final r in readings) {
      _sendSensorReading(sessionId, r);
    }
  }

  Future<void> _sendSensorReading(String sessionId, PidReading reading) async {
    try {
      await _repo.reportSensorReading(
        sessionId,
        reading.spec.name,
        reading.value,
        reading.spec.unit,
      );
    } catch (_) {
      // best-effort — ignore reporting failures
    }
  }

  void _togglePolling(bool value) {
    if (value && _diagnostics == null) return;
    setState(() => _polling = value);
    if (value) {
      _reportThrottle.reset();
      _poller.start();
    } else {
      _stopPolling();
    }
  }

  void _stopPolling() {
    _poller.stop();
    if (mounted && _polling) setState(() => _polling = false);
  }

  void _append(String line) {
    if (!mounted) return;
    setState(() => _log.add(line));
  }

  // ----------------------------------------------------------------------- UI

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Diagnostics')),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          _buildAdapterCard(),
          const SizedBox(height: 12),
          _buildActionsCard(),
          const SizedBox(height: 12),
          _buildFaultCodesCard(),
          const SizedBox(height: 12),
          _buildLiveDataCard(),
          const SizedBox(height: 12),
          _buildLogCard(),
        ],
      ),
    );
  }

  Widget _buildAdapterCard() {
    final theme = Theme.of(context);
    return Card(
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
        child: ListTile(
          leading: Icon(
            _initialized ? Icons.check_circle : Icons.bluetooth,
            color: _initialized ? Colors.green : theme.colorScheme.primary,
          ),
          title: Text(_status),
          subtitle: const Text('Paired Bluetooth Classic (SPP) ELM327 adapter'),
          trailing: _initialized
              ? TextButton(
                  onPressed: _busy ? null : _disconnect,
                  child: const Text('Disconnect'),
                )
              : FilledButton(
                  onPressed: _busy ? null : _connectAndInit,
                  child: const Text('Connect & Init'),
                ),
        ),
      ),
    );
  }

  Widget _buildActionsCard() {
    final enabled = _initialized && !_busy;
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            FilledButton.icon(
              onPressed: _busy ? null : _runFullDiagnostic,
              icon: const Icon(Icons.play_arrow),
              label: const Text('Run Full Diagnostic'),
            ),
            const SizedBox(height: 12),
            Row(
              children: [
                Expanded(
                  child: OutlinedButton.icon(
                    onPressed: enabled ? _readCodes : null,
                    icon: const Icon(Icons.search),
                    label: const Text('Read Codes'),
                  ),
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: OutlinedButton.icon(
                    onPressed: enabled && _codes.isNotEmpty
                        ? _clearCodes
                        : null,
                    icon: const Icon(Icons.delete_sweep),
                    label: const Text('Clear Codes'),
                  ),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildFaultCodesCard() {
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                const Icon(Icons.warning_amber),
                const SizedBox(width: 8),
                Text(
                  'Fault Codes (${_codes.length})',
                  style: Theme.of(context).textTheme.titleMedium,
                ),
              ],
            ),
            const SizedBox(height: 8),
            if (_codes.isEmpty)
              const Padding(
                padding: EdgeInsets.symmetric(vertical: 8),
                child: Text('No codes loaded. Tap "Read Codes".'),
              )
            else
              ..._codes.map(_buildCodeTile),
          ],
        ),
      ),
    );
  }

  Widget _buildCodeTile(Dtc dtc) {
    return ListTile(
      contentPadding: EdgeInsets.zero,
      leading: CircleAvatar(
        backgroundColor: _severityColor(dtc.severity),
        child: Text(
          dtc.code.substring(0, 1),
          style: const TextStyle(
            color: Colors.white,
            fontWeight: FontWeight.bold,
          ),
        ),
      ),
      title: Text(
        dtc.code,
        style: const TextStyle(fontWeight: FontWeight.bold),
      ),
      subtitle: Text(
        dtc.explanation ?? dtc.description,
        maxLines: 2,
        overflow: TextOverflow.ellipsis,
      ),
      trailing: Chip(
        label: Text(dtc.severity),
        backgroundColor: _severityColor(dtc.severity).withOpacity(0.2),
      ),
      onTap: () => _showExplanation(dtc),
    );
  }

  void _showExplanation(Dtc dtc) {
    final diagnosis = dtc.diagnosis;
    showDialog<void>(
      context: context,
      builder: (context) => AlertDialog(
        title: Row(
          children: [
            const Icon(Icons.auto_awesome),
            const SizedBox(width: 8),
            Expanded(child: Text('AI · ${dtc.code}')),
          ],
        ),
        content: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Wrap(
                spacing: 8,
                runSpacing: 8,
                children: [
                  _severityBadge(dtc.severity),
                  if (diagnosis != null) _confidenceBadge(diagnosis),
                ],
              ),
              const SizedBox(height: 16),
              _sectionTitle(context, 'What it means'),
              Text(
                diagnosis?.plainExplanation.isNotEmpty == true
                    ? diagnosis!.plainExplanation
                    : (dtc.description.isNotEmpty
                          ? dtc.description
                          : 'No explanation available.'),
              ),
              if (diagnosis != null && diagnosis.symptoms.isNotEmpty) ...[
                const SizedBox(height: 16),
                _sectionTitle(context, 'Symptoms'),
                ...diagnosis.symptoms.map(_bullet),
              ],
              if (diagnosis != null && diagnosis.likelyCauses.isNotEmpty) ...[
                const SizedBox(height: 16),
                _sectionTitle(context, 'Likely causes'),
                ...diagnosis.likelyCauses.map(_bullet),
              ],
              if (diagnosis != null &&
                  diagnosis.recommendedAction.isNotEmpty) ...[
                const SizedBox(height: 16),
                _sectionTitle(context, 'What to do'),
                Text(diagnosis.recommendedAction),
              ],
              if (diagnosis != null) ...[
                const SizedBox(height: 16),
                Wrap(
                  spacing: 8,
                  runSpacing: 8,
                  children: [
                    Chip(
                      label: Text(
                        'Difficulty: ${_capitalize(diagnosis.repairDifficulty)}',
                      ),
                    ),
                    if (diagnosis.estimatedCost.isNotEmpty)
                      Chip(
                        label: Text('Est. cost: ${diagnosis.estimatedCost}'),
                      ),
                  ],
                ),
              ],
              if (diagnosis != null) ...[
                const SizedBox(height: 16),
                _sourcesSection(context, diagnosis),
              ],
              if (diagnosis?.limitMessage != null) ...[
                const SizedBox(height: 16),
                Text(
                  '${diagnosis!.limitMessage} This is the verified database answer.',
                  style: Theme.of(context).textTheme.bodySmall,
                ),
              ],
              if (diagnosis != null && diagnosis.isFree) ...[
                const SizedBox(height: 16),
                OutlinedButton.icon(
                  icon: const Icon(Icons.auto_awesome),
                  label: const Text('Explain this for my car (Pro)'),
                  onPressed: () {
                    Navigator.pop(context);
                    Navigator.push(
                      this.context,
                      MaterialPageRoute(builder: (_) => const PaywallScreen()),
                    );
                  },
                ),
              ],
              const SizedBox(height: 16),
              _disclaimerNote(context),
            ],
          ),
        ),
        actions: [
          TextButton(
            onPressed: () {
              Navigator.pop(context);
              Navigator.push(
                this.context,
                MaterialPageRoute(
                  builder: (_) => ChatScreen(
                    initialPrompt:
                        'I just got fault code ${dtc.code}. Can you tell me more about it and what I should do?',
                  ),
                ),
              );
            },
            child: const Text('Discuss with AI'),
          ),
          TextButton(
            onPressed: () => Navigator.pop(context),
            child: const Text('Close'),
          ),
        ],
      ),
    );
  }

  Widget _severityBadge(String severity) {
    final color = _severityColor(severity);
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
      decoration: BoxDecoration(
        color: color.withOpacity(0.2),
        borderRadius: BorderRadius.circular(999),
      ),
      child: Text(
        'Severity: ${severity.toUpperCase()}',
        style: TextStyle(color: color, fontWeight: FontWeight.bold),
      ),
    );
  }

  /// Confidence is computed by the backend from the evidence it found, so the
  /// driver can tell a verified answer from the model's general knowledge.
  Widget _confidenceBadge(AiDiagnosis diagnosis) {
    final (
      Color color,
      IconData icon,
      String label,
    ) = switch (diagnosis.confidence) {
      'high' => (Colors.green, Icons.verified, 'Verified · high confidence'),
      'medium' => (
        Colors.blue,
        Icons.fact_check,
        'Verified · medium confidence',
      ),
      _ => (Colors.grey, Icons.help_outline, 'Unverified · low confidence'),
    };
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
      decoration: BoxDecoration(
        color: color.withOpacity(0.15),
        borderRadius: BorderRadius.circular(999),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(icon, size: 14, color: color),
          const SizedBox(width: 4),
          Text(
            label,
            style: TextStyle(color: color, fontWeight: FontWeight.w600),
          ),
        ],
      ),
    );
  }

  Widget _sourcesSection(BuildContext context, AiDiagnosis diagnosis) {
    final muted = Theme.of(context).textTheme.bodySmall;
    if (!diagnosis.isGrounded) {
      return Text(
        'Not checked against the AutoIntel fault-code database. '
        'Treat specific causes and costs as general guidance only.',
        style: muted?.copyWith(fontStyle: FontStyle.italic),
      );
    }
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        _sectionTitle(context, 'Sources'),
        ...diagnosis.sources.map(
          (s) => Padding(
            padding: const EdgeInsets.only(bottom: 2),
            child: Text('[${s.id}] ${s.citation}', style: muted),
          ),
        ),
      ],
    );
  }

  Widget _sectionTitle(BuildContext context, String text) {
    return Padding(
      padding: const EdgeInsets.only(bottom: 4),
      child: Text(
        text,
        style: Theme.of(
          context,
        ).textTheme.titleSmall?.copyWith(fontWeight: FontWeight.bold),
      ),
    );
  }

  Widget _bullet(String text) {
    return Padding(
      padding: const EdgeInsets.only(left: 8, bottom: 4),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const Text('•  '),
          Expanded(child: Text(text)),
        ],
      ),
    );
  }

  Widget _disclaimerNote(BuildContext context) {
    final theme = Theme.of(context);
    return Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Icon(
          Icons.info_outline,
          size: 16,
          color: theme.colorScheme.onSurfaceVariant,
        ),
        const SizedBox(width: 8),
        Expanded(
          child: Text(
            'AI-generated guidance — not a substitute for a professional '
            'mechanic. Verify before acting.',
            style: theme.textTheme.bodySmall?.copyWith(
              color: theme.colorScheme.onSurfaceVariant,
            ),
          ),
        ),
      ],
    );
  }

  String _capitalize(String s) =>
      s.isEmpty ? s : s[0].toUpperCase() + s.substring(1);

  Widget _buildLiveDataCard() {
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                const Icon(Icons.speed),
                const SizedBox(width: 8),
                Text(
                  'Live Data',
                  style: Theme.of(context).textTheme.titleMedium,
                ),
                const Spacer(),
                Switch(
                  value: _polling,
                  onChanged: _initialized ? _togglePolling : null,
                ),
              ],
            ),
            const SizedBox(height: 8),
            if (_live.isEmpty)
              const Text('No live data. Enable polling or refresh.')
            else
              GridView.count(
                crossAxisCount: 2,
                shrinkWrap: true,
                physics: const NeverScrollableScrollPhysics(),
                mainAxisSpacing: 12,
                crossAxisSpacing: 12,
                childAspectRatio: 1.7,
                children: _live.map(_buildStatTile).toList(),
              ),
            Align(
              alignment: Alignment.centerRight,
              child: TextButton.icon(
                onPressed: (_initialized && !_busy) ? _refreshLive : null,
                icon: const Icon(Icons.refresh),
                label: const Text('Refresh'),
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildLogCard() {
    final theme = Theme.of(context);
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text('AT log', style: theme.textTheme.titleSmall),
            const SizedBox(height: 8),
            SizedBox(
              height: 140,
              child: _log.isEmpty
                  ? const Center(child: Text('Log will appear here…'))
                  : ListView.builder(
                      itemCount: _log.length,
                      itemBuilder: (context, index) => Text(
                        _log[index],
                        style: const TextStyle(
                          fontFamily: 'monospace',
                          fontSize: 12,
                        ),
                      ),
                    ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildStatTile(PidReading reading) {
    final theme = Theme.of(context);
    final spec = reading.spec;
    final max = _maxFor(spec.pid);
    final fraction = max == 0 ? 0.0 : (reading.value / max).clamp(0.0, 1.0);
    return Container(
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: theme.colorScheme.surfaceContainerHighest,
        borderRadius: BorderRadius.circular(12),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        mainAxisAlignment: MainAxisAlignment.spaceBetween,
        children: [
          Text(spec.name, style: theme.textTheme.bodySmall),
          Text(
            '${reading.value.toStringAsFixed(spec.pid == '010C' ? 0 : 1)} ${spec.unit}',
            style: theme.textTheme.titleMedium?.copyWith(
              fontWeight: FontWeight.bold,
            ),
          ),
          ClipRRect(
            borderRadius: BorderRadius.circular(4),
            child: LinearProgressIndicator(
              value: fraction,
              minHeight: 6,
              backgroundColor: theme.colorScheme.surface,
            ),
          ),
        ],
      ),
    );
  }

  double _maxFor(String pid) {
    switch (pid) {
      case '010C':
        return 8000; // RPM
      case '010D':
        return 220; // km/h
      case '0105':
        return 120; // °C
      case '0104':
        return 100; // %
      case '012F':
        return 100; // %
      case '015E':
        return 40; // L/h
      case 'DERIVED_KM_L':
        return 30; // km/l
      default:
        return 0;
    }
  }

  Color _severityColor(String severity) => severityColor(severity);
}
