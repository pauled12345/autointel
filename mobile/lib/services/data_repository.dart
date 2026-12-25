import 'package:dio/dio.dart';

import '../models/fault_code.dart';
import '../models/fuel_log.dart';
import '../models/maintenance_log.dart';
import '../models/vehicle.dart';
import 'api_service.dart';

/// A load or save the server did not complete. [message] is safe to show.
class DataException implements Exception {
  final String message;

  const DataException(this.message);

  @override
  String toString() => message;
}

/// Loads and saves the driver's data on the backend.
///
/// Every call either succeeds on the server or throws [DataException]. Nothing
/// is kept only on the phone: an entry that looked saved but wasn't would
/// vanish on the next launch, and a car with a phone-made id can't be scanned.
class DataRepository {
  final ApiService _api;

  DataRepository([ApiService? api]) : _api = api ?? ApiService();

  Future<List<Vehicle>> fetchVehicles() =>
      _guard(_api.getVehicles, "Couldn't load your cars.");

  /// Saves the car and returns it with the server's id.
  Future<Vehicle> createVehicle(Vehicle vehicle) =>
      _guard(() => _api.createVehicle(vehicle), "Couldn't save the car.");

  Future<void> deleteVehicle(String id) =>
      _guard(() => _api.deleteVehicle(id), "Couldn't delete the car.");

  Future<List<MaintenanceLog>> fetchMaintenance(String vehicleId) => _guard(
    () => _api.getMaintenance(vehicleId),
    "Couldn't load the service history.",
  );

  Future<List<FuelLog>> fetchFuel(String vehicleId) =>
      _guard(() => _api.getFuel(vehicleId), "Couldn't load the fuel log.");

  Future<MaintenanceLog> createMaintenance(
    String vehicleId,
    MaintenanceLog log,
  ) => _guard(
    () => _api.createMaintenance(vehicleId, log),
    "Couldn't save the service.",
  );

  Future<FuelLog> createFuel(String vehicleId, FuelLog log) => _guard(
    () => _api.createFuel(vehicleId, log),
    "Couldn't save the fill-up.",
  );

  Future<String> startDiagnosticsSession(String vehicleId) =>
      _api.startDiagnosticsSession(vehicleId);

  Future<FaultCode> reportFaultCode(String sessionId, String code) =>
      _api.reportFaultCode(sessionId, code);

  Future<void> reportSensorReading(
    String sessionId,
    String pid,
    double value,
    String unit,
  ) => _api.reportSensorReading(sessionId, pid, value, unit);

  Future<void> endDiagnosticsSession(String sessionId) =>
      _api.endDiagnosticsSession(sessionId);

  /// Runs [call], turning any failure into a [DataException] that starts
  /// with [what] and says why (the server's own reason when it gave one).
  static Future<T> _guard<T>(Future<T> Function() call, String what) async {
    try {
      return await call();
    } on DioException catch (e) {
      final why = ApiService.describeError(e, fallback: 'Please try again.');
      throw DataException('$what $why');
    } catch (_) {
      throw DataException('$what Please try again.');
    }
  }
}
