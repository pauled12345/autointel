/// An in-app alert (a fault, maintenance reminder, or fuel tip) shown on the
/// notifications screen. The server keeps these and also sends them as push
/// notifications.
class AppAlert {
  final String id;
  final String title;
  final String message;
  final String severity; // low | medium | high | critical
  final String kind; // fault | maintenance | fuel
  final DateTime timestamp;
  final bool read;

  const AppAlert({
    required this.id,
    required this.title,
    required this.message,
    required this.severity,
    required this.kind,
    required this.timestamp,
    this.read = false,
  });

  factory AppAlert.fromJson(Map<String, dynamic> json) => AppAlert(
        id: json['id'].toString(),
        title: (json['title'] as String?) ?? '',
        message: (json['body'] as String?) ?? '',
        severity: (json['severity'] as String?) ?? 'medium',
        kind: (json['kind'] as String?) ?? 'fault',
        timestamp: DateTime.tryParse((json['created_at'] as String?) ?? '')?.toLocal() ?? DateTime.now(),
        read: json['read'] == true,
      );

  AppAlert copyWith({bool? read}) => AppAlert(
        id: id,
        title: title,
        message: message,
        severity: severity,
        kind: kind,
        timestamp: timestamp,
        read: read ?? this.read,
      );
}
