import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../models/maintenance_log.dart';
import '../providers/vehicle_provider.dart';
import '../services/data_repository.dart';
import '../utils/format.dart';
import '../theme/app_theme.dart';
import '../utils/currency.dart';
import '../widgets/load_state.dart';
import '../widgets/vehicle_switcher.dart';
import '../widgets/visuals.dart';

class MaintenanceScreen extends StatefulWidget {
  /// Injectable data layer (for tests). Defaults to a real [DataRepository].
  final DataRepository? repository;

  const MaintenanceScreen({super.key, this.repository});

  @override
  State<MaintenanceScreen> createState() => _MaintenanceScreenState();
}

class _MaintenanceScreenState extends State<MaintenanceScreen> {
  late final DataRepository _repo = widget.repository ?? DataRepository();

  @override
  void initState() {
    super.initState();
    AppCurrency.code.addListener(_onCurrency);
  }

  @override
  void dispose() {
    AppCurrency.code.removeListener(_onCurrency);
    super.dispose();
  }

  // Prices are formatted while building, so redraw when the currency changes.
  void _onCurrency() => setState(() {});
  List<MaintenanceLog> _logs = [];
  String? _loadedForVehicleId;
  bool _loading = false;
  String? _loadError;

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    final id = context.watch<VehicleProvider>().selected?.id;
    if (id != null && id != _loadedForVehicleId) {
      _loadedForVehicleId = id;
      // Another car: don't show the last one's entries while this loads.
      _logs = [];
      _fetch(id);
    }
  }

  /// Called from didChangeDependencies (no setState: a build follows) and
  /// from Retry (via [_retry]).
  Future<void> _fetch(String vehicleId) async {
    _loading = true;
    _loadError = null;
    try {
      final logs = await _repo.fetchMaintenance(vehicleId);
      if (mounted && vehicleId == _loadedForVehicleId) {
        setState(() => _logs = logs);
      }
    } on DataException catch (e) {
      if (mounted && vehicleId == _loadedForVehicleId) {
        setState(() => _loadError = e.message);
      }
    } finally {
      if (mounted && vehicleId == _loadedForVehicleId) {
        setState(() => _loading = false);
      }
    }
  }

  void _retry(String vehicleId) {
    setState(() {
      _loading = true;
      _loadError = null;
    });
    _fetch(vehicleId);
  }

  Future<void> _showAddService() async {
    final vehicleId = _loadedForVehicleId;
    if (vehicleId == null) return;
    await showDialog<void>(
      context: context,
      builder: (_) =>
          AddServiceDialog(onSave: (draft) => _save(vehicleId, draft)),
    );
  }

  /// Returns null on success, else a message for the dialog to show.
  Future<String?> _save(String vehicleId, MaintenanceLog draft) async {
    try {
      final created = await _repo.createMaintenance(vehicleId, draft);
      if (mounted && vehicleId == _loadedForVehicleId) {
        setState(() => _logs = [created, ..._logs]);
      }
      return null;
    } on DataException catch (e) {
      return e.message;
    }
  }

  Widget _buildBody(ThemeData theme) {
    if (_logs.isNotEmpty) return _buildList(theme);
    if (_loading) {
      return const SliverFillRemaining(
        hasScrollBody: false,
        child: LoadingView(),
      );
    }
    final vehicleId = _loadedForVehicleId;
    if (_loadError != null && vehicleId != null) {
      return SliverFillRemaining(
        hasScrollBody: false,
        child: LoadErrorView(
          message: _loadError!,
          onRetry: () => _retry(vehicleId),
        ),
      );
    }
    return const SliverFillRemaining(
      hasScrollBody: false,
      child: _EmptyState(),
    );
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Scaffold(
      body: CustomScrollView(
        slivers: [
          PhotoSliverAppBar(
            title: 'Maintenance',
            asset: AppImages.mechanicOil,
            alignment: const Alignment(0.3, -0.2),
            caption: _logs.isEmpty
                ? null
                : Text(
                    _logs.length == 1
                        ? '1 service logged'
                        : '${_logs.length} services logged',
                  ),
            actions: [
              Padding(
                padding: const EdgeInsets.only(right: 8),
                child: GlassIconButton(
                  onPressed: _loadedForVehicleId == null
                      ? null
                      : _showAddService,
                  icon: const Icon(Icons.add_rounded),
                  tooltip: 'Log Service',
                ),
              ),
            ],
          ),
          const SliverToBoxAdapter(
            child: VehicleSwitcher(padding: EdgeInsets.fromLTRB(16, 16, 16, 0)),
          ),
          _buildBody(theme),
        ],
      ),
    );
  }

  Widget _buildList(ThemeData theme) {
    final spent = _logs.fold<double>(0, (sum, l) => sum + l.cost);
    return SliverPadding(
      padding: const EdgeInsets.fromLTRB(16, 20, 16, 32),
      sliver: SliverList.list(
        children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(4, 0, 4, 20),
            child: Row(
              crossAxisAlignment: CrossAxisAlignment.end,
              children: [
                Text(formatMoney(spent), style: AppText.readout),
                const SizedBox(width: 10),
                Padding(
                  padding: const EdgeInsets.only(bottom: 3),
                  child: Text(
                    'spent on this car',
                    style: theme.textTheme.bodyMedium?.copyWith(
                      color: AppColors.muted,
                    ),
                  ),
                ),
              ],
            ),
          ),
          for (var i = 0; i < _logs.length; i++)
            _TimelineEntry(log: _logs[i], isLast: i == _logs.length - 1),
        ],
      ),
    );
  }
}

/// One service on the timeline: a lamp on the rail (green when done, amber
/// when it's still to come) and the details beside it.
class _TimelineEntry extends StatelessWidget {
  final MaintenanceLog log;
  final bool isLast;

  const _TimelineEntry({required this.log, required this.isLast});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final lamp = log.done ? AppColors.green : AppColors.amber;
    return IntrinsicHeight(
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          SizedBox(
            width: 28,
            child: Column(
              children: [
                const SizedBox(height: 22),
                StatusLamp(color: lamp, size: 11),
                if (!isLast)
                  Expanded(
                    child: Container(
                      width: 2,
                      margin: const EdgeInsets.only(top: 6),
                      color: AppColors.line,
                    ),
                  ),
              ],
            ),
          ),
          const SizedBox(width: 8),
          Expanded(
            child: Padding(
              padding: const EdgeInsets.only(bottom: 12),
              child: Panel(
                padding: const EdgeInsets.fromLTRB(16, 14, 16, 14),
                child: Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(log.title, style: theme.textTheme.titleMedium),
                          const SizedBox(height: 4),
                          Text(
                            '${formatDate(log.date)}, at ${formatKm(log.mileageKm)}',
                            style: theme.textTheme.bodySmall?.copyWith(
                              color: AppColors.muted,
                            ),
                          ),
                          if (log.notes != null && log.notes!.isNotEmpty) ...[
                            const SizedBox(height: 8),
                            Text(log.notes!, style: theme.textTheme.bodyMedium),
                          ],
                        ],
                      ),
                    ),
                    const SizedBox(width: 12),
                    Column(
                      crossAxisAlignment: CrossAxisAlignment.end,
                      children: [
                        Text(
                          formatMoney(log.cost),
                          style: AppText.readout.copyWith(fontSize: 22),
                        ),
                        const SizedBox(height: 4),
                        Text(
                          log.done ? 'Done' : 'Scheduled',
                          style: theme.textTheme.bodySmall?.copyWith(
                            color: lamp,
                            fontWeight: FontWeight.w600,
                          ),
                        ),
                      ],
                    ),
                  ],
                ),
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class _EmptyState extends StatelessWidget {
  const _EmptyState();

  @override
  Widget build(BuildContext context) {
    return const Center(
      child: EmptyState(
        icon: Icons.build_outlined,
        title: 'No service history yet',
        message: 'Log your first service to start tracking maintenance.',
      ),
    );
  }
}

/// Stays open until the server has saved the service, so a failed save keeps
/// what the driver typed and says why.
class AddServiceDialog extends StatefulWidget {
  /// Returns null on success, else a message to show.
  final Future<String?> Function(MaintenanceLog draft) onSave;

  const AddServiceDialog({super.key, required this.onSave});

  @override
  State<AddServiceDialog> createState() => _AddServiceDialogState();
}

class _AddServiceDialogState extends State<AddServiceDialog> {
  final _cost = TextEditingController();
  final _odometer = TextEditingController();
  final _notes = TextEditingController();
  String _type = 'oil_change';
  DateTime _date = DateTime.now();
  bool _saving = false;
  String? _error;

  static const Map<String, String> _types = {
    'Oil & Filter Change': 'oil_change',
    'Tire Rotation': 'tire_rotation',
    'Brake Pad Replacement': 'brake_pads',
    'Coolant Flush': 'coolant_flush',
    'Air Filter': 'air_filter',
    'Spark Plugs': 'spark_plugs',
    'Battery': 'battery',
    'Other': 'other',
  };

  @override
  void dispose() {
    _cost.dispose();
    _odometer.dispose();
    _notes.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      title: const Text('Log Service'),
      content: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          spacing: 12,
          children: [
            DropdownButtonFormField<String>(
              initialValue: _type,
              decoration: const InputDecoration(labelText: 'Service type'),
              items: _types.entries
                  .map(
                    (e) => DropdownMenuItem(value: e.value, child: Text(e.key)),
                  )
                  .toList(),
              onChanged: (v) => setState(() => _type = v ?? 'oil_change'),
            ),
            TextField(
              controller: _odometer,
              decoration: const InputDecoration(labelText: 'Odometer (km)'),
              keyboardType: TextInputType.number,
            ),
            TextField(
              controller: _cost,
              decoration: const InputDecoration(labelText: 'Cost (\$)'),
              keyboardType: const TextInputType.numberWithOptions(
                decimal: true,
              ),
            ),
            TextField(
              controller: _notes,
              decoration: const InputDecoration(labelText: 'Notes (optional)'),
            ),
            ListTile(
              contentPadding: const EdgeInsets.symmetric(horizontal: 12),
              tileColor: AppColors.raised,
              leading: const Icon(Icons.event_rounded),
              title: Text('Date: ${formatDate(_date)}'),
              trailing: const Icon(Icons.edit_calendar_rounded, size: 20),
              onTap: _saving ? null : _pickDate,
            ),
            SaveStatus(saving: _saving, error: _error),
          ],
        ),
      ),
      actions: [
        TextButton(
          onPressed: _saving ? null : () => Navigator.pop(context),
          child: const Text('Cancel'),
        ),
        SaveButton(saving: _saving, onPressed: _save),
      ],
    );
  }

  Future<void> _pickDate() async {
    final picked = await showDatePicker(
      context: context,
      initialDate: _date,
      firstDate: DateTime(2000),
      lastDate: DateTime.now().add(const Duration(days: 365)),
    );
    if (picked != null) setState(() => _date = picked);
  }

  Future<void> _save() async {
    final draft = MaintenanceLog(
      id: '', // the server assigns it
      type: _type,
      date: _date,
      mileageKm: int.tryParse(_odometer.text.trim()) ?? 0,
      cost: double.tryParse(_cost.text.trim()) ?? 0,
      notes: _notes.text.trim().isEmpty ? null : _notes.text.trim(),
    );
    setState(() {
      _saving = true;
      _error = null;
    });
    final error = await widget.onSave(draft);
    if (!mounted) return;
    if (error == null) {
      Navigator.pop(context);
    } else {
      setState(() {
        _saving = false;
        _error = error;
      });
    }
  }
}
