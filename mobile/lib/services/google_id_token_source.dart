import 'dart:async';

import 'package:google_sign_in/google_sign_in.dart';

import 'auth_service.dart';

/// Gets a Google ID token for Firebase sign-in.
abstract class GoogleIdTokenSource {
  /// Shows the account picker. Returns the ID token, or null if the user
  /// backs out. Throws [AuthException] with a message safe to show.
  Future<String?> idToken();

  /// Forgets the chosen account, so the next sign-in shows the picker again.
  Future<void> signOut();
}

/// The phone's own Google account picker (Credential Manager on Android).
///
/// It replaces `FirebaseAuth.signInWithProvider`. That ran Google sign-in in
/// a browser tab, which can lose its state partway through and fail with
/// "Unable to process request due to missing initial state".
///
/// On Android the server client ID comes from `google-services.json`, which
/// must list a web OAuth client and this app's SHA fingerprints.
class NativeGoogleIdTokenSource implements GoogleIdTokenSource {
  NativeGoogleIdTokenSource([GoogleSignIn? signIn])
      : _signIn = signIn ?? GoogleSignIn.instance;

  final GoogleSignIn _signIn;

  // initialize() may be called only once per app run.
  static Future<void>? _ready;

  Future<void> _init() {
    return _ready ??= _signIn.initialize().catchError((Object e) {
      _ready = null; // let the next tap try again
      throw e;
    });
  }

  @override
  Future<String?> idToken() async {
    try {
      await _init();
      final account = await _signIn.authenticate();
      final token = account.authentication.idToken;
      if (token == null) {
        throw const AuthException(
            'Google did not confirm the account. Please try again.');
      }
      return token;
    } on GoogleSignInException catch (e) {
      switch (e.code) {
        case GoogleSignInExceptionCode.canceled:
        case GoogleSignInExceptionCode.interrupted:
          return null;
        case GoogleSignInExceptionCode.clientConfigurationError:
        case GoogleSignInExceptionCode.providerConfigurationError:
          throw const AuthException(
              "Google sign-in isn't set up for this version of the app yet.");
        case GoogleSignInExceptionCode.uiUnavailable:
          throw const AuthException(
              "Google sign-in can't open right now. Please try again.");
        default:
          throw const AuthException(
              'Google sign-in failed. Please try again.');
      }
    }
  }

  @override
  Future<void> signOut() async {
    if (_ready == null) return; // never signed in with Google this run
    await _init();
    await _signIn.signOut();
  }
}
