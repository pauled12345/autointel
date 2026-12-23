import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../models/vehicle.dart';
import '../providers/vehicle_provider.dart';
import '../theme/app_theme.dart';

/// A row of chips for picking which car a screen shows. Hidden with fewer
/// than two cars.
class VehicleSwitcher extends StatelessWidget {
  const VehicleSwitcher({super.key, this.padding = EdgeInsets.zero});

  final EdgeInsetsGeometry padding;

  static String nameOf(Vehicle v) => v.nickname ?? '${v.make} ${v.model}';

  @override
  Widget build(BuildContext context) {
    final provider = context.watch<VehicleProvider>();
    final vehicles = provider.vehicles;
    if (vehicles.length < 2) return const SizedBox.shrink();
    final selectedId = provider.selected?.id;
    return Padding(
      padding: padding,
      child: SingleChildScrollView(
        scrollDirection: Axis.horizontal,
        child: Row(
          spacing: 8,
          children: [
            for (final v in vehicles)
              ChoiceChip(
                label: Text(nameOf(v)),
                selected: v.id == selectedId,
                showCheckmark: false,
                selectedColor: AppColors.amber,
                labelStyle: TextStyle(
                  color: v.id == selectedId
                      ? AppColors.onAmber
                      : AppColors.text,
                  fontWeight: FontWeight.w600,
                ),
                onSelected: (_) => provider.select(v.id),
              ),
          ],
        ),
      ),
    );
  }
}
