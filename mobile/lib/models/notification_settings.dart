/// Which push notifications the driver wants. Kept on the server so every
/// phone they use follows the same choices.
class NotificationSettings {
  final bool maintenanceReminders;
  final bool criticalAlerts;
  final bool fuelTips;

  const NotificationSettings({
    this.maintenanceReminders = true,
    this.criticalAlerts = true,
    this.fuelTips = false,
  });

  factory NotificationSettings.fromJson(Map<String, dynamic> json) => NotificationSettings(
        maintenanceReminders: json['maintenance_reminders'] != false,
        criticalAlerts: json['critical_alerts'] != false,
        fuelTips: json['fuel_tips'] == true,
      );

  Map<String, dynamic> toJson() => {
        'maintenance_reminders': maintenanceReminders,
        'critical_alerts': criticalAlerts,
        'fuel_tips': fuelTips,
      };

  NotificationSettings copyWith({bool? maintenanceReminders, bool? criticalAlerts, bool? fuelTips}) =>
      NotificationSettings(
        maintenanceReminders: maintenanceReminders ?? this.maintenanceReminders,
        criticalAlerts: criticalAlerts ?? this.criticalAlerts,
        fuelTips: fuelTips ?? this.fuelTips,
      );

  @override
  bool operator ==(Object other) =>
      other is NotificationSettings &&
      other.maintenanceReminders == maintenanceReminders &&
      other.criticalAlerts == criticalAlerts &&
      other.fuelTips == fuelTips;

  @override
  int get hashCode => Object.hash(maintenanceReminders, criticalAlerts, fuelTips);
}
