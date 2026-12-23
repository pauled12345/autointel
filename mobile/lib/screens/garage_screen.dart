import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../models/vehicle.dart';
import '../providers/vehicle_provider.dart';
import '../theme/app_theme.dart';
import '../widgets/load_state.dart';
import '../widgets/visuals.dart';
import 'diagnostics_screen.dart';

class GarageScreen extends StatelessWidget {
  const GarageScreen({super.key});

  @override
  Widget build(BuildContext context) {
    final provider = context.watch<VehicleProvider>();
    final vehicles = provider.vehicles;

    final Widget body;
    if (vehicles.isNotEmpty) {
      body = SliverPadding(
        padding: const EdgeInsets.fromLTRB(16, 16, 16, 96),
        sliver: SliverList.separated(
          itemCount: vehicles.length,
          separatorBuilder: (_, __) => const SizedBox(height: 12),
          itemBuilder: (context, index) =>
              _VehicleCard(vehicle: vehicles[index]),
        ),
      );
    } else if (provider.loading) {
      body = const SliverFillRemaining(
        hasScrollBody: false,
        child: LoadingView(),
      );
    } else if (provider.loadError != null) {
      body = SliverFillRemaining(
        hasScrollBody: false,
        child: LoadErrorView(
          message: provider.loadError!,
          onRetry: provider.load,
        ),
      );
    } else {
      body = const SliverFillRemaining(
        hasScrollBody: false,
        child: _EmptyState(),
      );
    }

    return Scaffold(
      body: CustomScrollView(
        slivers: [
          PhotoSliverAppBar(
            title: 'Garage',
            asset: AppImages.parkingGarage,
            alignment: const Alignment(0, 0.3),
            caption: vehicles.isEmpty
                ? null
                : Text(
                    vehicles.length == 1 ? '1 car' : '${vehicles.length} cars',
                  ),
          ),
          body,
        ],
      ),
      floatingActionButton: FloatingActionButton.extended(
        onPressed: () => showDialog<void>(
          context: context,
          builder: (_) => AddVehicleDialog(onSave: provider.addVehicle),
        ),
        icon: const Icon(Icons.add_rounded),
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
          spacing: 12,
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
    final name = vehicle.nickname ?? '${vehicle.make} ${vehicle.model}';
    final detail = vehicle.nickname == null
        ? '${vehicle.year}'
        : '${vehicle.year} ${vehicle.make} ${vehicle.model}';
    return PressScale(
      semanticLabel: '$name, $detail. Run a diagnostic',
      onTap: () {
        // The car you scan is the one Home, Maintenance and Fuel then show.
        context.read<VehicleProvider>().select(vehicle.id);
        Navigator.push(
          context,
          MaterialPageRoute(
            builder: (_) =>
                DiagnosticsScreen(vehicleId: vehicle.id, autoRun: true),
          ),
        );
      },
      child: Container(
        height: 124,
        decoration: BoxDecoration(
          color: AppColors.panel,
          borderRadius: BorderRadius.circular(AppRadii.panel),
          border: Border.all(color: AppColors.line),
        ),
        child: Stack(
          children: [
            // The make, set huge and faint, like a badge on the boot lid.
            Positioned(
              right: -6,
              bottom: -22,
              child: ExcludeSemantics(
                child: Text(
                  vehicle.make,
                  style: theme.textTheme.displayLarge?.copyWith(
                    fontSize: 92,
                    color: AppColors.text.withValues(alpha: 0.035),
                  ),
                ),
              ),
            ),
            Padding(
              padding: const EdgeInsets.fromLTRB(20, 16, 16, 16),
              child: ExcludeSemantics(
                child: Row(
                  children: [
                    Expanded(
                      child: Column(
                        mainAxisAlignment: MainAxisAlignment.center,
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            name,
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: theme.textTheme.headlineSmall,
                          ),
                          const SizedBox(height: 4),
                          Text(
                            detail,
                            style: theme.textTheme.bodyMedium?.copyWith(
                              color: AppColors.muted,
                            ),
                          ),
                        ],
                      ),
                    ),
                    Container(
                      width: 44,
                      height: 44,
                      decoration: BoxDecoration(
                        color: AppColors.amber.withValues(alpha: 0.14),
                        shape: BoxShape.circle,
                      ),
                      child: const Icon(
                        Icons.play_arrow_rounded,
                        color: AppColors.amber,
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
}

class _EmptyState extends StatelessWidget {
  const _EmptyState();

  @override
  Widget build(BuildContext context) {
    return const Center(
      child: EmptyState(
        icon: Icons.garage_outlined,
        title: 'No vehicles yet',
        message: 'Tap "Add Vehicle" to get started.',
      ),
    );
  }
}
