import 'package:autointel/services/obd/adapter_picker.dart';
import 'package:autointel/services/obd/obd_transport.dart';
import 'package:flutter_test/flutter_test.dart';

const buds = ObdDevice(name: 'Galaxy Buds3 Pro', address: 'AA:01');
const watch = ObdDevice(name: 'Galaxy Watch7', address: 'AA:02');
const elm = ObdDevice(name: 'OBDII', address: 'AA:03');
const vlink = ObdDevice(name: 'V-LINK', address: 'AA:04');

void main() {
  test('never picks the first paired device just because it is first', () {
    expect(autoSelectAdapter([buds, watch, elm]), elm);
  });

  test('the last adapter that worked wins', () {
    expect(autoSelectAdapter([elm, vlink], lastAddress: 'AA:04'), vlink);
  });

  test('two plausible adapters and no history: ask the user', () {
    expect(autoSelectAdapter([buds, elm, vlink]), isNull);
  });

  test('no adapter-like names: ask the user', () {
    expect(autoSelectAdapter([buds, watch]), isNull);
  });

  test('picker lists adapters first', () {
    expect(rankAdapters([buds, watch, vlink, elm]), [elm, vlink, buds, watch]);
  });

  test('socket errors become an actionable message', () {
    const raw = 'PlatformException(connect_error, read failed, socket might closed or timeout, read ret: -1)';
    expect(friendlyConnectionError(raw), contains('plugged into the OBD port'));
  });
}
