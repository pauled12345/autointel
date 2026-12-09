/// Decodes a Mode 03 ("read stored DTCs") response into a list of fault codes.
///
/// Real adapters answer in several shapes, all handled here (headers off,
/// the ELM327 default):
///
/// - **Legacy protocols** (J1850, ISO 9141, KWP2000): `43 01 33 03 01 00 00`.
///   Always three two-byte slots after `43`, padded with `00 00`, so the
///   byte count after `43` is even.
/// - **CAN single frame** (most cars since ~2008): `43 02 01 33 03 01`. The
///   byte after `43` is the number of codes, so the count after `43` is odd.
///   Reading it as a code would invent `P0201`.
/// - **CAN multi-frame** (3+ codes): a byte-length header then numbered frames
///   ```
///   00A
///   0: 43 04 01 33 03
///   1: 01 01 71 01 74
///   ```
/// - **Several ECUs** (engine + transmission): one `43 …` line each. Codes are
///   merged and de-duplicated, in the order they arrive.
///
/// `NO DATA`, `SEARCHING...` and an echoed `03` contain no `43` message and are
/// ignored.
List<String> parseDtcCodes(String response, {int responseMode = 0x43}) {
  final codes = <String>[];
  for (final message in _messages(response)) {
    final start = message.indexOf(responseMode);
    if (start == -1) continue;
    for (final code in _decodeMessage(message.sublist(start + 1))) {
      if (!codes.contains(code)) codes.add(code);
    }
  }
  return codes;
}

List<String> _decodeMessage(List<int> data) {
  var pairs = data;
  if (data.length.isOdd) {
    // CAN: leading count byte. Trust it over trailing padding.
    final count = data.first;
    pairs = data.sublist(1);
    final wanted = count * 2;
    if (pairs.length > wanted) pairs = pairs.sublist(0, wanted);
  }

  final codes = <String>[];
  for (var i = 0; i + 1 < pairs.length; i += 2) {
    final a = pairs[i];
    final b = pairs[i + 1];
    if (a == 0 && b == 0) continue; // padding slot
    codes.add(_decodeDtc(a, b));
  }
  return codes;
}

/// Splits a raw reply into messages: one per plain line, or one per
/// reassembled multi-frame block.
List<List<int>> _messages(String response) {
  final messages = <List<int>>[];
  List<int>? multi;
  int? multiLength;

  void closeMulti() {
    if (multi != null) {
      final length = multiLength;
      messages.add(length != null && multi!.length > length ? multi!.sublist(0, length) : multi!);
    }
    multi = null;
    multiLength = null;
  }

  final frameLine = RegExp(r'^([0-9A-F]):\s*(.*)$');
  final lengthLine = RegExp(r'^[0-9A-F]{3}$');

  for (final rawLine in response.split(RegExp(r'[\r\n]+'))) {
    final line = rawLine.trim().toUpperCase();
    if (line.isEmpty) continue;

    if (lengthLine.hasMatch(line)) {
      closeMulti();
      multi = <int>[];
      multiLength = int.parse(line, radix: 16);
      continue;
    }

    final frame = frameLine.firstMatch(line);
    if (frame != null) {
      if (frame.group(1) == '0' || multi == null) {
        if (frame.group(1) == '0' && multi != null && multi!.isNotEmpty) closeMulti();
        multi ??= <int>[];
      }
      multi!.addAll(_toBytes(frame.group(2)!));
      continue;
    }

    closeMulti();
    final bytes = _toBytes(line);
    if (bytes.isNotEmpty) messages.add(bytes);
  }
  closeMulti();
  return messages;
}

/// Converts two raw bytes into the standard 5-character DTC string,
/// e.g. `01 33` -> `P0133`.
String _decodeDtc(int a, int b) {
  const letters = ['P', 'C', 'B', 'U'];
  final letter = letters[(a >> 6) & 0x03];
  final digit2 = (a >> 4) & 0x03;
  final digit3 = a & 0x0F;
  final digit4 = (b >> 4) & 0x0F;
  final digit5 = b & 0x0F;
  return '$letter$digit2'
      '${digit3.toRadixString(16).toUpperCase()}'
      '${digit4.toRadixString(16).toUpperCase()}'
      '${digit5.toRadixString(16).toUpperCase()}';
}

/// Two-digit hex tokens only. Words such as `NO DATA` or `SEARCHING...` are
/// skipped rather than half-parsed (`DA` would otherwise look like a byte).
List<int> _toBytes(String text) {
  final bytes = <int>[];
  for (final token in text.split(RegExp(r'\s+'))) {
    if (token.length != 2) continue;
    final value = int.tryParse(token, radix: 16);
    if (value != null) bytes.add(value);
  }
  return bytes;
}
