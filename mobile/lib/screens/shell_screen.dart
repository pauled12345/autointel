import 'package:flutter/material.dart';

import '../theme/app_theme.dart';
import '../widgets/visuals.dart';
import 'chat_screen.dart';
import 'dashboard_screen.dart';
import 'garage_screen.dart';
import 'maintenance_screen.dart';
import 'profile_screen.dart';

/// Bottom-bar destinations. "Ask" opens the AI assistant as its own page
/// rather than a tab, so it can be reached from anywhere and closed with Back.
class Tabs {
  static const home = 0;
  static const garage = 1;
  static const ask = 2;
  static const service = 3;
  static const profile = 4;
}

/// The signed-in app shell: a bottom navigation bar over the main areas,
/// with the AI assistant in the middle.
class ShellScreen extends StatefulWidget {
  const ShellScreen({super.key});

  @override
  State<ShellScreen> createState() => _ShellScreenState();
}

class _ShellScreenState extends State<ShellScreen>
    with SingleTickerProviderStateMixin {
  int _tab = Tabs.home;
  bool _precached = false;

  /// Cross-fades the content when the tab changes.
  late final AnimationController _fade = AnimationController(
    vsync: this,
    duration: const Duration(milliseconds: 220),
    value: 1,
  );

  static const _stackIndexOf = {
    Tabs.home: 0,
    Tabs.garage: 1,
    Tabs.service: 2,
    Tabs.profile: 3,
  };

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (!_precached) {
      _precached = true;
      AppImages.precacheAll(context);
    }
  }

  @override
  void dispose() {
    _fade.dispose();
    super.dispose();
  }

  void _switchTab(int tab) {
    if (tab == Tabs.ask) {
      Navigator.push(
        context,
        MaterialPageRoute(builder: (_) => const ChatScreen()),
      );
      return;
    }
    if (tab == _tab) return;
    setState(() => _tab = tab);
    if (reduceMotion(context)) {
      _fade.value = 1;
    } else {
      _fade.forward(from: 0);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: FadeTransition(
        opacity: CurvedAnimation(parent: _fade, curve: Curves.easeOut),
        child: IndexedStack(
          index: _stackIndexOf[_tab]!,
          children: [
            DashboardScreen(onSwitchTab: _switchTab),
            const GarageScreen(),
            const MaintenanceScreen(),
            const ProfileScreen(),
          ],
        ),
      ),
      bottomNavigationBar: DecoratedBox(
        decoration: const BoxDecoration(
          border: Border(top: BorderSide(color: AppColors.line)),
        ),
        child: NavigationBar(
          selectedIndex: _tab,
          onDestinationSelected: _switchTab,
          destinations: const [
            NavigationDestination(
              icon: Icon(Icons.home_outlined),
              selectedIcon: Icon(Icons.home_rounded),
              label: 'Home',
            ),
            NavigationDestination(
              icon: Icon(Icons.directions_car_outlined),
              selectedIcon: Icon(Icons.directions_car_rounded),
              label: 'Garage',
            ),
            NavigationDestination(icon: _AskIcon(), label: 'Ask'),
            NavigationDestination(
              icon: Icon(Icons.build_outlined),
              selectedIcon: Icon(Icons.build_rounded),
              label: 'Service',
            ),
            NavigationDestination(
              icon: Icon(Icons.person_outline_rounded),
              selectedIcon: Icon(Icons.person_rounded),
              label: 'Profile',
            ),
          ],
        ),
      ),
    );
  }
}

/// The assistant's button: an amber disc, so it reads as an action rather
/// than a place.
class _AskIcon extends StatelessWidget {
  const _AskIcon();

  @override
  Widget build(BuildContext context) {
    return Container(
      width: 44,
      height: 32,
      decoration: BoxDecoration(
        color: AppColors.amber,
        borderRadius: BorderRadius.circular(16),
        boxShadow: [
          BoxShadow(
            color: AppColors.amber.withValues(alpha: 0.35),
            blurRadius: 14,
          ),
        ],
      ),
      child: const Icon(
        Icons.auto_awesome_rounded,
        color: AppColors.onAmber,
        size: 20,
      ),
    );
  }
}
