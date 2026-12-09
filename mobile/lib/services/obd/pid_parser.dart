/// A live sensor (PID) the app knows how to display.
class PidSpec {
  final String pid;
  final String name;
  final String unit;

  const PidSpec(this.pid, this.name, this.unit);
}

/// The live PIDs required for Phase 4.
const List<PidSpec> kLivePids = [
  PidSpec('010C', 'RPM', 'rpm'),
  PidSpec('010D', 'Speed', 'km/h'),
  PidSpec('0105', 'Coolant Temp', '°C'),
  PidSpec('0104', 'Engine Load', '%'),
  PidSpec('012F', 'Fuel Level', '%'),
  PidSpec('015E', 'Fuel Rate', 'L/h'),
];

/// A derived (non-PID) reading: instant fuel economy in km/l, computed by
/// [DiagnosticsService] as Speed ÷ Fuel Rate.
const PidSpec kFuelEconomySpec = PidSpec('DERIVED_KM_L', 'Fuel Economy', 'km/l');

/// Upper bound for the derived economy. Near-zero fuel rates (coasting with
/// fuel cut) give meaningless huge values; the backend rejects them too.
const double kMaxFuelEconomy = 200;

/// A decoded live reading.
class PidReading {
  final PidSpec spec;
  final double value;

  const PidReading(this.spec, this.value);
}

/// Data bytes each Mode 01 PID returns, and the physical range its SAE J1979
/// formula can produce. A decoded value outside the range means the reply was
/// misread, so it is dropped rather than shown.
const Map<String, int> _dataLength = {
  '010C': 2,
  '010D': 1,
  '0105': 1,
  '0104': 1,
  '012F': 1,
  '015E': 2,
};

const Map<String, List<double>> _range = {
  '010C': [0, 16383.75],
  '010D': [0, 255],
  '0105': [-40, 215],
  '0104': [0, 100],
  '012F': [0, 100],
  '015E': [0, 3276.75],
};

/// Replies that carry no reading at all.
final RegExp _noReading = RegExp(
  r'NO DATA|STOPPED|UNABLE TO CONNECT|CAN ERROR|BUS (INIT|BUSY|ERROR)|DATA ERROR|BUFFER FULL|^\?$',
);

/// Decodes a Mode 01 reply for [pid] (e.g. `41 0C 1A F8`) into a value.
///
/// Formula per PID (from the OBD-II standard):
/// - `010C` RPM        = ((A * 256) + B) / 4
/// - `010D` Speed      = A
/// - `0105` Coolant    = A - 40
/// - `0104` EngineLoad = A * 100 / 255
/// - `012F` FuelLevel  = A * 100 / 255
/// - `015E` FuelRate   = ((A * 256) + B) / 20
///
/// The reply must be a Mode 01 response (`41`) for the PID that was asked
/// for, with enough data bytes. Several ECUs may answer on separate lines; the
/// first valid one is used. Returns null for anything else: an error reply,
/// an unsupported PID, a truncated frame, or a reply to a different PID (a
/// late answer to an earlier command).
PidReading? decodePid(PidSpec pid, String response) {
  final needed = _dataLength[pid.pid];
  if (needed == null) return null;
  final pidByte = int.parse(pid.pid.substring(2), radix: 16);

  for (final rawLine in response.split(RegExp(r'[\r\n]+'))) {
    final line = rawLine.trim().toUpperCase();
    if (line.isEmpty || _noReading.hasMatch(line)) continue;
    final bytes = _toBytes(line);
    for (var i = 0; i + 1 < bytes.length; i++) {
      if (bytes[i] != 0x41 || bytes[i + 1] != pidByte) continue;
      final data = bytes.sublist(i + 2);
      if (data.length < needed) break; // truncated: try the next ECU's line
      final value = _formula(pid.pid, data);
      final range = _range[pid.pid]!;
      if (value == null || value < range[0] || value > range[1]) break;
      return PidReading(pid, value);
    }
  }
  return null;
}

double? _formula(String pid, List<int> d) {
  switch (pid) {
    case '010C':
      return ((d[0] * 256) + d[1]) / 4;
    case '010D':
      return d[0].toDouble();
    case '0105':
      return (d[0] - 40).toDouble();
    case '0104':
    case '012F':
      return d[0] * 100 / 255;
    case '015E':
      return ((d[0] * 256) + d[1]) / 20;
  }
  return null;
}

/// Two-digit hex tokens only, so words such as `SEARCHING...` or a CAN frame
/// index (`0:`) are never read as data bytes.
List<int> _toBytes(String text) {
  final bytes = <int>[];
  for (final token in text.split(RegExp(r'\s+'))) {
    if (token.length != 2) continue;
    final value = int.tryParse(token, radix: 16);
    if (value != null) bytes.add(value);
  }
  return bytes;
}
