import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:in_app_purchase/in_app_purchase.dart';

import 'api_service.dart';

/// AutoIntel Pro via Google Play subscriptions.
///
/// The phone never decides who is Pro. It buys through Google Play, then sends
/// the purchase token to the backend, which verifies it with Google. Only
/// after that is the purchase acknowledged; an unacknowledged purchase is
/// redelivered by Play on the next launch, so a server hiccup can't lose it.
class BillingService extends ChangeNotifier {
  BillingService._();
  static final BillingService instance = BillingService._();

  static const String proMonthlyId = 'autointel_pro_monthly';

  final InAppPurchase _iap = InAppPurchase.instance;
  final ApiService _api = ApiService();
  StreamSubscription<List<PurchaseDetails>>? _subscription;

  String _plan = 'free';
  ProductDetails? _product;
  bool _storeAvailable = false;
  bool _busy = false;
  String? _message;

  /// Bumped by [reset], so a plan fetched for the previous account is dropped.
  int _generation = 0;

  bool get isPro => _plan == 'pro';
  ProductDetails? get product => _product;
  bool get storeAvailable => _storeAvailable;
  bool get busy => _busy;
  String? get message => _message;

  /// Call once at startup: purchases made while the app was closed (or not yet
  /// verified) arrive on this stream.
  void start() {
    _subscription ??= _iap.purchaseStream.listen(
      _onPurchases,
      onError: (Object error) => _setMessage('Purchase failed: $error'),
    );
  }

  /// Forgets the plan, on sign-out or before another account loads, so one
  /// account's Pro never shows for the next.
  void reset() {
    _generation++;
    _plan = 'free';
    _message = null;
    notifyListeners();
  }

  /// Reads the plan from the server, and the price from Google Play.
  Future<void> refresh() async {
    final generation = _generation;
    try {
      final plan = (await _api.getPlan())['plan'] as String? ?? 'free';
      if (generation != _generation) return;
      _plan = plan;
    } catch (_) {
      // Offline: keep the last known plan rather than locking the user out.
    }
    try {
      _storeAvailable = await _iap.isAvailable();
      if (_storeAvailable) {
        final response = await _iap.queryProductDetails({proMonthlyId});
        _product = response.productDetails.isEmpty ? null : response.productDetails.first;
      }
    } catch (_) {
      _storeAvailable = false;
    }
    notifyListeners();
  }

  Future<void> buyPro() async {
    final product = _product;
    if (product == null) {
      _setMessage('Subscriptions are not available yet. Install AutoIntel from Google Play to subscribe.');
      return;
    }
    _setBusy(true);
    _message = null;
    try {
      // Subscriptions are bought with buyNonConsumable in in_app_purchase.
      await _iap.buyNonConsumable(purchaseParam: PurchaseParam(productDetails: product));
    } catch (e) {
      _setMessage('Could not start the purchase: $e');
      _setBusy(false);
    }
  }

  Future<void> restore() async {
    _setBusy(true);
    try {
      await _iap.restorePurchases();
    } catch (e) {
      _setMessage('Could not restore purchases: $e');
    }
    _setBusy(false);
  }

  Future<void> _onPurchases(List<PurchaseDetails> purchases) async {
    for (final purchase in purchases) {
      switch (purchase.status) {
        case PurchaseStatus.pending:
          _setMessage('Payment pending. Pro unlocks as soon as Google confirms it.');
        case PurchaseStatus.canceled:
          _setMessage(null);
          _setBusy(false);
        case PurchaseStatus.error:
          _setMessage('Purchase failed: ${purchase.error?.message ?? 'unknown error'}');
          _setBusy(false);
        case PurchaseStatus.purchased:
        case PurchaseStatus.restored:
          await _verify(purchase);
      }
    }
  }

  Future<void> _verify(PurchaseDetails purchase) async {
    try {
      final plan = await _api.verifyPlayPurchase(
        purchase.productID,
        purchase.verificationData.serverVerificationData,
      );
      _plan = plan['plan'] as String? ?? 'free';
      if (purchase.pendingCompletePurchase) {
        await _iap.completePurchase(purchase); // acknowledges it with Google
      }
      _setMessage(isPro ? 'Welcome to AutoIntel Pro!' : 'This subscription is no longer active.');
    } catch (_) {
      // Not acknowledged: Play redelivers it next launch and we verify again.
      _setMessage('Payment received, but we could not confirm it yet. It will retry automatically.');
    } finally {
      _setBusy(false);
    }
  }

  void _setBusy(bool value) {
    _busy = value;
    notifyListeners();
  }

  void _setMessage(String? value) {
    _message = value;
    notifyListeners();
  }
}
