import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../providers/auth_provider.dart';
import 'login_screen.dart' show MessageBanner;

/// Shown after sign-up until the driver clicks the link in the email. The API
/// refuses unverified accounts, so the rest of the app waits here.
class VerifyEmailScreen extends StatelessWidget {
  const VerifyEmailScreen({super.key});

  @override
  Widget build(BuildContext context) {
    final auth = context.watch<AuthProvider>();
    final theme = Theme.of(context);
    final email = auth.user?.email ?? 'your email';
    return Scaffold(
      body: SafeArea(
        child: Center(
          child: SingleChildScrollView(
            padding: const EdgeInsets.all(24),
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 420),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Icon(Icons.mark_email_unread_outlined, size: 48, color: theme.colorScheme.primary),
                  const SizedBox(height: 20),
                  Text('Verify your email',
                      style: theme.textTheme.headlineSmall?.copyWith(fontWeight: FontWeight.w700)),
                  const SizedBox(height: 8),
                  Text(
                    'We sent a link to $email. Open it, then come back and tap "I\'ve verified".',
                    style: theme.textTheme.bodyMedium?.copyWith(color: theme.colorScheme.onSurfaceVariant),
                  ),
                  const SizedBox(height: 24),
                  if (auth.error != null) ...[
                    MessageBanner(message: auth.error!, isError: true),
                    const SizedBox(height: 12),
                  ],
                  if (auth.notice != null) ...[
                    MessageBanner(message: auth.notice!, isError: false),
                    const SizedBox(height: 12),
                  ],
                  FilledButton(
                    key: const Key('verified'),
                    onPressed: auth.busy ? null : auth.checkVerified,
                    child: const Text("I've verified"),
                  ),
                  const SizedBox(height: 8),
                  OutlinedButton(
                    key: const Key('resend'),
                    onPressed: auth.busy ? null : auth.resendVerification,
                    child: const Text('Resend email'),
                  ),
                  const SizedBox(height: 8),
                  TextButton(
                    onPressed: auth.busy ? null : auth.signOut,
                    child: const Text('Use a different account'),
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}
