import 'package:flutter/material.dart';

import '../services/billing_service.dart';

/// "AutoIntel Pro" upgrade screen. Prices come from Google Play, so they are
/// shown in the user's own currency.
class PaywallScreen extends StatefulWidget {
  const PaywallScreen({super.key});

  @override
  State<PaywallScreen> createState() => _PaywallScreenState();
}

class _PaywallScreenState extends State<PaywallScreen> {
  final BillingService _billing = BillingService.instance;

  @override
  void initState() {
    super.initState();
    _billing.addListener(_onChange);
    _billing.refresh();
  }

  @override
  void dispose() {
    _billing.removeListener(_onChange);
    super.dispose();
  }

  void _onChange() {
    if (!mounted) return;
    setState(() {});
    if (_billing.isPro) Navigator.of(context).maybePop(true);
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final product = _billing.product;
    return Scaffold(
      appBar: AppBar(title: const Text('AutoIntel Pro')),
      body: ListView(
        padding: const EdgeInsets.all(24),
        children: [
          Text('Understand your car, not just the code', style: theme.textTheme.headlineSmall),
          const SizedBox(height: 8),
          Text(
            'Free shows the verified meaning, causes and cost for every fault code. '
            'Pro adds an AI mechanic that explains it for your exact car.',
            style: theme.textTheme.bodyMedium,
          ),
          const SizedBox(height: 24),
          const _Feature(Icons.auto_awesome, 'AI explanation for your make, model and year'),
          const _Feature(Icons.chat_bubble_outline, 'Ask the AI mechanic follow-up questions'),
          const _Feature(Icons.speed, 'Uses your live sensor data when explaining faults'),
          const _Feature(Icons.verified, 'Every answer checked against 9,500+ verified fault codes'),
          const SizedBox(height: 32),
          FilledButton(
            onPressed: _billing.busy ? null : _billing.buyPro,
            child: Padding(
              padding: const EdgeInsets.symmetric(vertical: 14),
              child: _billing.busy
                  ? const SizedBox(height: 20, width: 20, child: CircularProgressIndicator(strokeWidth: 2))
                  : Text(product == null ? 'Subscribe' : 'Subscribe · ${product.price} / month'),
            ),
          ),
          TextButton(
            onPressed: _billing.busy ? null : _billing.restore,
            child: const Text('Restore purchase'),
          ),
          if (_billing.message != null) ...[
            const SizedBox(height: 12),
            Text(_billing.message!, textAlign: TextAlign.center),
          ],
          const SizedBox(height: 24),
          Text(
            'Billed monthly through Google Play. Cancel anytime in Google Play > Subscriptions. '
            'AutoIntel gives guidance, not a guarantee: have safety-critical faults checked by a mechanic.',
            style: theme.textTheme.bodySmall,
            textAlign: TextAlign.center,
          ),
        ],
      ),
    );
  }
}

class _Feature extends StatelessWidget {
  const _Feature(this.icon, this.text);

  final IconData icon;
  final String text;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 8),
      child: Row(
        children: [
          Icon(icon, color: Theme.of(context).colorScheme.primary),
          const SizedBox(width: 16),
          Expanded(child: Text(text)),
        ],
      ),
    );
  }
}
