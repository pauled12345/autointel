import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../models/vehicle.dart';
import '../providers/notification_provider.dart';
import '../providers/vehicle_provider.dart';
import '../theme/app_theme.dart';
import '../widgets/load_state.dart';
import '../widgets/vehicle_switcher.dart';
import '../widgets/visuals.dart';
import 'chat_screen.dart';
import 'connection_screen.dart';
import 'diagnostics_screen.dart';
import 'fuel_screen.dart';
import 'notifications_screen.dart';
import 'shell_screen.dart' show Tabs;

class DashboardScreen extends StatelessWidget {
  /// Switches the bottom-bar tab; takes a [Tabs] value.
  final void Function(int tab) onSwitchTab;

  const DashboardScreen({super.key, required this.onSwitchTab});

  @override
  Widget build(BuildContext context) {
    final vehicleProvider = context.watch<VehicleProvider>();
    final vehicles = vehicleProvider.vehicles;

    // While the list loads (a sleeping server can take a minute) or after
    // it failed, don't invite the driver to add a car they already have.
    if (vehicles.isEmpty) {
      return Scaffold(
        body: CustomScrollView(
          slivers: [
            const SliverToBoxAdapter(
              child: _Hero(
                asset: AppImages.parkingGarage,
                height: 300,
                child: SizedBox.shrink(),
              ),
            ),
            SliverFillRemaining(
              hasScrollBody: false,
              child: vehicleProvider.loading
                  ? const LoadingView()
                  : vehicleProvider.loadError != null
                  ? LoadErrorView(
                      message: vehicleProvider.loadError!,
                      onRetry: vehicleProvider.load,
                    )
                  : _EmptyGarage(onAddVehicle: () => onSwitchTab(Tabs.garage)),
            ),
          ],
        ),
      );
    }

    final vehicle = vehicleProvider.selected!;
    return Scaffold(
      body: CustomScrollView(
        slivers: [
          SliverToBoxAdapter(child: _VehicleHero(vehicle: vehicle)),
          const SliverToBoxAdapter(
            child: VehicleSwitcher(padding: EdgeInsets.fromLTRB(20, 20, 20, 0)),
          ),
          SliverPadding(
            padding: const EdgeInsets.fromLTRB(20, 28, 20, 32),
            sliver: SliverToBoxAdapter(
              child: Reveal(
                delay: const Duration(milliseconds: 260),
                child: _QuickActions(
                  onService: () => onSwitchTab(Tabs.service),
                ),
              ),
            ),
          ),
        ],
      ),
    );
  }
}

String _greeting(DateTime now) {
  final h = now.hour;
  if (h < 5) return 'Driving late?';
  if (h < 12) return 'Good morning';
  if (h < 17) return 'Good afternoon';
  return 'Good evening';
}

/// A photo with the greeting and the notifications bell along the top.
class _Hero extends StatelessWidget {
  final String asset;
  final double height;
  final Alignment alignment;
  final Widget child;

  const _Hero({
    required this.asset,
    required this.height,
    required this.child,
    this.alignment = Alignment.center,
  });

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final notifications = context.watch<NotificationProvider>();
    final top = MediaQuery.paddingOf(context).top;
    return SizedBox(
      height: height + top,
      child: Stack(
        fit: StackFit.expand,
        children: [
          PhotoBackdrop(
            asset: asset,
            alignment: alignment,
            settle: true,
            scrimReach: 0.7,
            dim: 0.12,
            topShade: true,
          ),
          Padding(
            padding: EdgeInsets.fromLTRB(20, top + 8, 12, 0),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  children: [
                    Expanded(
                      child: Text(
                        _greeting(DateTime.now()),
                        style: theme.textTheme.titleMedium?.copyWith(
                          color: AppColors.text.withValues(alpha: 0.85),
                        ),
                      ),
                    ),
                    GlassIconButton(
                      tooltip: 'Notifications',
                      onPressed: () => Navigator.push(
                        context,
                        MaterialPageRoute(
                          builder: (_) => const NotificationsScreen(),
                        ),
                      ),
                      icon: Badge(
                        label: Text('${notifications.unreadCount}'),
                        isLabelVisible: notifications.unreadCount > 0,
                        backgroundColor: AppColors.red,
                        child: const Icon(Icons.notifications_none_rounded),
                      ),
                    ),
                  ],
                ),
                const Spacer(),
                child,
              ],
            ),
          ),
        ],
      ),
    );
  }
}

class _VehicleHero extends StatelessWidget {
  final Vehicle vehicle;

  const _VehicleHero({required this.vehicle});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final name = vehicle.nickname ?? '${vehicle.make} ${vehicle.model}';
    return _Hero(
      asset: AppImages.garageCar,
      alignment: const Alignment(0.35, 0),
      height: 440,
      child: Padding(
        padding: const EdgeInsets.only(right: 8),
        child: Reveal(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Row(
                children: [
                  StatusLamp(color: AppColors.blue),
                  SizedBox(width: 10),
                  Text(
                    'Ready to scan',
                    style: TextStyle(
                      color: AppColors.blue,
                      fontWeight: FontWeight.w600,
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 10),
              Text(
                name,
                maxLines: 2,
                overflow: TextOverflow.ellipsis,
                style: theme.textTheme.displayMedium,
              ),
              const SizedBox(height: 4),
              Text(
                vehicle.nickname == null
                    ? '${vehicle.year}'
                    : '${vehicle.year} ${vehicle.make} ${vehicle.model}',
                style: theme.textTheme.bodyLarge?.copyWith(
                  color: AppColors.text.withValues(alpha: 0.75),
                ),
              ),
              const SizedBox(height: 20),
              SizedBox(
                width: double.infinity,
                child: FilledButton.icon(
                  onPressed: () => Navigator.push(
                    context,
                    MaterialPageRoute(
                      builder: (_) => DiagnosticsScreen(
                        vehicleId: vehicle.id,
                        autoRun: true,
                      ),
                    ),
                  ),
                  icon: const Icon(Icons.play_arrow_rounded),
                  label: const Text('Run diagnostic'),
                ),
              ),
              const SizedBox(height: 4),
            ],
          ),
        ),
      ),
    );
  }
}

class _QuickActions extends StatelessWidget {
  final VoidCallback onService;

  const _QuickActions({required this.onService});

  @override
  Widget build(BuildContext context) {
    void push(Widget page) =>
        Navigator.push(context, MaterialPageRoute(builder: (_) => page));

    final tiles = [
      PhotoTile(
        asset: AppImages.mechanicOil,
        alignment: const Alignment(0.3, 0),
        icon: Icons.build_rounded,
        label: 'Service history',
        detail: 'Log and review maintenance',
        onTap: onService,
      ),
      PhotoTile(
        asset: AppImages.fuelPump,
        alignment: const Alignment(0.25, 0),
        icon: Icons.local_gas_station_rounded,
        label: 'Fuel log',
        detail: 'Track fills and economy',
        onTap: () => push(const FuelScreen()),
      ),
      PhotoTile(
        asset: AppImages.dashControls,
        icon: Icons.bluetooth_rounded,
        label: 'OBD link',
        detail: 'Pair an ELM327 adapter',
        onTap: () => push(const ConnectionScreen()),
      ),
      PhotoTile(
        asset: AppImages.dashHighway,
        icon: Icons.auto_awesome_rounded,
        label: 'Ask the AI mechanic',
        detail: 'Questions about your car',
        onTap: () => push(const ChatScreen()),
      ),
    ];

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        const SectionHeader(title: 'What do you need?'),
        LayoutBuilder(
          builder: (context, constraints) {
            const gap = 12.0;
            final w = (constraints.maxWidth - gap) / 2;
            return Wrap(
              spacing: gap,
              runSpacing: gap,
              children: [for (final t in tiles) SizedBox(width: w, child: t)],
            );
          },
        ),
      ],
    );
  }
}

class _EmptyGarage extends StatelessWidget {
  final VoidCallback onAddVehicle;

  const _EmptyGarage({required this.onAddVehicle});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Padding(
      padding: const EdgeInsets.fromLTRB(24, 0, 24, 32),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text('Welcome to AutoIntel', style: theme.textTheme.displaySmall),
          const SizedBox(height: 10),
          Text(
            'Add your first vehicle to start running diagnostics.',
            style: theme.textTheme.bodyLarge?.copyWith(color: AppColors.muted),
          ),
          const SizedBox(height: 24),
          FilledButton.icon(
            onPressed: onAddVehicle,
            icon: const Icon(Icons.add_rounded),
            label: const Text('Add Vehicle'),
          ),
        ],
      ),
    );
  }
}
