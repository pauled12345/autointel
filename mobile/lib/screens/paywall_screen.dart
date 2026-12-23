import 'package:flutter/material.dart';

import '../services/billing_service.dart';
import '../theme/app_theme.dart';
import '../widgets/visuals.dart';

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
    final top = MediaQuery.paddingOf(context).top;
    return Scaffold(
      extendBodyBehindAppBar: true,
      appBar: AppBar(backgroundColor: Colors.transparent),
      body: ListView(
        padding: EdgeInsets.zero,
        children: [
          SizedBox(
            height: 320 + top,
            child: Stack(
              fit: StackFit.expand,
              children: [
                const PhotoBackdrop(
                  asset: AppImages.interchange,
                  alignment: Alignment(0.2, 0),
                  settle: true,
                  scrimReach: 0.75,
                  dim: 0.1,
                  topShade: true,
                ),
                Positioned(
                  left: 24,
                  right: 24,
                  bottom: 8,
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Container(
                        padding: const EdgeInsets.symmetric(
                          horizontal: 10,
                          vertical: 4,
                        ),
                        decoration: BoxDecoration(
                          color: AppColors.amber,
                          borderRadius: BorderRadius.circular(999),
                        ),
                        child: Text(
                          'AutoIntel Pro',
                          style: theme.textTheme.bodySmall?.copyWith(
                            color: AppColors.onAmber,
                            fontWeight: FontWeight.w700,
                          ),
                        ),
                      ),
                      const SizedBox(height: 12),
                      Text(
                        'Understand your car, not just the code',
                        style: theme.textTheme.displaySmall,
                      ),
                    ],
                  ),
                ),
              ],
            ),
          ),
          Padding(
            padding: const EdgeInsets.fromLTRB(24, 12, 24, 32),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Text(
                  'Free shows the verified meaning, causes and cost for every fault code. '
                  'Pro adds an AI mechanic that explains it for your exact car.',
                  style: theme.textTheme.bodyLarge?.copyWith(
                    color: AppColors.muted,
                  ),
                ),
                const SizedBox(height: 24),
                const _Feature(
                  Icons.auto_awesome_rounded,
                  'AI explanation for your make, model and year',
                ),
                const _Feature(
                  Icons.forum_outlined,
                  'Ask the AI mechanic follow-up questions',
                ),
                const _Feature(
                  Icons.speed_rounded,
                  'Uses your live sensor data when explaining faults',
                ),
                const _Feature(
                  Icons.verified_outlined,
                  'Every answer checked against 9,500+ verified fault codes',
                ),
                const SizedBox(height: 28),
                FilledButton(
                  style: FilledButton.styleFrom(
                    minimumSize: const Size(48, 58),
                  ),
                  onPressed: _billing.busy ? null : _billing.buyPro,
                  child: _billing.busy
                      ? const SizedBox(
                          height: 22,
                          width: 22,
                          child: CircularProgressIndicator(strokeWidth: 2.4),
                        )
                      : Text(
                          product == null
                              ? 'Subscribe'
                              : 'Subscribe · ${product.price} / month',
                        ),
                ),
                const SizedBox(height: 4),
                TextButton(
                  onPressed: _billing.busy ? null : _billing.restore,
                  child: const Text('Restore purchase'),
                ),
                if (_billing.message != null) ...[
                  const SizedBox(height: 12),
                  Text(
                    _billing.message!,
                    textAlign: TextAlign.center,
                    style: theme.textTheme.bodyMedium,
                  ),
                ],
                const SizedBox(height: 20),
                Text(
                  'Billed monthly through Google Play. Cancel anytime in Google Play > Subscriptions. '
                  'AutoIntel gives guidance, not a guarantee: have safety-critical faults checked by a mechanic.',
                  style: theme.textTheme.bodySmall?.copyWith(
                    color: AppColors.muted,
                  ),
                  textAlign: TextAlign.center,
                ),
              ],
            ),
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
      padding: const EdgeInsets.symmetric(vertical: 7),
      child: Row(
        children: [
          Container(
            width: 40,
            height: 40,
            decoration: BoxDecoration(
              color: AppColors.amber.withValues(alpha: 0.12),
              borderRadius: BorderRadius.circular(12),
            ),
            child: Icon(icon, color: AppColors.amber, size: 21),
          ),
          const SizedBox(width: 16),
          Expanded(
            child: Text(text, style: Theme.of(context).textTheme.bodyLarge),
          ),
        ],
      ),
    );
  }
}
