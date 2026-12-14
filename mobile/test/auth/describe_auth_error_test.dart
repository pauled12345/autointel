import 'package:autointel/services/firebase_auth_service.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  group('describeAuthError', () {
    test('does not reveal whether the email or the password was wrong', () {
      for (final code in ['user-not-found', 'wrong-password', 'invalid-credential']) {
        expect(describeAuthError(code), 'Wrong email or password.');
      }
    });

    test('covers the common codes in plain words', () {
      expect(describeAuthError('email-already-in-use'), contains('already exists'));
      expect(describeAuthError('too-many-requests'), contains('Too many attempts'));
      expect(describeAuthError('network-request-failed'), contains('internet'));
      expect(describeAuthError('weak-password'), contains('8 characters'));
      expect(describeAuthError('operation-not-allowed'), contains("isn't turned on"));
    });

    test('never shows an unknown raw code', () {
      final text = describeAuthError('some-new-code');
      expect(text, 'Something went wrong. Please try again.');
      expect(text, isNot(contains('some-new-code')));
    });
  });
}
