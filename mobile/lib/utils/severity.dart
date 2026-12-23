import 'package:flutter/material.dart';

import '../theme/app_theme.dart';

/// Shared severity → colour mapping used by diagnostics and alert surfaces.
/// It follows dashboard warning lamps: red means stop and get it checked,
/// amber means check it soon, green means minor.
Color severityColor(String severity) {
  switch (severity.toLowerCase()) {
    case 'critical':
      return AppColors.red;
    case 'high':
      return const Color(0xFFFF6B4A);
    case 'medium':
      return AppColors.amber;
    case 'low':
      return AppColors.green;
    default:
      return AppColors.muted;
  }
}
