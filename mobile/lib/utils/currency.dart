import 'dart:ui' show PlatformDispatcher;

import 'package:flutter/foundation.dart';
import 'package:intl/intl.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// The currency the driver's prices are shown in.
///
/// Prices are stored as plain numbers, so this only changes how they read.
/// The first guess comes from the phone's region; the driver can change it
/// in Profile. Phones set to "English (United States)" are common in Kenya,
/// so an unknown region shows plain numbers rather than guessing dollars.
class AppCurrency {
  AppCurrency._();

  static const _prefsKey = 'currency_code';

  /// Currencies offered in Profile, code to name.
  static const choices = <String, String>{
    'KES': 'Kenyan shilling',
    'UGX': 'Ugandan shilling',
    'TZS': 'Tanzanian shilling',
    'RWF': 'Rwandan franc',
    'NGN': 'Nigerian naira',
    'ZAR': 'South African rand',
    'USD': 'US dollar',
    'EUR': 'Euro',
    'GBP': 'British pound',
  };

  static const _byCountry = <String, String>{
    'KE': 'KES',
    'UG': 'UGX',
    'TZ': 'TZS',
    'RW': 'RWF',
    'NG': 'NGN',
    'ZA': 'ZAR',
    'GB': 'GBP',
  };

  /// The chosen currency code, or null for plain numbers.
  static final ValueNotifier<String?> code = ValueNotifier(_fromRegion());

  static String? _fromRegion() =>
      _byCountry[PlatformDispatcher.instance.locale.countryCode];

  /// Loads the driver's saved choice. Call once at startup.
  static Future<void> load() async {
    try {
      final prefs = await SharedPreferences.getInstance();
      if (prefs.containsKey(_prefsKey)) {
        final saved = prefs.getString(_prefsKey);
        code.value = choices.containsKey(saved) ? saved : null;
      }
    } catch (_) {
      // Keep the guess from the region.
    }
  }

  /// Saves [next]; null means plain numbers.
  static Future<void> set(String? next) async {
    code.value = next;
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString(_prefsKey, next ?? '');
  }

  static final NumberFormat _amount = NumberFormat('#,##0.00');

  /// [value] with the chosen currency's symbol, e.g. "Ksh 1,250.00".
  static String format(double value, {String? currency}) {
    final c = currency ?? code.value;
    final amount = _amount.format(value);
    if (c == null) return amount;
    final symbol = NumberFormat.simpleCurrency(name: c).currencySymbol;
    // "$12.00" but "Ksh 1,250.00".
    return symbol.length == 1 ? '$symbol$amount' : '$symbol $amount';
  }

  /// A price field's label, e.g. "Cost (Ksh)", or "Cost" for plain numbers.
  static String fieldLabel(String what, {String? currency}) {
    final c = currency ?? code.value;
    if (c == null) return what;
    return '$what (${NumberFormat.simpleCurrency(name: c).currencySymbol})';
  }

  /// What Profile shows for the current choice.
  static String label(String? c) =>
      c == null ? 'Plain numbers' : '${choices[c] ?? c} ($c)';
}
