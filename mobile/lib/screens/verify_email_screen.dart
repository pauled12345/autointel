import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../providers/auth_provider.dart';
import '../theme/app_theme.dart';
import '../widgets/visuals.dart';
import 'login_screen.dart' show BrandMark, MessageBanner;

/// Shown after sign-up until the driver clicks the link in the email. The API
/// refuses unverified accounts, so the rest of the app waits here.
class VerifyEmailScreen extends StatelessWidget {
  const VerifyEmailScreen({super.key});

  @override
  Widget build(BuildContext context) {
    final auth = context.watch<AuthProvider>();
    final theme = Theme.of(context);
    final email = auth.user?.email ?? 'your email';
    final compact = MediaQuery.sizeOf(context).height < 720;
    final photoHeight = compact
        ? 200.0
        : (MediaQuery.sizeOf(context).height * 0.42).clamp(260.0, 440.0);
    return Scaffold(
      body: Stack(
        children: [
          Positioned(
            top: 0,
            left: 0,
            right: 0,
            height: photoHeight,
            child: const PhotoBackdrop(
              asset: AppImages.roadNight,
              alignment: Alignment(0, 0.4),
              scrimReach: 0.6,
              dim: 0,
            ),
          ),
          SafeArea(
            child: Center(
              child: SingleChildScrollView(
                padding: const EdgeInsets.fromLTRB(24, 16, 24, 24),
                child: ConstrainedBox(
                  constraints: const BoxConstraints(maxWidth: 420),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      const BrandMark(),
                      SizedBox(
                        height: compact
                            ? 20
                            : (photoHeight * 0.4).clamp(40.0, 180.0),
                      ),
                      Row(
                        children: [
                          const StatusLamp(color: AppColors.amber),
                          const SizedBox(width: 10),
                          Flexible(
                            child: Text(
                              'Waiting for you to open the link',
                              style: theme.textTheme.bodyMedium?.copyWith(
                                color: AppColors.amber,
                              ),
                            ),
                          ),
                        ],
                      ),
                      const SizedBox(height: 12),
                      Text(
                        'Verify your email',
                        style: theme.textTheme.displaySmall,
                      ),
                      const SizedBox(height: 10),
                      Text(
                        'We sent a link to $email. Open it, then come back and tap "I\'ve verified".',
                        style: theme.textTheme.bodyLarge?.copyWith(
                          color: theme.colorScheme.onSurfaceVariant,
                        ),
                      ),
                      const SizedBox(height: 28),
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
                      const SizedBox(height: 10),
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
        ],
      ),
    );
  }
}
