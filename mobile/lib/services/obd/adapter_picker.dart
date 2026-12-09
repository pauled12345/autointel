import 'package:shared_preferences/shared_preferences.dart';

import 'obd_transport.dart';

/// Names ELM327-style adapters commonly advertise (OBDII, V-LINK, Vgate
/// iCar, Veepeak, Konnwei, "OBD2", "ELM327 v1.5", ...).
final RegExp _adapterName = RegExp(
  r'obd|elm|v-?link|vgate|icar|veepeak|konnwei|carista|obdlink|scan',
  caseSensitive: false,
);

bool looksLikeObdAdapter(ObdDevice device) => _adapterName.hasMatch(device.name);

/// Phones usually have many paired devices (earbuds, watch, car stereo), so
/// "the first paired device" is almost never the adapter. Returns the device
/// to use without asking, or null when the user has to choose.
///
/// Order: the adapter that last connected successfully, then the only device
/// whose name looks like an adapter.
ObdDevice? autoSelectAdapter(List<ObdDevice> devices, {String? lastAddress}) {
  if (lastAddress != null) {
    for (final device in devices) {
      if (device.address == lastAddress) return device;
    }
  }
  final likely = devices.where(looksLikeObdAdapter).toList();
  return likely.length == 1 ? likely.single : null;
}

/// Likely adapters first, then everything else, each group by name, for the
/// picker shown when [autoSelectAdapter] returns null.
List<ObdDevice> rankAdapters(List<ObdDevice> devices) {
  int byName(ObdDevice a, ObdDevice b) => a.name.toLowerCase().compareTo(b.name.toLowerCase());
  final likely = devices.where(looksLikeObdAdapter).toList()..sort(byName);
  final others = devices.where((d) => !looksLikeObdAdapter(d)).toList()..sort(byName);
  return [...likely, ...others];
}

const _lastAdapterKey = 'obd.last_adapter_address';

Future<String?> loadLastAdapterAddress() async {
  try {
    return (await SharedPreferences.getInstance()).getString(_lastAdapterKey);
  } catch (_) {
    return null; // a missing preference must never block connecting
  }
}

Future<void> saveLastAdapterAddress(String address) async {
  try {
    await (await SharedPreferences.getInstance()).setString(_lastAdapterKey, address);
  } catch (_) {}
}

/// A short, actionable message for the driver; the raw error stays in the log.
String friendlyConnectionError(Object error) {
  final text = error.toString().toLowerCase();
  if (text.contains('did not answer')) {
    return 'The adapter is on, but the car did not answer. Turn the ignition to ON and try again.';
  }
  if (text.contains('connect_error') || text.contains('socket') || text.contains('read failed')) {
    return 'Could not reach the adapter. Check it is plugged into the OBD port, the ignition is ON, '
        'and you picked the adapter (not another Bluetooth device).';
  }
  if (text.contains('timeout')) {
    return 'The adapter stopped responding. Unplug it for 10 seconds, plug it back in, and retry.';
  }
  return 'Connection failed. See the log below for details.';
}
