import 'package:flutter/material.dart';

import '../services/obd_service.dart';
import '../services/obd/obd_transport.dart';
import '../theme/app_theme.dart';
import '../utils/bluetooth_permissions.dart';
import '../widgets/visuals.dart';

/// Discover a paired ELM327 adapter, connect, and run the AT init sequence,
/// showing every command and response in a live log.
class ConnectionScreen extends StatefulWidget {
  const ConnectionScreen({super.key});

  @override
  State<ConnectionScreen> createState() => _ConnectionScreenState();
}

class _ConnectionScreenState extends State<ConnectionScreen> {
  final ObdService _obd = ObdService();
  final List<String> _log = [];
  final ScrollController _logScroll = ScrollController();

  List<ObdDevice> _devices = [];
  ObdDevice? _selected;
  bool _busy = false;
  bool _initialized = false;
  String _status = 'Not connected';

  @override
  void dispose() {
    _obd.disconnect();
    _logScroll.dispose();
    super.dispose();
  }

  void _append(String line) {
    if (!mounted) return;
    setState(() => _log.add(line));
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (_logScroll.hasClients) {
        _logScroll.animateTo(
          _logScroll.position.maxScrollExtent,
          duration: const Duration(milliseconds: 200),
          curve: Curves.easeOut,
        );
      }
    });
  }

  void _setStatus(String value) {
    if (mounted) setState(() => _status = value);
  }

  Future<void> _scan() async {
    setState(() {
      _busy = true;
      _log.clear();
      _initialized = false;
      _status = 'Scanning…';
    });
    try {
      final granted = await ensureBluetoothPermissions();
      if (!granted) {
        _append('Bluetooth permission denied');
        _setStatus('Permission denied');
        return;
      }
      final devices = await _obd.scanForAdapters();
      setState(() {
        _devices = devices;
        _selected = devices.isEmpty ? null : devices.first;
      });
      _append('Scan: ${devices.length} paired adapter(s) found');
      _setStatus(
        devices.isEmpty ? 'No paired adapters found' : 'Ready to connect',
      );
    } catch (error) {
      _append('Scan error: $error');
      _setStatus('Scan failed');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _connectAndInitialize() async {
    final device = _selected;
    if (device == null) return;
    setState(() {
      _busy = true;
      _log.clear();
      _initialized = false;
      _status = 'Connecting to ${device.name}…';
    });
    try {
      final granted = await ensureBluetoothPermissions();
      if (!granted) {
        _append('Bluetooth permission denied');
        _setStatus('Permission denied');
        return;
      }
      await _obd.connect(device, onLog: _append);
      _append('Connected to ${device.name}');
      _setStatus(
        'Initialising adapter and detecting the vehicle protocol (up to 20 s)…',
      );
      final result = await _obd.initialize();
      _append('Init complete → $result');
      _setStatus('Initialized');
      setState(() => _initialized = true);
    } catch (error) {
      _append('Error: $error');
      _setStatus('Connection failed');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _disconnect() async {
    await _obd.disconnect();
    _append('Disconnected');
    setState(() {
      _initialized = false;
      _status = 'Not connected';
    });
  }

  Color get _lampColor {
    if (_initialized) return AppColors.green;
    if (_busy) return AppColors.amber;
    if (_status.contains('failed') ||
        _status.contains('denied') ||
        _status.startsWith('No ')) {
      return AppColors.red;
    }
    return AppColors.muted;
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final top = MediaQuery.paddingOf(context).top;
    return Scaffold(
      extendBodyBehindAppBar: true,
      appBar: AppBar(
        backgroundColor: Colors.transparent,
        title: const Text('OBD-II Connection'),
      ),
      body: ListView(
        padding: EdgeInsets.zero,
        children: [
          SizedBox(
            height: 150 + top,
            child: const PhotoBackdrop(
              asset: AppImages.dashControls,
              scrimReach: 0.9,
              dim: 0.3,
              topShade: true,
            ),
          ),
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 4, 16, 24),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                if (_devices.isEmpty && !_initialized) ...[
                  const _PairingSteps(),
                  const SizedBox(height: 16),
                ],
                Row(
                  children: [
                    Expanded(
                      child: OutlinedButton.icon(
                        onPressed: _busy ? null : _scan,
                        icon: const Icon(Icons.bluetooth_searching_rounded),
                        label: const Text('Scan'),
                      ),
                    ),
                    const SizedBox(width: 12),
                    Expanded(
                      child: FilledButton.icon(
                        onPressed: (_busy || _selected == null)
                            ? null
                            : _connectAndInitialize,
                        icon: const Icon(Icons.link_rounded),
                        label: const Text('Connect & Init'),
                      ),
                    ),
                  ],
                ),
                if (_devices.isNotEmpty) ...[
                  const SizedBox(height: 12),
                  DropdownButtonFormField<ObdDevice>(
                    initialValue: _selected,
                    decoration: const InputDecoration(
                      labelText: 'Adapter',
                      prefixIcon: Icon(Icons.memory_rounded),
                    ),
                    items: _devices
                        .map(
                          (d) => DropdownMenuItem(
                            value: d,
                            child: Text(d.toString()),
                          ),
                        )
                        .toList(),
                    onChanged: _busy
                        ? null
                        : (d) => setState(() => _selected = d),
                  ),
                ],
                const SizedBox(height: 12),
                Panel(
                  padding: const EdgeInsets.fromLTRB(16, 12, 8, 12),
                  child: Row(
                    children: [
                      StatusLamp(color: _lampColor, size: 12, pulse: _busy),
                      const SizedBox(width: 14),
                      Expanded(
                        child: Text(_status, style: theme.textTheme.titleSmall),
                      ),
                      if (_obd.isConnected)
                        TextButton(
                          onPressed: _busy ? null : _disconnect,
                          child: const Text('Disconnect'),
                        ),
                    ],
                  ),
                ),
                const SizedBox(height: 16),
                SectionHeader(
                  title: 'AT log',
                  padding: const EdgeInsets.fromLTRB(4, 0, 0, 4),
                  trailing: _log.isEmpty
                      ? null
                      : TextButton(
                          onPressed: () => setState(_log.clear),
                          child: const Text('Clear'),
                        ),
                ),
                SizedBox(
                  height: 300,
                  child: Container(
                    width: double.infinity,
                    padding: const EdgeInsets.all(14),
                    decoration: BoxDecoration(
                      color: AppColors.panel,
                      borderRadius: BorderRadius.circular(AppRadii.panel),
                      border: Border.all(color: AppColors.line),
                    ),
                    child: _log.isEmpty
                        ? Center(
                            child: Text(
                              'Log will appear here…',
                              style: theme.textTheme.bodyMedium?.copyWith(
                                color: AppColors.muted,
                              ),
                            ),
                          )
                        : ListView.builder(
                            controller: _logScroll,
                            itemCount: _log.length,
                            itemBuilder: (context, index) {
                              final line = _log[index];
                              final isIncoming = line.startsWith('<');
                              return Padding(
                                padding: const EdgeInsets.symmetric(
                                  vertical: 1,
                                ),
                                child: Text(
                                  line,
                                  style: TextStyle(
                                    fontFamily: 'monospace',
                                    fontSize: 13,
                                    height: 1.45,
                                    color: isIncoming
                                        ? AppColors.amber
                                        : AppColors.text,
                                  ),
                                ),
                              );
                            },
                          ),
                  ),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

/// How to get an ELM327 adapter talking to the phone. Shown until one has
/// been found, because pairing happens outside the app.
class _PairingSteps extends StatelessWidget {
  const _PairingSteps();

  static const _steps = [
    'Plug the adapter into the OBD port, under the dashboard by the driver\'s knees.',
    'Turn the ignition on, then pair the adapter in Android Bluetooth settings. The PIN is usually 1234 or 0000.',
    'Come back here, tap Scan, then Connect & Init.',
  ];

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Column(
      children: [
        for (var i = 0; i < _steps.length; i++)
          Padding(
            padding: const EdgeInsets.only(bottom: 10),
            child: Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Container(
                  width: 26,
                  height: 26,
                  alignment: Alignment.center,
                  decoration: BoxDecoration(
                    shape: BoxShape.circle,
                    border: Border.all(
                      color: AppColors.amber.withValues(alpha: 0.6),
                    ),
                  ),
                  child: Text(
                    '${i + 1}',
                    style: theme.textTheme.bodySmall?.copyWith(
                      color: AppColors.amber,
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: Padding(
                    padding: const EdgeInsets.only(top: 3),
                    child: Text(_steps[i], style: theme.textTheme.bodyMedium),
                  ),
                ),
              ],
            ),
          ),
      ],
    );
  }
}
