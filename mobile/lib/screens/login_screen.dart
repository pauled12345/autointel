import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../providers/auth_provider.dart';
import '../theme/app_theme.dart';
import '../widgets/visuals.dart';

/// Sign in, create an account, reset a password, or continue with Google.
class LoginScreen extends StatefulWidget {
  const LoginScreen({super.key});

  @override
  State<LoginScreen> createState() => _LoginScreenState();
}

class _LoginScreenState extends State<LoginScreen> {
  final _emailController = TextEditingController();
  final _passwordController = TextEditingController();
  final _formKey = GlobalKey<FormState>();

  bool _isRegister = false;
  bool _showPassword = false;

  @override
  void dispose() {
    _emailController.dispose();
    _passwordController.dispose();
    super.dispose();
  }

  void _toggleMode() {
    context.read<AuthProvider>().clearMessages();
    setState(() => _isRegister = !_isRegister);
  }

  Future<void> _submit() async {
    if (!_formKey.currentState!.validate()) return;
    final auth = context.read<AuthProvider>();
    final email = _emailController.text.trim();
    final password = _passwordController.text;
    if (_isRegister) {
      await auth.register(email, password);
    } else {
      await auth.signIn(email, password);
    }
  }

  Future<void> _forgotPassword() async {
    final auth = context.read<AuthProvider>();
    auth.clearMessages();
    final controller = TextEditingController(
      text: _emailController.text.trim(),
    );
    final email = await showDialog<String>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('Reset password'),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Text(
              "Enter your account's email and we'll send you a link to set a new password.",
            ),
            const SizedBox(height: 16),
            TextField(
              key: const Key('reset-email'),
              controller: controller,
              keyboardType: TextInputType.emailAddress,
              autocorrect: false,
              decoration: const InputDecoration(labelText: 'Email'),
            ),
          ],
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context),
            child: const Text('Cancel'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(context, controller.text.trim()),
            child: const Text('Send link'),
          ),
        ],
      ),
    );
    controller.dispose();
    if (email == null || !mounted) return;
    if (!isValidEmail(email)) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Enter a valid email address.')),
      );
      return;
    }
    await auth.sendPasswordReset(email);
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final size = MediaQuery.sizeOf(context);
    // Short screens (small phones, landscape) skip the gap over the photo so
    // the form and its buttons stay in view without scrolling.
    final compact = size.height < 720;
    final photoHeight = compact
        ? 220.0
        : (size.height * 0.5).clamp(300.0, 520.0);
    return Scaffold(
      body: Stack(
        children: [
          Positioned(
            top: 0,
            left: 0,
            right: 0,
            height: photoHeight,
            child: const PhotoBackdrop(
              asset: AppImages.highwayTrails,
              alignment: Alignment(0.2, 0),
              settle: true,
              scrimReach: 0.7,
              dim: 0.1,
            ),
          ),
          SafeArea(
            child: Center(
              child: SingleChildScrollView(
                padding: const EdgeInsets.fromLTRB(24, 16, 24, 24),
                child: ConstrainedBox(
                  constraints: const BoxConstraints(maxWidth: 420),
                  child: Form(
                    key: _formKey,
                    child: AutofillGroup(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: [
                          const BrandMark(),
                          SizedBox(
                            height: compact
                                ? 8
                                : (photoHeight * 0.38).clamp(48.0, 200.0),
                          ),
                          _buildHeader(theme, compact: compact),
                          SizedBox(height: compact ? 12 : 28),
                          _buildFields(),
                          SizedBox(height: compact ? 4 : 12),
                          _buildActions(compact: compact),
                        ],
                      ),
                    ),
                  ),
                ),
              ),
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildFields() {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        TextFormField(
          key: const Key('email'),
          controller: _emailController,
          keyboardType: TextInputType.emailAddress,
          textInputAction: TextInputAction.next,
          autocorrect: false,
          autofillHints: const [AutofillHints.email],
          decoration: const InputDecoration(
            labelText: 'Email',
            prefixIcon: Icon(Icons.alternate_email_rounded),
          ),
          validator: (v) =>
              isValidEmail(v?.trim() ?? '') ? null : 'Enter a valid email',
          onFieldSubmitted: (_) => FocusScope.of(context).nextFocus(),
        ),
        const SizedBox(height: 14),
        TextFormField(
          key: const Key('password'),
          controller: _passwordController,
          obscureText: !_showPassword,
          textInputAction: TextInputAction.done,
          autofillHints: [
            _isRegister ? AutofillHints.newPassword : AutofillHints.password,
          ],
          decoration: InputDecoration(
            labelText: 'Password',
            helperText: _isRegister
                ? 'At least 8 characters, with letters and numbers'
                : null,
            prefixIcon: const Icon(Icons.lock_outline_rounded),
            suffixIcon: IconButton(
              tooltip: _showPassword ? 'Hide password' : 'Show password',
              icon: Icon(
                _showPassword
                    ? Icons.visibility_off_outlined
                    : Icons.visibility_outlined,
              ),
              onPressed: () => setState(() => _showPassword = !_showPassword),
            ),
          ),
          validator: (v) => _isRegister
              ? passwordProblem(v ?? '')
              : ((v ?? '').isEmpty ? 'Enter your password' : null),
          onFieldSubmitted: (_) => _submit(),
        ),
        AnimatedSize(
          duration: const Duration(milliseconds: 220),
          curve: Curves.easeOutCubic,
          alignment: Alignment.topCenter,
          child: _isRegister
              ? const SizedBox(width: double.infinity)
              : Align(
                  alignment: Alignment.centerRight,
                  child: TextButton(
                    onPressed: _forgotPassword,
                    child: const Text('Forgot password?'),
                  ),
                ),
        ),
      ],
    );
  }

  Widget _buildActions({required bool compact}) {
    return Consumer<AuthProvider>(
      builder: (context, auth, _) => Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          AnimatedSwitcher(
            duration: const Duration(milliseconds: 200),
            child: Column(
              key: ValueKey('${auth.error}|${auth.notice}'),
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                if (auth.error != null) ...[
                  MessageBanner(message: auth.error!, isError: true),
                  const SizedBox(height: 12),
                ],
                if (auth.notice != null) ...[
                  MessageBanner(message: auth.notice!, isError: false),
                  const SizedBox(height: 12),
                ],
              ],
            ),
          ),
          FilledButton(
            key: const Key('submit'),
            onPressed: auth.busy ? null : _submit,
            child: AnimatedSwitcher(
              duration: const Duration(milliseconds: 180),
              child: auth.busy
                  ? const SizedBox(
                      key: ValueKey('busy'),
                      height: 22,
                      width: 22,
                      child: CircularProgressIndicator(strokeWidth: 2.4),
                    )
                  : Text(
                      _isRegister ? 'Create Account' : 'Sign In',
                      key: ValueKey(_isRegister),
                    ),
            ),
          ),
          SizedBox(height: compact ? 6 : 16),
          const _OrDivider(),
          SizedBox(height: compact ? 6 : 16),
          OutlinedButton.icon(
            key: const Key('google'),
            onPressed: auth.busy ? null : auth.signInWithGoogle,
            icon: const Icon(Icons.account_circle_outlined),
            label: const Text('Continue with Google'),
          ),
          const SizedBox(height: 8),
          TextButton(
            onPressed: auth.busy ? null : _toggleMode,
            child: Text(
              _isRegister
                  ? 'Already have an account? Sign in'
                  : "Don't have an account? Create one",
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildHeader(ThemeData theme, {required bool compact}) {
    return AnimatedSwitcher(
      duration: const Duration(milliseconds: 260),
      switchInCurve: Curves.easeOutCubic,
      transitionBuilder: (child, animation) => FadeTransition(
        opacity: animation,
        child: SlideTransition(
          position: Tween(
            begin: const Offset(0, 0.08),
            end: Offset.zero,
          ).animate(animation),
          child: child,
        ),
      ),
      child: Column(
        key: ValueKey(_isRegister),
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            _isRegister
                ? 'Your car, explained.'
                : 'Know what your car is telling you.',
            style: compact
                ? theme.textTheme.headlineMedium
                : theme.textTheme.displaySmall,
          ),
          if (!compact) ...[
            const SizedBox(height: 10),
            Text(
              _isRegister
                  ? 'Create an account to start diagnosing.'
                  : 'Sign in to check your vehicle.',
              style: theme.textTheme.bodyLarge?.copyWith(
                color: theme.colorScheme.onSurfaceVariant,
              ),
            ),
          ],
        ],
      ),
    );
  }
}

/// The AutoIntel mark: a gauge in an amber tile, with the name beside it.
class BrandMark extends StatelessWidget {
  const BrandMark({super.key});

  @override
  Widget build(BuildContext context) {
    return Row(
      children: [
        Container(
          width: 40,
          height: 40,
          decoration: BoxDecoration(
            color: AppColors.amber,
            borderRadius: BorderRadius.circular(12),
            boxShadow: [
              BoxShadow(
                color: AppColors.amber.withValues(alpha: 0.45),
                blurRadius: 18,
              ),
            ],
          ),
          child: const Icon(
            Icons.speed_rounded,
            color: AppColors.onAmber,
            size: 24,
          ),
        ),
        const SizedBox(width: 12),
        Text(
          'AutoIntel',
          style: Theme.of(
            context,
          ).textTheme.headlineSmall?.copyWith(fontSize: 24),
        ),
      ],
    );
  }
}

final _emailPattern = RegExp(r'^[^@\s]+@[^@\s]+\.[^@\s]+$');

bool isValidEmail(String email) => _emailPattern.hasMatch(email);

/// Why a new password is too weak, or null when it's fine.
String? passwordProblem(String password) {
  if (password.length < 8) return 'At least 8 characters';
  if (!password.contains(RegExp(r'[A-Za-z]')) ||
      !password.contains(RegExp(r'[0-9]'))) {
    return 'Use letters and numbers';
  }
  return null;
}

class _OrDivider extends StatelessWidget {
  const _OrDivider();

  @override
  Widget build(BuildContext context) {
    final color = Theme.of(context).colorScheme.onSurfaceVariant;
    return Row(
      children: [
        const Expanded(child: Divider()),
        Padding(
          padding: const EdgeInsets.symmetric(horizontal: 12),
          child: Text('or', style: TextStyle(color: color)),
        ),
        const Expanded(child: Divider()),
      ],
    );
  }
}

/// An inline error or success message.
class MessageBanner extends StatelessWidget {
  final String message;
  final bool isError;

  const MessageBanner({
    super.key,
    required this.message,
    required this.isError,
  });

  @override
  Widget build(BuildContext context) {
    final lamp = isError ? AppColors.red : AppColors.green;
    return Semantics(
      liveRegion: true,
      child: Container(
        padding: const EdgeInsets.fromLTRB(14, 12, 14, 12),
        decoration: BoxDecoration(
          color: lamp.withValues(alpha: 0.1),
          borderRadius: BorderRadius.circular(AppRadii.control),
          border: Border.all(color: lamp.withValues(alpha: 0.35)),
        ),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Padding(
              padding: const EdgeInsets.only(top: 5),
              child: StatusLamp(color: lamp, size: 9),
            ),
            const SizedBox(width: 12),
            Expanded(
              child: Text(
                message,
                style: const TextStyle(color: AppColors.text, height: 1.35),
              ),
            ),
          ],
        ),
      ),
    );
  }
}
