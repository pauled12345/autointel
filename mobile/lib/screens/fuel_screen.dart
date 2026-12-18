import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../models/fuel_log.dart';
import '../providers/vehicle_provider.dart';
import '../services/data_repository.dart';
import '../utils/format.dart';
import '../widgets/load_state.dart';

class FuelScreen extends StatefulWidget {
  /// Injectable data layer (for tests). Defaults to a real [DataRepository].
  final DataRepository? repository;

  const FuelScreen({super.key, this.repository});

  @override
  State<FuelScreen> createState() => _FuelScreenState();
}

class _FuelScreenState extends State<FuelScreen> {
  late final DataRepository _repo = widget.repository ?? DataRepository();
  List<FuelLog> _logs = [];
  String? _loadedForVehicleId;
  bool _loading = false;
  String? _loadError;

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    final vehicles = context.watch<VehicleProvider>().vehicles;
    final id = vehicles.isNotEmpty ? vehicles.first.id : null;
    if (id != null && id != _loadedForVehicleId) {
      _loadedForVehicleId = id;
      _fetch(id);
    }
  }

  /// Called from didChangeDependencies (no setState: a build follows) and
  /// from Retry (via [_retry]).
  Future<void> _fetch(String vehicleId) async {
    _loading = true;
    _loadError = null;
    try {
      final logs = await _repo.fetchFuel(vehicleId);
      if (mounted && vehicleId == _loadedForVehicleId) {
        setState(() => _logs = logs);
      }
    } on DataException catch (e) {
      if (mounted && vehicleId == _loadedForVehicleId) {
        setState(() => _loadError = e.message);
      }
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  void _retry(String vehicleId) {
    setState(() {
      _loading = true;
      _loadError = null;
    });
    _fetch(vehicleId);
  }

  Future<void> _showAddFill() async {
    final vehicleId = _loadedForVehicleId;
    if (vehicleId == null) return;
    await showDialog<void>(
      context: context,
      builder: (_) => AddFillDialog(onSave: (draft) => _save(vehicleId, draft)),
    );
  }

  /// Returns null on success, else a message for the dialog to show.
  Future<String?> _save(String vehicleId, FuelLog draft) async {
    try {
      final created = await _repo.createFuel(vehicleId, draft);
      if (mounted && vehicleId == _loadedForVehicleId) {
        setState(() => _logs = [created, ..._logs]);
      }
      return null;
    } on DataException catch (e) {
      return e.message;
    }
  }

  Widget? _placeholder() {
    if (_logs.isNotEmpty) return null;
    if (_loading) return const LoadingView();
    final vehicleId = _loadedForVehicleId;
    if (_loadError != null && vehicleId != null) {
      return LoadErrorView(
        message: _loadError!,
        onRetry: () => _retry(vehicleId),
      );
    }
    return const _EmptyState();
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final totalLiters = _logs.fold<double>(0, (sum, f) => sum + f.liters);
    final totalCost = _logs.fold<double>(0, (sum, f) => sum + f.totalCost);
    final economyKml = averageFuelEconomyKml(_logs);

    return Scaffold(
      appBar: AppBar(
        title: const Text('Fuel'),
        actions: [
          IconButton(
            onPressed: _loadedForVehicleId == null ? null : _showAddFill,
            icon: const Icon(Icons.add),
            tooltip: 'Log Fill-up',
          ),
        ],
      ),
      body:
          _placeholder() ??
          ListView(
            padding: const EdgeInsets.all(16),
            children: [
              _SummaryCard(
                totalLiters: totalLiters,
                totalCost: totalCost,
                economyKml: economyKml,
              ),
              const SizedBox(height: 16),
              Text('Recent fills', style: theme.textTheme.titleMedium),
              const SizedBox(height: 8),
              for (final log in _logs)
                Card(
                  margin: const EdgeInsets.only(bottom: 8),
                  child: ListTile(
                    leading: const Icon(Icons.local_gas_station),
                    title: Text(formatDate(log.date)),
                    subtitle: Text(
                      '${formatKm(log.odometerKm)} · ${log.liters.toStringAsFixed(1)} L',
                    ),
                    trailing: Text(
                      formatMoney(log.totalCost),
                      style: theme.textTheme.titleSmall,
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
    final theme = Theme.of(context);
    return Center(
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(
            Icons.local_gas_station_outlined,
            size: 64,
            color: theme.colorScheme.onSurfaceVariant,
          ),
          const SizedBox(height: 16),
          Text('No fuel logs yet', style: theme.textTheme.titleMedium),
          const SizedBox(height: 8),
          Text(
            'Add your first fill-up to start tracking economy.',
            style: theme.textTheme.bodyMedium?.copyWith(
              color: theme.colorScheme.onSurfaceVariant,
            ),
          ),
        ],
      ),
    );
  }
}

class _SummaryCard extends StatelessWidget {
  final double totalLiters;
  final double totalCost;
  final double economyKml;

  const _SummaryCard({
    required this.totalLiters,
    required this.totalCost,
    required this.economyKml,
  });

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Container(
      padding: const EdgeInsets.all(20),
      decoration: BoxDecoration(
        gradient: LinearGradient(
          colors: [
            theme.colorScheme.primary,
            theme.colorScheme.primaryContainer,
          ],
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
        ),
        borderRadius: BorderRadius.circular(20),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            'Average economy',
            style: theme.textTheme.bodyMedium?.copyWith(
              color: theme.colorScheme.onPrimary.withOpacity(0.9),
            ),
          ),
          const SizedBox(height: 4),
          Text(
            economyKml == 0
                ? '— km/l'
                : '${economyKml.toStringAsFixed(1)} km/l',
            style: theme.textTheme.headlineMedium?.copyWith(
              fontWeight: FontWeight.bold,
              color: theme.colorScheme.onPrimary,
            ),
          ),
          const SizedBox(height: 16),
          Row(
            children: [
              Expanded(
                child: _SummaryStat(
                  label: 'Total fuel',
                  value: '${totalLiters.toStringAsFixed(1)} L',
                  color: theme.colorScheme.onPrimary,
                ),
              ),
              Expanded(
                child: _SummaryStat(
                  label: 'Total spend',
                  value: formatMoney(totalCost),
                  color: theme.colorScheme.onPrimary,
                ),
              ),
            ],
          ),
        ],
      ),
    );
  }
}

class _SummaryStat extends StatelessWidget {
  final String label;
  final String value;
  final Color color;

  const _SummaryStat({
    required this.label,
    required this.value,
    required this.color,
  });

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          value,
          style: theme.textTheme.titleMedium?.copyWith(
            fontWeight: FontWeight.bold,
            color: color,
          ),
        ),
        Text(
          label,
          style: theme.textTheme.bodySmall?.copyWith(
            color: color.withOpacity(0.8),
          ),
        ),
      ],
    );
  }
}

/// Stays open until the server has saved the fill-up, so a failed save keeps
/// what the driver typed and says why.
class AddFillDialog extends StatefulWidget {
  /// Returns null on success, else a message to show.
  final Future<String?> Function(FuelLog draft) onSave;

  const AddFillDialog({super.key, required this.onSave});

  @override
  State<AddFillDialog> createState() => _AddFillDialogState();
}

class _AddFillDialogState extends State<AddFillDialog> {
  final _formKey = GlobalKey<FormState>();
  final _liters = TextEditingController();
  final _cost = TextEditingController();
  final _odometer = TextEditingController();
  DateTime _date = DateTime.now();
  bool _saving = false;
  String? _error;

  @override
  void dispose() {
    _liters.dispose();
    _cost.dispose();
    _odometer.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      title: const Text('Log Fill-up'),
      content: SingleChildScrollView(
        child: Form(
          key: _formKey,
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              TextFormField(
                controller: _liters,
                decoration: const InputDecoration(labelText: 'Litres'),
                keyboardType: const TextInputType.numberWithOptions(
                  decimal: true,
                ),
                validator: (v) {
                  final n = double.tryParse((v ?? '').trim());
                  if (n == null || n <= 0) return 'Enter litres';
                  return null;
                },
              ),
              TextFormField(
                controller: _cost,
                decoration: const InputDecoration(labelText: 'Cost (\$)'),
                keyboardType: const TextInputType.numberWithOptions(
                  decimal: true,
                ),
              ),
              TextFormField(
                controller: _odometer,
                decoration: const InputDecoration(labelText: 'Odometer (km)'),
                keyboardType: TextInputType.number,
              ),
              ListTile(
                contentPadding: EdgeInsets.zero,
                leading: const Icon(Icons.event),
                title: Text('Date: ${formatDate(_date)}'),
                onTap: _saving ? null : _pickDate,
              ),
              SaveStatus(saving: _saving, error: _error),
            ],
          ),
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
    if (!(_formKey.currentState?.validate() ?? false)) return;
    final draft = FuelLog(
      id: '', // the server assigns it
      date: _date,
      odometerKm: int.tryParse(_odometer.text.trim()) ?? 0,
      liters: double.tryParse(_liters.text.trim()) ?? 0,
      totalCost: double.tryParse(_cost.text.trim()) ?? 0,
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
