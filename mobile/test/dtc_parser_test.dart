import 'package:autointel/services/obd/dtc_parser.dart';
import 'package:flutter_test/flutter_test.dart';

/// Response transcripts in the shapes real ELM327 adapters produce.
void main() {
  test('legacy protocol: three padded slots', () {
    expect(parseDtcCodes('43 01 33 03 01 00 00'), ['P0133', 'P0301']);
  });

  test('CAN single frame: count byte is not decoded as a code', () {
    // Before the fix this returned [P0201, P3303, ...].
    expect(parseDtcCodes('43 02 01 33 03 01'), ['P0133', 'P0301']);
  });

  test('CAN with no stored codes', () {
    expect(parseDtcCodes('43 00'), isEmpty);
  });

  test('CAN multi-frame reply with 4 codes', () {
    const reply = '00A\r0: 43 04 01 33 03\r1: 01 01 71 01 74\r';
    expect(parseDtcCodes(reply), ['P0133', 'P0301', 'P0171', 'P0174']);
  });

  test('CAN multi-frame trailing padding is cut by the length header', () {
    const reply = '00A\n0: 43 04 01 33 03\n1: 01 01 71 01 74 00 00\n';
    expect(parseDtcCodes(reply), ['P0133', 'P0301', 'P0171', 'P0174']);
  });

  test('two ECUs answer: codes merged and de-duplicated', () {
    const reply = '43 01 01 71\r43 02 07 00 01 71\r';
    expect(parseDtcCodes(reply), ['P0171', 'P0700']);
  });

  test('protocol search noise and NO DATA are ignored', () {
    expect(parseDtcCodes('SEARCHING...\r43 01 04 20'), ['P0420']);
    expect(parseDtcCodes('NO DATA'), isEmpty);
    expect(parseDtcCodes('SEARCHING...\rUNABLE TO CONNECT'), isEmpty);
  });

  test('echoed command line is ignored', () {
    expect(parseDtcCodes('03\r43 01 01 71'), ['P0171']);
  });

  test('C, B and U letters decode', () {
    expect(parseDtcCodes('43 03 41 23 81 23 C1 23'), ['C0123', 'B0123', 'U0123']);
  });
}
