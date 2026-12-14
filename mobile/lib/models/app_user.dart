/// A signed-in user, decoupled from the auth transport so the UI doesn't care
/// how authentication happened.
class AppUser {
  /// The Firebase user id.
  final String id;
  final String? email;
  final String? displayName;

  /// False for an email/password account whose owner hasn't clicked the
  /// verification link yet. The API refuses those, so the app holds them on
  /// the verify-email screen.
  final bool emailVerified;

  /// True when the account signs in with a password (so re-authentication
  /// asks for one); false for Google-only accounts.
  final bool hasPassword;

  const AppUser({
    required this.id,
    this.email,
    this.displayName,
    this.emailVerified = true,
    this.hasPassword = true,
  });

  @override
  bool operator ==(Object other) =>
      other is AppUser &&
      other.id == id &&
      other.email == email &&
      other.displayName == displayName &&
      other.emailVerified == emailVerified &&
      other.hasPassword == hasPassword;

  @override
  int get hashCode => Object.hash(id, email, displayName, emailVerified, hasPassword);
}
