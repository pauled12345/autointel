import 'package:flutter/material.dart';

import '../theme/app_theme.dart';
import 'visuals.dart';

/// Shown in place of a list while it loads: the server may be waking up.
class LoadingView extends StatelessWidget {
  const LoadingView({super.key});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Center(
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          const SizedBox(
            width: 36,
            height: 36,
            child: CircularProgressIndicator(
              strokeWidth: 3,
              strokeCap: StrokeCap.round,
            ),
          ),
          const SizedBox(height: 18),
          Text('Loading…', style: theme.textTheme.titleSmall),
          const SizedBox(height: 4),
          Text(
            'The first load after a quiet spell can take up to a minute.',
            textAlign: TextAlign.center,
            style: theme.textTheme.bodySmall?.copyWith(
              color: theme.colorScheme.onSurfaceVariant,
            ),
          ),
        ],
      ),
    );
  }
}

/// Shown in place of a list that couldn't load, so "nothing here yet" is
/// never claimed when the real answer is "couldn't reach the server".
class LoadErrorView extends StatelessWidget {
  final String message;
  final VoidCallback onRetry;

  const LoadErrorView({
    super.key,
    required this.message,
    required this.onRetry,
  });

  @override
  Widget build(BuildContext context) {
    return Center(
      child: SingleChildScrollView(
        child: EmptyState(
          icon: Icons.cloud_off_rounded,
          title: "Couldn't reach AutoIntel",
          message: message,
          action: FilledButton.icon(
            onPressed: onRetry,
            icon: const Icon(Icons.refresh),
            label: const Text('Retry'),
          ),
        ),
      ),
    );
  }
}

/// Error text and the "may take a minute" hint for a dialog that is saving.
class SaveStatus extends StatelessWidget {
  final bool saving;
  final String? error;

  const SaveStatus({super.key, required this.saving, this.error});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    if (saving) {
      return Padding(
        padding: const EdgeInsets.only(top: 12),
        child: Text(
          'Saving… If the server was asleep this can take up to a minute.',
          style: theme.textTheme.bodySmall?.copyWith(
            color: theme.colorScheme.onSurfaceVariant,
          ),
        ),
      );
    }
    if (error == null) return const SizedBox.shrink();
    return Padding(
      padding: const EdgeInsets.only(top: 12),
      child: Text(
        error!,
        key: const Key('save-error'),
        style: theme.textTheme.bodySmall?.copyWith(
          color: theme.colorScheme.error,
        ),
      ),
    );
  }
}

/// The dialog's Save button: a spinner while saving, disabled meanwhile.
class SaveButton extends StatelessWidget {
  final bool saving;
  final VoidCallback onPressed;

  const SaveButton({super.key, required this.saving, required this.onPressed});

  @override
  Widget build(BuildContext context) {
    return FilledButton(
      onPressed: saving ? null : onPressed,
      child: saving
          ? const SizedBox(
              height: 18,
              width: 18,
              child: CircularProgressIndicator(strokeWidth: 2),
            )
          : const Text('Save'),
    );
  }
}

/// A dialog's date row; tap to pick a date.
///
/// It has its own [Material] so its background scrolls with it. A bare
/// ListTile's tileColor is painted on the dialog's Material instead, and
/// stays behind as an empty box when the keyboard scrolls the form.
class DateRow extends StatelessWidget {
  final String text;
  final VoidCallback? onTap;

  const DateRow({super.key, required this.text, required this.onTap});

  @override
  Widget build(BuildContext context) {
    return Material(
      color: AppColors.raised,
      borderRadius: BorderRadius.circular(AppRadii.control),
      clipBehavior: Clip.antiAlias,
      child: ListTile(
        contentPadding: const EdgeInsets.symmetric(horizontal: 12),
        leading: const Icon(Icons.event_rounded),
        title: Text(text),
        trailing: const Icon(Icons.edit_calendar_rounded, size: 20),
        onTap: onTap,
      ),
    );
  }
}
