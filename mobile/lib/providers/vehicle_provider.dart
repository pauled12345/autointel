import 'package:flutter/foundation.dart';

import '../models/vehicle.dart';
import '../services/data_repository.dart';

/// The signed-in driver's cars, as the server has them.
class VehicleProvider extends ChangeNotifier {
  VehicleProvider({DataRepository? repository})
    : _repo = repository ?? DataRepository();

  final DataRepository _repo;
  List<Vehicle> _vehicles = [];
  bool _loading = false;
  String? _loadError;

  /// Bumped on sign-out, so a load that finishes afterwards is dropped.
  int _generation = 0;

  List<Vehicle> get vehicles => List.unmodifiable(_vehicles);

  /// True while the list is being fetched (a sleeping server can take a
  /// minute), so screens don't claim "no cars yet" in the meantime.
  bool get loading => _loading;

  /// Why the last fetch failed, or null. The previous list is kept.
  String? get loadError => _loadError;

  /// Fetches the signed-in driver's cars from the backend.
  Future<void> load() async {
    final generation = _generation;
    _loading = true;
    _loadError = null;
    notifyListeners();
    try {
      final vehicles = await _repo.fetchVehicles();
      if (generation != _generation) return;
      _vehicles = vehicles;
    } on DataException catch (e) {
      if (generation != _generation) return;
      _loadError = e.message;
    } finally {
      if (generation == _generation) {
        _loading = false;
        notifyListeners();
      }
    }
  }

  /// Replaces the list, e.g. with nothing on sign-out.
  void setVehicles(List<Vehicle> vehicles) {
    _generation++;
    _vehicles = vehicles;
    _loading = false;
    _loadError = null;
    notifyListeners();
  }

  /// Saves [draft] on the server. The car appears only once the server has
  /// it, with its real id. Returns null on success, else a message to show.
  Future<String?> addVehicle(Vehicle draft) async {
    final generation = _generation;
    try {
      final saved = await _repo.createVehicle(draft);
      if (generation != _generation) return null;
      _vehicles = [..._vehicles, saved];
      notifyListeners();
      return null;
    } on DataException catch (e) {
      return e.message;
    }
  }
}
