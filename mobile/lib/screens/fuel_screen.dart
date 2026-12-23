import 'package:fl_chart/fl_chart.dart';
import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../models/fuel_log.dart';
import '../providers/vehicle_provider.dart';
import '../services/data_repository.dart';
import '../utils/format.dart';
import '../theme/app_theme.dart';
import '../utils/currency.dart';
import '../widgets/load_state.dart';
import '../widgets/vehicle_switcher.dart';
import '../widgets/visuals.dart';

class FuelScreen extends StatefulWidget {
  /// Injectable data layer (for tests). Defaults to a real [DataRepository].
  final DataRepository? repository;

  const FuelScreen({super.key, this.repository});

  @override
  State<FuelScreen> createState() => _FuelScreenState();
}

class _FuelScreenState extends State<FuelScreen> {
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
  List<FuelLog> _logs = [];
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
      final logs = await _repo.fetchFuel(vehicleId);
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
    final placeholder = _placeholder();

    return Scaffold(
      body: CustomScrollView(
        slivers: [
          PhotoSliverAppBar(
            title: 'Fuel',
            asset: AppImages.fuelPump,
            alignment: const Alignment(0.25, -0.1),
            actions: [
              Padding(
                padding: const EdgeInsets.only(right: 8),
                child: GlassIconButton(
                  onPressed: _loadedForVehicleId == null ? null : _showAddFill,
                  icon: const Icon(Icons.add_rounded),
                  tooltip: 'Log Fill-up',
                ),
              ),
            ],
          ),
          const SliverToBoxAdapter(
            child: VehicleSwitcher(padding: EdgeInsets.fromLTRB(16, 16, 16, 0)),
          ),
          if (placeholder != null)
            SliverFillRemaining(
              hasScrollBody: false,
              child: Center(child: placeholder),
            )
          else
            SliverPadding(
              padding: const EdgeInsets.fromLTRB(16, 20, 16, 32),
              sliver: SliverList.list(
                children: [
                  _SummaryCard(
                    totalLiters: totalLiters,
                    totalCost: totalCost,
                    economyKml: economyKml,
                    logs: _logs,
                  ),
                  const SizedBox(height: 28),
                  const SectionHeader(title: 'Recent fills'),
                  Panel(
                    padding: EdgeInsets.zero,
                    child: Column(
                      children: [
                        for (var i = 0; i < _logs.length; i++) ...[
                          if (i > 0) const Divider(indent: 16, endIndent: 16),
                          _FillRow(log: _logs[i], theme: theme),
                        ],
                      ],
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

class _FillRow extends StatelessWidget {
  final FuelLog log;
  final ThemeData theme;

  const _FillRow({required this.log, required this.theme});

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 14),
      child: Row(
        children: [
          Container(
            width: 40,
            height: 40,
            decoration: BoxDecoration(
              color: AppColors.raised,
              borderRadius: BorderRadius.circular(12),
            ),
            child: const Icon(
              Icons.local_gas_station_rounded,
              color: AppColors.amber,
              size: 20,
            ),
          ),
          const SizedBox(width: 14),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(formatDate(log.date), style: theme.textTheme.titleSmall),
                const SizedBox(height: 2),
                Text(
                  '${log.liters.toStringAsFixed(1)} L at ${formatKm(log.odometerKm)}',
                  style: theme.textTheme.bodySmall?.copyWith(
                    color: AppColors.muted,
                  ),
                ),
              ],
            ),
          ),
          Text(
            formatMoney(log.totalCost),
            style: AppText.readout.copyWith(fontSize: 20),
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
    return const EmptyState(
      icon: Icons.local_gas_station_outlined,
      title: 'No fuel logs yet',
      message: 'Add your first fill-up to start tracking economy.',
    );
  }
}

class _SummaryCard extends StatelessWidget {
  final double totalLiters;
  final double totalCost;
  final double economyKml;
  final List<FuelLog> logs;

  const _SummaryCard({
    required this.totalLiters,
    required this.totalCost,
    required this.economyKml,
    required this.logs,
  });

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Panel(
      padding: const EdgeInsets.fromLTRB(20, 20, 20, 16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            'Average economy',
            style: theme.textTheme.bodyMedium?.copyWith(color: AppColors.muted),
          ),
          const SizedBox(height: 4),
          Row(
            crossAxisAlignment: CrossAxisAlignment.baseline,
            textBaseline: TextBaseline.alphabetic,
            children: [
              Text(
                economyKml == 0 ? '—' : economyKml.toStringAsFixed(1),
                style: AppText.readout.copyWith(
                  fontSize: 64,
                  color: AppColors.amber,
                ),
              ),
              const SizedBox(width: 8),
              Text(
                'km/l',
                style: theme.textTheme.titleMedium?.copyWith(
                  color: AppColors.muted,
                ),
              ),
            ],
          ),
          if (economyKml == 0)
            Text(
              'Log two fills with odometer readings to see this.',
              style: theme.textTheme.bodySmall?.copyWith(
                color: AppColors.muted,
              ),
            ),
          if (logs.length >= 2) ...[
            const SizedBox(height: 18),
            SizedBox(height: 84, child: _LitresChart(logs: logs)),
            const SizedBox(height: 6),
            Text(
              'Litres per fill-up, oldest to newest',
              style: theme.textTheme.bodySmall?.copyWith(
                color: AppColors.muted,
              ),
            ),
          ],
          const SizedBox(height: 18),
          const Divider(),
          const SizedBox(height: 14),
          Row(
            children: [
              Expanded(
                child: _SummaryStat(
                  label: 'Total fuel',
                  value: '${totalLiters.toStringAsFixed(1)} L',
                ),
              ),
              Expanded(
                child: _SummaryStat(
                  label: 'Total spend',
                  value: formatMoney(totalCost),
                ),
              ),
            ],
          ),
        ],
      ),
    );
  }
}

/// Bars grow up from zero when the chart first appears, then stay put.
class _LitresChart extends StatefulWidget {
  final List<FuelLog> logs;

  const _LitresChart({required this.logs});

  @override
  State<_LitresChart> createState() => _LitresChartState();
}

class _LitresChartState extends State<_LitresChart> {
  bool _grown = false;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) setState(() => _grown = true);
    });
  }

  @override
  Widget build(BuildContext context) {
    final recent = (List.of(widget.logs)
      ..sort((a, b) => a.date.compareTo(b.date)));
    final shown = recent.length > 12
        ? recent.sublist(recent.length - 12)
        : recent;
    final top = shown.fold<double>(0, (m, f) => f.liters > m ? f.liters : m);
    final grown = _grown || reduceMotion(context);
    return BarChart(
      BarChartData(
        maxY: top == 0 ? 1 : top * 1.1,
        alignment: BarChartAlignment.spaceBetween,
        titlesData: const FlTitlesData(show: false),
        gridData: const FlGridData(show: false),
        borderData: FlBorderData(show: false),
        barTouchData: BarTouchData(enabled: false),
        barGroups: [
          for (var i = 0; i < shown.length; i++)
            BarChartGroupData(
              x: i,
              barRods: [
                BarChartRodData(
                  toY: grown ? shown[i].liters : 0,
                  width: 14,
                  color: i == shown.length - 1
                      ? AppColors.amber
                      : AppColors.amber.withValues(alpha: 0.35),
                  borderRadius: BorderRadius.circular(4),
                ),
              ],
            ),
        ],
      ),
      duration: const Duration(milliseconds: 700),
      curve: Curves.easeOutCubic,
    );
  }
}

class _SummaryStat extends StatelessWidget {
  final String label;
  final String value;

  const _SummaryStat({required this.label, required this.value});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(value, style: AppText.readout.copyWith(fontSize: 26)),
        const SizedBox(height: 2),
        Text(
          label,
          style: theme.textTheme.bodySmall?.copyWith(color: AppColors.muted),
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
            spacing: 12,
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
