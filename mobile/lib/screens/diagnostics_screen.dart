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
import '../theme/app_theme.dart';
import '../utils/severity.dart';
import '../widgets/gauge.dart';
import '../widgets/visuals.dart';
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

  /// True once the car has been asked for its codes, so an empty list can
  /// say "none stored" rather than "not read yet".
  bool _codesRead = false;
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
      _codesRead = false;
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
      _codesRead = false;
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
      setState(() {
        _codes = enriched;
        _codesRead = true;
      });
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
      body: CustomScrollView(
        slivers: [
          const PhotoSliverAppBar(
            title: 'Diagnostics',
            asset: AppImages.engineBelts,
            expandedHeight: 210,
          ),
          SliverPadding(
            padding: const EdgeInsets.fromLTRB(16, 16, 16, 32),
            sliver: SliverList.list(
              children: [
                _buildAdapterCard(),
                const SizedBox(height: 12),
                _buildActionsCard(),
                const SizedBox(height: 28),
                _buildFaultCodesCard(),
                const SizedBox(height: 28),
                _buildLiveDataCard(),
                const SizedBox(height: 20),
                _buildLogCard(),
              ],
            ),
          ),
        ],
      ),
    );
  }

  /// The connection lamp: pulsing amber while working, green once the
  /// adapter is talking to the car, red when something went wrong.
  Color get _statusColor {
    if (_initialized) return AppColors.green;
    if (_busy) return AppColors.amber;
    const failures = {
      'Connection failed',
      'Permission denied',
      'No adapter found',
      'No adapter selected',
    };
    return failures.contains(_status) ? AppColors.red : AppColors.muted;
  }

  Widget _buildAdapterCard() {
    final theme = Theme.of(context);
    return Panel(
      padding: const EdgeInsets.fromLTRB(16, 14, 12, 14),
      child: Row(
        children: [
          StatusLamp(
            color: _statusColor,
            size: 12,
            pulse: _busy && !_initialized,
          ),
          const SizedBox(width: 14),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                AnimatedSwitcher(
                  duration: const Duration(milliseconds: 200),
                  layoutBuilder: (current, previous) => Stack(
                    alignment: Alignment.centerLeft,
                    children: [...previous, ?current],
                  ),
                  child: Text(
                    _status,
                    key: ValueKey(_status),
                    style: theme.textTheme.titleSmall,
                  ),
                ),
                const SizedBox(height: 2),
                Text(
                  'Paired Bluetooth Classic (SPP) ELM327 adapter',
                  style: theme.textTheme.bodySmall?.copyWith(
                    color: AppColors.muted,
                  ),
                ),
              ],
            ),
          ),
          const SizedBox(width: 8),
          _initialized
              ? TextButton(
                  onPressed: _busy ? null : _disconnect,
                  child: const Text('Disconnect'),
                )
              : OutlinedButton(
                  style: OutlinedButton.styleFrom(
                    minimumSize: const Size(0, 44),
                    padding: const EdgeInsets.symmetric(horizontal: 14),
                  ),
                  onPressed: _busy ? null : _connectAndInit,
                  child: const Text('Connect & Init'),
                ),
        ],
      ),
    );
  }

  Widget _buildActionsCard() {
    final enabled = _initialized && !_busy;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        FilledButton.icon(
          onPressed: _busy ? null : _runFullDiagnostic,
          icon: _busy
              ? const SizedBox(
                  width: 18,
                  height: 18,
                  child: CircularProgressIndicator(
                    strokeWidth: 2.2,
                    color: AppColors.muted,
                  ),
                )
              : const Icon(Icons.play_arrow_rounded),
          label: const Text('Run Full Diagnostic'),
        ),
        const SizedBox(height: 10),
        Row(
          children: [
            Expanded(
              child: OutlinedButton.icon(
                onPressed: enabled ? _readCodes : null,
                icon: const Icon(Icons.manage_search_rounded),
                label: const Text('Read Codes'),
              ),
            ),
            const SizedBox(width: 10),
            Expanded(
              child: OutlinedButton.icon(
                onPressed: enabled && _codes.isNotEmpty ? _clearCodes : null,
                icon: const Icon(Icons.cleaning_services_outlined),
                label: const Text('Clear Codes'),
              ),
            ),
          ],
        ),
      ],
    );
  }

  Widget _buildFaultCodesCard() {
    final theme = Theme.of(context);
    final Widget content;
    if (_codes.isNotEmpty) {
      content = Column(
        key: ValueKey(_codes.map((c) => c.code).join()),
        children: [
          for (final dtc in _codes) ...[
            _buildCodeTile(dtc),
            const SizedBox(height: 10),
          ],
        ],
      );
    } else if (_codesRead) {
      content = Panel(
        key: const ValueKey('none'),
        borderColor: AppColors.green.withValues(alpha: 0.35),
        child: Row(
          children: [
            const StatusLamp(color: AppColors.green),
            const SizedBox(width: 14),
            Expanded(
              child: Text(
                'No fault codes stored. The engine computer has nothing to report.',
                style: theme.textTheme.bodyMedium,
              ),
            ),
          ],
        ),
      );
    } else {
      content = Panel(
        key: const ValueKey('unread'),
        child: Text(
          'No codes loaded. Tap "Read Codes".',
          style: theme.textTheme.bodyMedium?.copyWith(color: AppColors.muted),
        ),
      );
    }
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        SectionHeader(
          title: 'Fault Codes (${_codes.length})',
          trailing: _codes.isEmpty ? null : _worstSeverityChip(),
        ),
        AnimatedSwitcher(
          duration: const Duration(milliseconds: 280),
          switchInCurve: Curves.easeOutCubic,
          transitionBuilder: (child, animation) => FadeTransition(
            opacity: animation,
            child: SizeTransition(sizeFactor: animation, child: child),
          ),
          child: content,
        ),
      ],
    );
  }

  /// The most serious code sets the overall verdict, like the worst lamp on
  /// a dashboard.
  Widget _worstSeverityChip() {
    const order = ['critical', 'high', 'medium', 'low'];
    int rank(String s) {
      final i = order.indexOf(s);
      return i < 0 ? order.length : i;
    }

    final worst = _codes
        .map((c) => c.severity.toLowerCase())
        .reduce((a, b) => rank(a) <= rank(b) ? a : b);
    final label = switch (worst) {
      'critical' || 'high' => 'Get it checked soon',
      'medium' => 'Check when you can',
      _ => 'Minor',
    };
    final color = _severityColor(worst);
    return Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        StatusLamp(color: color, size: 8),
        const SizedBox(width: 8),
        Text(
          label,
          style: Theme.of(context).textTheme.bodySmall?.copyWith(
            color: color,
            fontWeight: FontWeight.w600,
          ),
        ),
      ],
    );
  }

  Widget _buildCodeTile(Dtc dtc) {
    final theme = Theme.of(context);
    final color = _severityColor(dtc.severity);
    return PressScale(
      semanticLabel: '${dtc.code}, ${dtc.severity} severity. Show explanation',
      onTap: () => _showExplanation(dtc),
      child: Container(
        decoration: BoxDecoration(
          color: AppColors.panel,
          borderRadius: BorderRadius.circular(AppRadii.panel),
          border: Border.all(color: color.withValues(alpha: 0.35)),
        ),
        padding: const EdgeInsets.fromLTRB(16, 14, 12, 14),
        child: ExcludeSemantics(
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(
                      children: [
                        Text(
                          dtc.code,
                          style: AppText.readout.copyWith(fontSize: 30),
                        ),
                        const SizedBox(width: 12),
                        StatusLamp(color: color, size: 9),
                        const SizedBox(width: 6),
                        Text(
                          _capitalize(dtc.severity),
                          style: theme.textTheme.bodySmall?.copyWith(
                            color: color,
                            fontWeight: FontWeight.w700,
                          ),
                        ),
                      ],
                    ),
                    const SizedBox(height: 6),
                    Text(
                      dtc.explanation ?? dtc.description,
                      maxLines: 2,
                      overflow: TextOverflow.ellipsis,
                      style: theme.textTheme.bodyMedium?.copyWith(
                        color: AppColors.text.withValues(alpha: 0.85),
                      ),
                    ),
                  ],
                ),
              ),
              const Padding(
                padding: EdgeInsets.only(top: 6),
                child: Icon(
                  Icons.chevron_right_rounded,
                  color: AppColors.muted,
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }

  void _showExplanation(Dtc dtc) {
    final diagnosis = dtc.diagnosis;
    final theme = Theme.of(context);
    showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      useSafeArea: true,
      builder: (context) => DraggableScrollableSheet(
        expand: false,
        initialChildSize: 0.8,
        minChildSize: 0.4,
        maxChildSize: 0.95,
        builder: (context, scroll) => Column(
          children: [
            Expanded(
              child: ListView(
                controller: scroll,
                padding: const EdgeInsets.fromLTRB(24, 0, 24, 16),
                children: [
                  Row(
                    children: [
                      const Icon(
                        Icons.auto_awesome_rounded,
                        color: AppColors.amber,
                        size: 20,
                      ),
                      const SizedBox(width: 8),
                      Text(
                        'AI explanation',
                        style: theme.textTheme.bodyMedium?.copyWith(
                          color: AppColors.amber,
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: 6),
                  Text(dtc.code, style: AppText.readout.copyWith(fontSize: 52)),
                  const SizedBox(height: 12),
                  Wrap(
                    spacing: 8,
                    runSpacing: 8,
                    children: [
                      _severityBadge(dtc.severity),
                      if (diagnosis != null) _confidenceBadge(diagnosis),
                    ],
                  ),
                  const SizedBox(height: 20),
                  _sectionTitle(context, 'What it means'),
                  Text(
                    diagnosis?.plainExplanation.isNotEmpty == true
                        ? diagnosis!.plainExplanation
                        : (dtc.description.isNotEmpty
                              ? dtc.description
                              : 'No explanation available.'),
                    style: theme.textTheme.bodyLarge,
                  ),
                  if (diagnosis != null && diagnosis.symptoms.isNotEmpty) ...[
                    const SizedBox(height: 20),
                    _sectionTitle(context, 'Symptoms'),
                    ...diagnosis.symptoms.map(_bullet),
                  ],
                  if (diagnosis != null &&
                      diagnosis.likelyCauses.isNotEmpty) ...[
                    const SizedBox(height: 20),
                    _sectionTitle(context, 'Likely causes'),
                    ...diagnosis.likelyCauses.map(_bullet),
                  ],
                  if (diagnosis != null &&
                      diagnosis.recommendedAction.isNotEmpty) ...[
                    const SizedBox(height: 20),
                    _sectionTitle(context, 'What to do'),
                    Panel(
                      color: AppColors.amber.withValues(alpha: 0.08),
                      borderColor: AppColors.amber.withValues(alpha: 0.3),
                      child: Text(
                        diagnosis.recommendedAction,
                        style: theme.textTheme.bodyLarge,
                      ),
                    ),
                  ],
                  if (diagnosis != null) ...[
                    const SizedBox(height: 20),
                    Row(
                      children: [
                        Expanded(
                          child: _factTile(
                            'Difficulty',
                            _capitalize(diagnosis.repairDifficulty),
                          ),
                        ),
                        if (diagnosis.estimatedCost.isNotEmpty) ...[
                          const SizedBox(width: 10),
                          Expanded(
                            child: _factTile(
                              'Est. cost',
                              diagnosis.estimatedCost,
                            ),
                          ),
                        ],
                      ],
                    ),
                  ],
                  if (diagnosis != null) ...[
                    const SizedBox(height: 20),
                    _sourcesSection(context, diagnosis),
                  ],
                  if (diagnosis?.limitMessage != null) ...[
                    const SizedBox(height: 16),
                    Text(
                      '${diagnosis!.limitMessage} This is the verified database answer.',
                      style: theme.textTheme.bodySmall,
                    ),
                  ],
                  if (diagnosis != null && diagnosis.isFree) ...[
                    const SizedBox(height: 16),
                    OutlinedButton.icon(
                      icon: const Icon(Icons.auto_awesome_rounded),
                      label: const Text('Explain this for my car (Pro)'),
                      onPressed: () {
                        Navigator.pop(context);
                        Navigator.push(
                          this.context,
                          MaterialPageRoute(
                            builder: (_) => const PaywallScreen(),
                          ),
                        );
                      },
                    ),
                  ],
                  const SizedBox(height: 20),
                  _disclaimerNote(context),
                ],
              ),
            ),
            SafeArea(
              top: false,
              child: Padding(
                padding: const EdgeInsets.fromLTRB(24, 8, 24, 12),
                child: Row(
                  children: [
                    Expanded(
                      child: OutlinedButton(
                        onPressed: () => Navigator.pop(context),
                        child: const Text('Close'),
                      ),
                    ),
                    const SizedBox(width: 10),
                    Expanded(
                      flex: 2,
                      child: FilledButton.icon(
                        icon: const Icon(Icons.forum_outlined),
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
                        label: const Text('Discuss with AI'),
                      ),
                    ),
                  ],
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _factTile(String label, String value) {
    final theme = Theme.of(context);
    return Container(
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
        color: AppColors.raised,
        borderRadius: BorderRadius.circular(AppRadii.control),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            label,
            style: theme.textTheme.bodySmall?.copyWith(color: AppColors.muted),
          ),
          const SizedBox(height: 2),
          Text(value, style: theme.textTheme.titleMedium),
        ],
      ),
    );
  }

  Widget _severityBadge(String severity) {
    final color = _severityColor(severity);
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.14),
        borderRadius: BorderRadius.circular(999),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          StatusLamp(color: color, size: 8),
          const SizedBox(width: 8),
          Text(
            'Severity: ${_capitalize(severity)}',
            style: TextStyle(color: color, fontWeight: FontWeight.w700),
          ),
        ],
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
      'high' => (
        AppColors.green,
        Icons.verified_rounded,
        'Verified, high confidence',
      ),
      'medium' => (
        AppColors.blue,
        Icons.fact_check_outlined,
        'Verified, medium confidence',
      ),
      _ => (
        AppColors.muted,
        Icons.help_outline_rounded,
        'Unverified, low confidence',
      ),
    };
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.14),
        borderRadius: BorderRadius.circular(999),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(icon, size: 15, color: color),
          const SizedBox(width: 6),
          Text(
            label,
            style: TextStyle(color: color, fontWeight: FontWeight.w600),
          ),
        ],
      ),
    );
  }

  Widget _sourcesSection(BuildContext context, AiDiagnosis diagnosis) {
    final muted = Theme.of(
      context,
    ).textTheme.bodySmall?.copyWith(color: AppColors.muted);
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
            padding: const EdgeInsets.only(bottom: 4),
            child: Text('[${s.id}] ${s.citation}', style: muted),
          ),
        ),
      ],
    );
  }

  Widget _sectionTitle(BuildContext context, String text) {
    return Padding(
      padding: const EdgeInsets.only(bottom: 6),
      child: Text(text, style: Theme.of(context).textTheme.titleMedium),
    );
  }

  Widget _bullet(String text) {
    return Padding(
      padding: const EdgeInsets.only(bottom: 6),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Container(
            width: 6,
            height: 6,
            margin: const EdgeInsets.only(top: 9, right: 12, left: 2),
            decoration: const BoxDecoration(
              color: AppColors.amber,
              shape: BoxShape.circle,
            ),
          ),
          Expanded(
            child: Text(text, style: Theme.of(context).textTheme.bodyLarge),
          ),
        ],
      ),
    );
  }

  Widget _disclaimerNote(BuildContext context) {
    final theme = Theme.of(context);
    return Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        const Icon(
          Icons.info_outline_rounded,
          size: 16,
          color: AppColors.muted,
        ),
        const SizedBox(width: 8),
        Expanded(
          child: Text(
            'AI-generated guidance, not a substitute for a professional '
            'mechanic. Verify before acting.',
            style: theme.textTheme.bodySmall?.copyWith(color: AppColors.muted),
          ),
        ),
      ],
    );
  }

  String _capitalize(String s) =>
      s.isEmpty ? s : s[0].toUpperCase() + s.substring(1);

  Widget _buildLiveDataCard() {
    final theme = Theme.of(context);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        SectionHeader(
          title: 'Live Data',
          padding: const EdgeInsets.fromLTRB(4, 0, 0, 6),
          trailing: Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              if (_polling) ...[
                const StatusLamp(color: AppColors.green, size: 8),
                const SizedBox(width: 8),
                Text(
                  'Streaming',
                  style: theme.textTheme.bodySmall?.copyWith(
                    color: AppColors.green,
                  ),
                ),
                const SizedBox(width: 4),
              ],
              Switch(
                value: _polling,
                onChanged: _initialized ? _togglePolling : null,
              ),
            ],
          ),
        ),
        if (_live.isEmpty)
          Panel(
            child: Text(
              'No live data. Enable polling or refresh.',
              style: theme.textTheme.bodyMedium?.copyWith(
                color: AppColors.muted,
              ),
            ),
          )
        else
          GridView.count(
            crossAxisCount: 2,
            shrinkWrap: true,
            physics: const NeverScrollableScrollPhysics(),
            mainAxisSpacing: 12,
            crossAxisSpacing: 12,
            childAspectRatio: 0.95,
            children: [
              for (final r in _live)
                LiveGauge(
                  key: ValueKey(r.spec.pid),
                  label: r.spec.name,
                  unit: r.spec.unit,
                  value: r.value,
                  max: _maxFor(r.spec.pid),
                  decimals: r.spec.pid == '010C' ? 0 : 1,
                  warnAt: _warnFor(r.spec.pid),
                  // New gauges (first data after connecting) do the
                  // ignition sweep; later readings just move the arc.
                  sweep: true,
                ),
            ],
          ),
        Align(
          alignment: Alignment.centerRight,
          child: TextButton.icon(
            onPressed: (_initialized && !_busy) ? _refreshLive : null,
            icon: const Icon(Icons.refresh_rounded),
            label: const Text('Refresh'),
          ),
        ),
      ],
    );
  }

  Widget _buildLogCard() {
    final theme = Theme.of(context);
    return Panel(
      padding: EdgeInsets.zero,
      child: Theme(
        data: theme.copyWith(dividerColor: Colors.transparent),
        child: ExpansionTile(
          shape: const RoundedRectangleBorder(),
          tilePadding: const EdgeInsets.symmetric(horizontal: 16),
          leading: const Icon(Icons.terminal_rounded, color: AppColors.muted),
          title: Text('AT log', style: theme.textTheme.titleSmall),
          subtitle: Text(
            _log.isEmpty
                ? 'Adapter commands and replies'
                : '${_log.length} lines',
            style: theme.textTheme.bodySmall?.copyWith(color: AppColors.muted),
          ),
          children: [
            Container(
              height: 180,
              width: double.infinity,
              margin: const EdgeInsets.fromLTRB(12, 0, 12, 12),
              padding: const EdgeInsets.all(12),
              decoration: BoxDecoration(
                color: AppColors.ink,
                borderRadius: BorderRadius.circular(AppRadii.control),
              ),
              child: _log.isEmpty
                  ? const Center(child: Text('Log will appear here…'))
                  : ListView.builder(
                      itemCount: _log.length,
                      itemBuilder: (context, index) => Text(
                        _log[index],
                        style: const TextStyle(
                          fontFamily: 'monospace',
                          fontSize: 12,
                          height: 1.5,
                          color: AppColors.muted,
                        ),
                      ),
                    ),
            ),
          ],
        ),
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

  /// Where a reading turns red: near the rev limit, or an engine running hot.
  double? _warnFor(String pid) => switch (pid) {
    '010C' => 6000,
    '0105' => 108,
    _ => null,
  };

  Color _severityColor(String severity) => severityColor(severity);
}
