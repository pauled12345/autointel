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

  String? _selectedId;

  /// The car Home, Maintenance and Fuel show: the one last picked, else the
  /// first. Null when there are no cars.
  Vehicle? get selected {
    if (_vehicles.isEmpty) return null;
    for (final v in _vehicles) {
      if (v.id == _selectedId) return v;
    }
    return _vehicles.first;
  }

  /// Makes the car with [id] the one the app shows.
  void select(String id) {
    if (id == _selectedId) return;
    _selectedId = id;
    notifyListeners();
  }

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
    _selectedId = null;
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

  /// Deletes the car with [id] on the server, then drops it from the list.
  /// Returns null on success, else a message to show.
  Future<String?> deleteVehicle(String id) async {
    final generation = _generation;
    try {
      await _repo.deleteVehicle(id);
      if (generation != _generation) return null;
      _vehicles = _vehicles.where((v) => v.id != id).toList();
      if (_selectedId == id) _selectedId = null;
      notifyListeners();
      return null;
    } on DataException catch (e) {
      return e.message;
    }
  }
}
