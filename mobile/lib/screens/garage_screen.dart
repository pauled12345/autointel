import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../models/vehicle.dart';
import '../providers/vehicle_provider.dart';
import '../widgets/load_state.dart';
import 'diagnostics_screen.dart';

class GarageScreen extends StatelessWidget {
  const GarageScreen({super.key});

  @override
  Widget build(BuildContext context) {
    final provider = context.watch<VehicleProvider>();
    final vehicles = provider.vehicles;

    final Widget body;
    if (vehicles.isNotEmpty) {
      body = ListView.builder(
        padding: const EdgeInsets.all(16),
        itemCount: vehicles.length,
        itemBuilder: (context, index) => _VehicleCard(vehicle: vehicles[index]),
      );
    } else if (provider.loading) {
      body = const LoadingView();
    } else if (provider.loadError != null) {
      body = LoadErrorView(
        message: provider.loadError!,
        onRetry: provider.load,
      );
    } else {
      body = const _EmptyState();
    }

    return Scaffold(
      appBar: AppBar(title: const Text('Garage')),
      body: body,
      floatingActionButton: FloatingActionButton.extended(
        onPressed: () => showDialog<void>(
          context: context,
          builder: (_) => AddVehicleDialog(onSave: provider.addVehicle),
        ),
        icon: const Icon(Icons.add),
        label: const Text('Add Vehicle'),
      ),
    );
  }
}

/// Stays open until the server has saved the car, so a failed save keeps
/// what the driver typed and says why.
class AddVehicleDialog extends StatefulWidget {
  /// Returns null on success, else a message to show.
  final Future<String?> Function(Vehicle draft) onSave;

  const AddVehicleDialog({super.key, required this.onSave});

  @override
  State<AddVehicleDialog> createState() => _AddVehicleDialogState();
}

class _AddVehicleDialogState extends State<AddVehicleDialog> {
  final _make = TextEditingController();
  final _model = TextEditingController();
  final _year = TextEditingController();
  final _nickname = TextEditingController();
  bool _saving = false;
  String? _error;

  @override
  void dispose() {
    _make.dispose();
    _model.dispose();
    _year.dispose();
    _nickname.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    final nickname = _nickname.text.trim();
    final draft = Vehicle(
      id: '', // the server assigns it
      make: _make.text.trim().isEmpty ? 'Unknown' : _make.text.trim(),
      model: _model.text.trim().isEmpty ? 'Vehicle' : _model.text.trim(),
      year: int.tryParse(_year.text.trim()) ?? DateTime.now().year,
      nickname: nickname.isEmpty ? null : nickname,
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

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      title: const Text('Add Vehicle'),
      content: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            TextField(
              controller: _make,
              enabled: !_saving,
              decoration: const InputDecoration(labelText: 'Make'),
              textCapitalization: TextCapitalization.words,
            ),
            TextField(
              controller: _model,
              enabled: !_saving,
              decoration: const InputDecoration(labelText: 'Model'),
              textCapitalization: TextCapitalization.words,
            ),
            TextField(
              controller: _year,
              enabled: !_saving,
              decoration: const InputDecoration(labelText: 'Year'),
              keyboardType: TextInputType.number,
            ),
            TextField(
              controller: _nickname,
              enabled: !_saving,
              decoration: const InputDecoration(
                labelText: 'Nickname (optional)',
              ),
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
}

class _VehicleCard extends StatelessWidget {
  final Vehicle vehicle;
  const _VehicleCard({required this.vehicle});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Card(
      margin: const EdgeInsets.only(bottom: 12),
      child: ListTile(
        contentPadding: const EdgeInsets.symmetric(
          horizontal: 16,
          vertical: 12,
        ),
        leading: CircleAvatar(
          backgroundColor: theme.colorScheme.primaryContainer,
          child: Icon(
            Icons.directions_car,
            color: theme.colorScheme.onPrimaryContainer,
          ),
        ),
        title: Text(
          vehicle.nickname ??
              '${vehicle.year} ${vehicle.make} ${vehicle.model}',
          style: const TextStyle(fontWeight: FontWeight.w600),
        ),
        subtitle: Text('${vehicle.make} ${vehicle.model} · ${vehicle.year}'),
        trailing: const Icon(Icons.chevron_right),
        onTap: () => Navigator.push(
          context,
          MaterialPageRoute(
            builder: (_) =>
                DiagnosticsScreen(vehicleId: vehicle.id, autoRun: true),
          ),
        ),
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
            Icons.garage,
            size: 64,
            color: theme.colorScheme.onSurfaceVariant,
          ),
          const SizedBox(height: 16),
          Text('No vehicles yet', style: theme.textTheme.titleMedium),
          const SizedBox(height: 8),
          Text(
            'Tap "Add Vehicle" to get started.',
            style: theme.textTheme.bodyMedium?.copyWith(
              color: theme.colorScheme.onSurfaceVariant,
            ),
          ),
        ],
      ),
    );
  }
}
