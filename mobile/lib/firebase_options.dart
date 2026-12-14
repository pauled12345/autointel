// PLACEHOLDER. Replace this file by running, from the mobile/ folder:
//
//   dart pub global activate flutterfire_cli
//   flutterfire configure
//
// That command writes the real keys for your Firebase project here (and adds
// android/app/google-services.json). Until then the app shows a setup screen
// instead of crashing.
import 'package:firebase_core/firebase_core.dart' show FirebaseOptions;

class DefaultFirebaseOptions {
  static FirebaseOptions get currentPlatform => throw UnsupportedError(
        'Firebase is not configured yet. Run `flutterfire configure` in mobile/.',
      );
}
