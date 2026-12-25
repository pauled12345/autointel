import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../models/notification_settings.dart';
import '../providers/auth_provider.dart';
import '../providers/notification_provider.dart';
import '../services/billing_service.dart';
import '../theme/app_theme.dart';
import '../utils/currency.dart';
import '../widgets/visuals.dart';
import 'paywall_screen.dart';

class ProfileScreen extends StatefulWidget {
  const ProfileScreen({super.key});

  @override
  State<ProfileScreen> createState() => _ProfileScreenState();
}

class _ProfileScreenState extends State<ProfileScreen> {
  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final user = context.watch<AuthProvider>().user;
    final name = user?.displayName ?? user?.email ?? 'Driver';
    final initial = name.isEmpty ? 'D' : name.characters.first.toUpperCase();

    return Scaffold(
      body: SafeArea(
        bottom: false,
        child: ListView(
          padding: const EdgeInsets.fromLTRB(16, 12, 16, 32),
          children: [
            Padding(
              padding: const EdgeInsets.fromLTRB(4, 8, 4, 24),
              child: Row(
                children: [
                  Container(
                    width: 64,
                    height: 64,
                    alignment: Alignment.center,
                    decoration: BoxDecoration(
                      shape: BoxShape.circle,
                      gradient: const LinearGradient(
                        colors: [AppColors.amber, AppColors.amberDeep],
                        begin: Alignment.topLeft,
                        end: Alignment.bottomRight,
                      ),
                      boxShadow: [
                        BoxShadow(
                          color: AppColors.amber.withValues(alpha: 0.3),
                          blurRadius: 20,
                        ),
                      ],
                    ),
                    child: Text(
                      initial,
                      style: AppText.readout.copyWith(
                        color: AppColors.onAmber,
                        fontSize: 32,
                      ),
                    ),
                  ),
                  const SizedBox(width: 16),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          name,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: theme.textTheme.headlineSmall,
                        ),
                        if ((user?.email ?? '').isNotEmpty &&
                            user?.email != name)
                          Text(
                            user!.email!,
                            style: theme.textTheme.bodyMedium?.copyWith(
                              color: AppColors.muted,
                            ),
                          ),
                      ],
                    ),
                  ),
                ],
              ),
            ),
            ListenableBuilder(
              listenable: BillingService.instance,
              builder: (context, _) {
                final pro = BillingService.instance.isPro;
                if (pro) {
                  return Panel(
                    borderColor: AppColors.amber.withValues(alpha: 0.35),
                    child: Row(
                      children: [
                        const Icon(
                          Icons.verified_rounded,
                          color: AppColors.amber,
                        ),
                        const SizedBox(width: 14),
                        Expanded(
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Text(
                                'AutoIntel Pro',
                                style: theme.textTheme.titleMedium,
                              ),
                              Text(
                                'AI mechanic active',
                                style: theme.textTheme.bodySmall?.copyWith(
                                  color: AppColors.muted,
                                ),
                              ),
                            ],
                          ),
                        ),
                        const StatusLamp(color: AppColors.green),
                      ],
                    ),
                  );
                }
                return PhotoTile(
                  asset: AppImages.interchange,
                  alignment: const Alignment(0.2, 0),
                  height: 140,
                  icon: Icons.auto_awesome_rounded,
                  label: 'Upgrade to Pro',
                  detail: 'AI explanations for your exact car',
                  onTap: () => Navigator.push(
                    context,
                    MaterialPageRoute(builder: (_) => const PaywallScreen()),
                  ),
                );
              },
            ),
            const SizedBox(height: 28),
            const SectionHeader(title: 'Notifications'),
            Consumer<NotificationProvider>(
              builder: (context, notifications, _) {
                final settings = notifications.settings;
                Future<void> save(NotificationSettings next) async {
                  final messenger = ScaffoldMessenger.of(context);
                  if (!await notifications.updateSettings(next)) {
                    messenger.showSnackBar(
                      const SnackBar(
                        content: Text(
                          'Could not save. Check your connection and try again.',
                        ),
                      ),
                    );
                  }
                }

                return Panel(
                  padding: const EdgeInsets.symmetric(vertical: 6),
                  child: Column(
                    children: [
                      SwitchListTile(
                        title: const Text('Maintenance reminders'),
                        subtitle: const Text(
                          'Get reminded when a service is due',
                        ),
                        value: settings.maintenanceReminders,
                        onChanged: (v) =>
                            save(settings.copyWith(maintenanceReminders: v)),
                      ),
                      const Divider(indent: 16, endIndent: 16),
                      SwitchListTile(
                        title: const Text('Critical fault alerts'),
                        subtitle: const Text(
                          'Immediate alerts for serious fault codes',
                        ),
                        value: settings.criticalAlerts,
                        onChanged: (v) =>
                            save(settings.copyWith(criticalAlerts: v)),
                      ),
                      const Divider(indent: 16, endIndent: 16),
                      SwitchListTile(
                        title: const Text('Fuel economy tips'),
                        subtitle: const Text(
                          'Suggestions to improve efficiency (coming soon)',
                        ),
                        value: settings.fuelTips,
                        onChanged: (v) => save(settings.copyWith(fuelTips: v)),
                      ),
                    ],
                  ),
                );
              },
            ),
            const SizedBox(height: 28),
            const SectionHeader(title: 'Prices'),
            Panel(
              padding: const EdgeInsets.symmetric(vertical: 6),
              child: ValueListenableBuilder<String?>(
                valueListenable: AppCurrency.code,
                builder: (context, code, _) => ListTile(
                  leading: const Icon(Icons.payments_outlined),
                  title: const Text('Currency'),
                  subtitle: Text(AppCurrency.label(code)),
                  trailing: const Icon(Icons.chevron_right_rounded),
                  onTap: () => _pickCurrency(context, code),
                ),
              ),
            ),
            const SizedBox(height: 28),
            const SectionHeader(title: 'Safety & Legal'),
            Panel(
              padding: const EdgeInsets.symmetric(vertical: 6),
              child: Column(
                children: [
                  ListTile(
                    leading: const Icon(Icons.health_and_safety_outlined),
                    title: const Text('Safety disclaimer'),
                    subtitle: const Text('Not a substitute for a mechanic'),
                    trailing: const Icon(Icons.chevron_right_rounded),
                    onTap: () => _showDisclaimer(context),
                  ),
                  const Divider(indent: 16, endIndent: 16),
                  ListTile(
                    leading: const Icon(Icons.gavel_outlined),
                    title: const Text('Terms & Privacy'),
                    subtitle: const Text('Your data and the rules of use'),
                    trailing: const Icon(Icons.chevron_right_rounded),
                    onTap: () => _showTerms(context),
                  ),
                  const Divider(indent: 16, endIndent: 16),
                  ListTile(
                    leading: const Icon(Icons.description_outlined),
                    title: const Text('Open-source licences'),
                    subtitle: const Text(
                      'Fonts, photos and software used in the app',
                    ),
                    trailing: const Icon(Icons.chevron_right_rounded),
                    onTap: () => showLicensePage(
                      context: context,
                      applicationName: 'AutoIntel',
                      applicationVersion: 'v1.0.0',
                    ),
                  ),
                ],
              ),
            ),
            const SizedBox(height: 28),
            const SectionHeader(title: 'Account'),
            Panel(
              padding: const EdgeInsets.symmetric(vertical: 6),
              child: Column(
                children: [
                  const ListTile(
                    leading: Icon(Icons.info_outline_rounded),
                    title: Text('About'),
                    subtitle: Text('AutoIntel v1.0.0'),
                  ),
                  const Divider(indent: 16, endIndent: 16),
                  ListTile(
                    leading: const Icon(Icons.logout_rounded),
                    title: const Text('Sign out'),
                    onTap: () => context.read<AuthProvider>().signOut(),
                  ),
                  const Divider(indent: 16, endIndent: 16),
                  ListTile(
                    leading: const Icon(Icons.devices_outlined),
                    title: const Text('Sign out on all devices'),
                    subtitle: const Text(
                      'Use this if a phone was lost or shared',
                    ),
                    onTap: () => _confirmSignOutEverywhere(context),
                  ),
                  const Divider(indent: 16, endIndent: 16),
                  ListTile(
                    leading: Icon(
                      Icons.delete_forever_outlined,
                      color: theme.colorScheme.error,
                    ),
                    title: Text(
                      'Delete account',
                      style: TextStyle(color: theme.colorScheme.error),
                    ),
                    subtitle: const Text(
                      'Permanently remove your account and data',
                    ),
                    onTap: () => _confirmDeleteAccount(context),
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }

  Future<void> _confirmSignOutEverywhere(BuildContext context) async {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('Sign out on all devices?'),
        content: const Text(
          'Every phone signed in to this account will need to sign in again within the hour.',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context, false),
            child: const Text('Cancel'),
          ),
          TextButton(
            onPressed: () => Navigator.pop(context, true),
            child: const Text('Sign out'),
          ),
        ],
      ),
    );
    if (confirmed != true || !context.mounted) return;
    final messenger = ScaffoldMessenger.of(context);
    final auth = context.read<AuthProvider>();
    final ok = await auth.signOutEverywhere();
    if (!ok && auth.error != null) {
      messenger.showSnackBar(SnackBar(content: Text(auth.error!)));
    }
  }

  /// Required by Google Play for apps with accounts. Firebase asks the driver
  /// to prove who they are again (password, or Google), so a borrowed,
  /// unlocked phone can't wipe the account by accident.
  Future<void> _confirmDeleteAccount(BuildContext context) async {
    final auth = context.read<AuthProvider>();
    final needsPassword = auth.user?.hasPassword ?? true;
    final controller = TextEditingController();
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('Delete account?'),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Text(
              'This permanently deletes your account, vehicles, scan history and logs. '
              'It cannot be undone. A Google Play subscription must be cancelled separately '
              'in Google Play > Subscriptions.',
            ),
            const SizedBox(height: 16),
            if (needsPassword)
              TextField(
                key: const Key('delete-password'),
                controller: controller,
                obscureText: true,
                decoration: const InputDecoration(labelText: 'Password'),
              )
            else
              const Text('You will be asked to confirm with Google.'),
          ],
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context, false),
            child: const Text('Cancel'),
          ),
          TextButton(
            onPressed: () => Navigator.pop(context, true),
            child: Text(
              'Delete',
              style: TextStyle(color: Theme.of(context).colorScheme.error),
            ),
          ),
        ],
      ),
    );
    final password = controller.text;
    controller.dispose();
    if (confirmed != true || !context.mounted) return;

    final messenger = ScaffoldMessenger.of(context);
    final ok = await auth.deleteAccount(
      password: needsPassword ? password : null,
    );
    if (ok) {
      messenger.showSnackBar(
        const SnackBar(content: Text('Your account has been deleted.')),
      );
    } else if (auth.error != null) {
      messenger.showSnackBar(SnackBar(content: Text(auth.error!)));
    }
  }

  Future<void> _pickCurrency(BuildContext context, String? current) async {
    final options = <String?>[...AppCurrency.choices.keys, null];
    // A record, so "Plain numbers" (null) and "dismissed" stay different.
    final picked = await showModalBottomSheet<({String? code})>(
      context: context,
      isScrollControlled: true,
      builder: (context) => SafeArea(
        child: ListView(
          shrinkWrap: true,
          padding: const EdgeInsets.symmetric(vertical: 12),
          children: [
            for (final code in options)
              ListTile(
                title: Text(AppCurrency.label(code)),
                trailing: code == current
                    ? const Icon(Icons.check_rounded, color: AppColors.amber)
                    : null,
                onTap: () => Navigator.pop(context, (code: code)),
              ),
          ],
        ),
      ),
    );
    if (picked != null) await AppCurrency.set(picked.code);
  }

  void _showDisclaimer(BuildContext context) {
    showDialog<void>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('Safety disclaimer'),
        content: const SingleChildScrollView(
          child: Text(
            'AutoIntel provides informational guidance only and is not a '
            'substitute for a qualified mechanic. AI explanations can be '
            'inaccurate or incomplete. Never rely solely on this app to decide '
            'whether your vehicle is safe to drive — if you are unsure, stop '
            'driving and have the vehicle inspected by a professional.',
          ),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context),
            child: const Text('Close'),
          ),
        ],
      ),
    );
  }

  void _showTerms(BuildContext context) {
    showDialog<void>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('Terms & Privacy'),
        content: const SingleChildScrollView(
          child: Text(
            'By using AutoIntel you agree to the Terms of Service. We collect '
            'your account email, vehicles, diagnostic data, service and fuel '
            'logs, and your AI assistant conversations to provide the service, '
            'and we do not sell your personal information. Fault codes and '
            'chat messages are sent to an AI provider to generate answers. '
            'You can delete a saved conversation in Chat history, or '
            'everything with Delete account. See the full Terms of Service '
            'and Privacy Policy published with the app.',
          ),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context),
            child: const Text('Close'),
          ),
        ],
      ),
    );
  }
}
