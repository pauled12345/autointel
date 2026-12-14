import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../models/notification_settings.dart';
import '../providers/auth_provider.dart';
import '../providers/notification_provider.dart';
import '../services/billing_service.dart';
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

    return Scaffold(
      appBar: AppBar(title: const Text('Profile')),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          Card(
            child: ListTile(
              contentPadding:
                  const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
              leading: CircleAvatar(
                backgroundColor: theme.colorScheme.primary,
                child: const Icon(Icons.person, color: Colors.white),
              ),
              title: Text(
                user?.displayName ?? user?.email ?? 'Driver',
                style: const TextStyle(fontWeight: FontWeight.w600),
              ),
              subtitle: Text(user?.email ?? ''),
            ),
          ),
          const SizedBox(height: 16),
          ListenableBuilder(
            listenable: BillingService.instance,
            builder: (context, _) {
              final pro = BillingService.instance.isPro;
              return Card(
                child: ListTile(
                  leading: Icon(pro ? Icons.verified : Icons.auto_awesome, color: theme.colorScheme.primary),
                  title: Text(pro ? 'AutoIntel Pro' : 'Upgrade to Pro'),
                  subtitle: Text(pro ? 'AI mechanic active' : 'AI explanations for your exact car'),
                  trailing: pro ? null : const Icon(Icons.chevron_right),
                  onTap: pro
                      ? null
                      : () => Navigator.push(context, MaterialPageRoute(builder: (_) => const PaywallScreen())),
                ),
              );
            },
          ),
          const SizedBox(height: 16),
          Text('Notifications', style: theme.textTheme.titleMedium),
          const SizedBox(height: 8),
          Consumer<NotificationProvider>(
            builder: (context, notifications, _) {
              final settings = notifications.settings;
              Future<void> save(NotificationSettings next) async {
                final messenger = ScaffoldMessenger.of(context);
                if (!await notifications.updateSettings(next)) {
                  messenger.showSnackBar(
                    const SnackBar(content: Text('Could not save. Check your connection and try again.')),
                  );
                }
              }

              return Card(
                child: Column(
                  children: [
                    SwitchListTile(
                      title: const Text('Maintenance reminders'),
                      subtitle: const Text('Get reminded when a service is due'),
                      value: settings.maintenanceReminders,
                      onChanged: (v) => save(settings.copyWith(maintenanceReminders: v)),
                    ),
                    const Divider(height: 1),
                    SwitchListTile(
                      title: const Text('Critical fault alerts'),
                      subtitle: const Text('Immediate alerts for serious fault codes'),
                      value: settings.criticalAlerts,
                      onChanged: (v) => save(settings.copyWith(criticalAlerts: v)),
                    ),
                    const Divider(height: 1),
                    SwitchListTile(
                      title: const Text('Fuel economy tips'),
                      subtitle: const Text('Suggestions to improve efficiency (coming soon)'),
                      value: settings.fuelTips,
                      onChanged: (v) => save(settings.copyWith(fuelTips: v)),
                    ),
                  ],
                ),
              );
            },
          ),
          const SizedBox(height: 16),
          Text('Safety & Legal', style: theme.textTheme.titleMedium),
          const SizedBox(height: 8),
          Card(
            child: Column(
              children: [
                ListTile(
                  leading: const Icon(Icons.health_and_safety_outlined),
                  title: const Text('Safety disclaimer'),
                  subtitle: const Text('Not a substitute for a mechanic'),
                  trailing: const Icon(Icons.chevron_right),
                  onTap: () => _showDisclaimer(context),
                ),
                const Divider(height: 1),
                ListTile(
                  leading: const Icon(Icons.gavel_outlined),
                  title: const Text('Terms & Privacy'),
                  subtitle: const Text('Your data and the rules of use'),
                  trailing: const Icon(Icons.chevron_right),
                  onTap: () => _showTerms(context),
                ),
              ],
            ),
          ),
          const SizedBox(height: 16),
          Card(
            child: Column(
              children: [
                const ListTile(
                  leading: Icon(Icons.info_outline),
                  title: Text('About'),
                  subtitle: Text('AutoIntel v1.0.0'),
                ),
                const Divider(height: 1),
                ListTile(
                  leading: const Icon(Icons.logout),
                  title: const Text('Sign out'),
                  onTap: () => context.read<AuthProvider>().signOut(),
                ),
                const Divider(height: 1),
                ListTile(
                  leading: const Icon(Icons.devices_outlined),
                  title: const Text('Sign out on all devices'),
                  subtitle: const Text('Use this if a phone was lost or shared'),
                  onTap: () => _confirmSignOutEverywhere(context),
                ),
                const Divider(height: 1),
                ListTile(
                  leading: Icon(Icons.delete_forever_outlined, color: theme.colorScheme.error),
                  title: Text('Delete account', style: TextStyle(color: theme.colorScheme.error)),
                  subtitle: const Text('Permanently remove your account and data'),
                  onTap: () => _confirmDeleteAccount(context),
                ),
              ],
            ),
          ),
        ],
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
          TextButton(onPressed: () => Navigator.pop(context, false), child: const Text('Cancel')),
          TextButton(onPressed: () => Navigator.pop(context, true), child: const Text('Sign out')),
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
          TextButton(onPressed: () => Navigator.pop(context, false), child: const Text('Cancel')),
          TextButton(
            onPressed: () => Navigator.pop(context, true),
            child: Text('Delete', style: TextStyle(color: Theme.of(context).colorScheme.error)),
          ),
        ],
      ),
    );
    final password = controller.text;
    controller.dispose();
    if (confirmed != true || !context.mounted) return;

    final messenger = ScaffoldMessenger.of(context);
    final ok = await auth.deleteAccount(password: needsPassword ? password : null);
    if (ok) {
      messenger.showSnackBar(const SnackBar(content: Text('Your account has been deleted.')));
    } else if (auth.error != null) {
      messenger.showSnackBar(SnackBar(content: Text(auth.error!)));
    }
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
            'your account email, vehicles, and diagnostic data to provide the '
            'service, and we do not sell your personal information. Fault-code '
            'data may be sent to an AI provider to generate explanations. See '
            'the full Terms of Service and Privacy Policy published with the app.',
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
