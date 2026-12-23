import 'package:intl/intl.dart';

import '../models/fuel_log.dart';
import 'currency.dart';

final DateFormat _dateFmt = DateFormat('MMM d, yyyy');
final NumberFormat _kmFmt = NumberFormat('#,##0');

String formatDate(DateTime d) => _dateFmt.format(d);

String formatKm(int km) => '${_kmFmt.format(km)} km';

/// [v] in the driver's currency (see [AppCurrency]).
String formatMoney(double v) => AppCurrency.format(v);

/// Average fuel economy in km/l computed from consecutive fill-ups. Each fill's
/// economy is the distance driven since the previous fill divided by the litres
/// added at that fill; the first fill (no baseline) is skipped. Fills logged
/// without an odometer reading (0) are left out: counting them as 0 km would
/// make the next fill look like it covered the car's whole mileage.
double averageFuelEconomyKml(List<FuelLog> logs) {
  final sorted = logs.where((f) => f.odometerKm > 0).toList()
    ..sort((a, b) => a.odometerKm.compareTo(b.odometerKm));
  if (sorted.length < 2) return 0;
  var totalDistance = 0.0;
  var totalLiters = 0.0;
  for (var i = 1; i < sorted.length; i++) {
    final distance = sorted[i].odometerKm - sorted[i - 1].odometerKm;
    if (distance <= 0) continue;
    totalDistance += distance;
    totalLiters += sorted[i].liters;
  }
  return totalLiters == 0 ? 0 : totalDistance / totalLiters;
}
