import 'package:flutter/material.dart';
import 'package:intl/intl.dart';

import '../models/chat_conversation.dart';
import '../services/api_service.dart';
import '../theme/app_theme.dart';
import '../widgets/load_state.dart';
import '../widgets/visuals.dart';

/// The driver's saved AI mechanic conversations. Tapping one closes this
/// screen and returns its id, so the chat screen can open it.
class ChatHistoryScreen extends StatefulWidget {
  const ChatHistoryScreen({super.key, this.api, this.onDeleted});

  /// Injectable for tests. Defaults to a real [ApiService].
  final ApiService? api;

  /// Called with the id of each conversation the driver deletes.
  final void Function(String id)? onDeleted;

  @override
  State<ChatHistoryScreen> createState() => _ChatHistoryScreenState();
}

class _ChatHistoryScreenState extends State<ChatHistoryScreen> {
  late final ApiService _api = widget.api ?? ApiService();
  List<ChatConversationSummary> _conversations = [];
  bool _loading = true;
  String? _error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final conversations = await _api.listConversations();
      if (mounted) setState(() => _conversations = conversations);
    } catch (_) {
      if (mounted) {
        setState(
          () => _error =
              "Couldn't load your conversations. Check your connection and try again.",
        );
      }
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  Future<void> _delete(ChatConversationSummary conversation) async {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('Delete conversation?'),
        content: Text(
          '"${conversation.title}" and all its messages will be deleted. '
          'This can\'t be undone.',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context, false),
            child: const Text('Cancel'),
          ),
          FilledButton(
            style: FilledButton.styleFrom(
              backgroundColor: AppColors.red,
              foregroundColor: Colors.white,
            ),
            onPressed: () => Navigator.pop(context, true),
            child: const Text('Delete'),
          ),
        ],
      ),
    );
    if (confirmed != true || !mounted) return;
    final messenger = ScaffoldMessenger.of(context);
    try {
      await _api.deleteConversation(conversation.id);
      widget.onDeleted?.call(conversation.id);
      if (mounted) {
        setState(
          () => _conversations = [
            for (final c in _conversations)
              if (c.id != conversation.id) c,
          ],
        );
      }
      messenger.showSnackBar(
        const SnackBar(content: Text('Conversation deleted')),
      );
    } catch (_) {
      messenger.showSnackBar(
        const SnackBar(
          content: Text(
            "Couldn't delete the conversation. Check your connection and try again.",
          ),
        ),
      );
    }
  }

  @override
  Widget build(BuildContext context) {
    final Widget body;
    if (_loading && _conversations.isEmpty) {
      body = const LoadingView();
    } else if (_error != null && _conversations.isEmpty) {
      body = LoadErrorView(message: _error!, onRetry: _load);
    } else if (_conversations.isEmpty) {
      body = const Center(
        child: SingleChildScrollView(
          child: EmptyState(
            icon: Icons.forum_outlined,
            title: 'No conversations yet',
            message:
                'Questions you ask the AI mechanic are saved here, so you can '
                'come back to them later.',
          ),
        ),
      );
    } else {
      body = RefreshIndicator(
        onRefresh: _load,
        color: AppColors.amber,
        child: ListView.separated(
          padding: const EdgeInsets.fromLTRB(16, 12, 16, 32),
          itemCount: _conversations.length,
          separatorBuilder: (_, _) => const SizedBox(height: 10),
          itemBuilder: (context, index) {
            final c = _conversations[index];
            return Panel(
              padding: EdgeInsets.zero,
              child: ListTile(
                contentPadding: const EdgeInsets.fromLTRB(16, 6, 4, 6),
                leading: const Icon(
                  Icons.chat_bubble_outline_rounded,
                  color: AppColors.amber,
                ),
                title: Text(
                  c.title,
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                ),
                subtitle: Text(
                  '${whenLabel(c.updatedAt)} · ${c.messageCount} messages',
                  style: const TextStyle(color: AppColors.muted),
                ),
                trailing: IconButton(
                  tooltip: 'Delete conversation',
                  icon: const Icon(Icons.delete_outline_rounded),
                  onPressed: () => _delete(c),
                ),
                onTap: () => Navigator.pop(context, c.id),
              ),
            );
          },
        ),
      );
    }

    return Scaffold(
      appBar: AppBar(title: const Text('Chat history')),
      body: body,
    );
  }
}

/// "Today, 14:05", "Yesterday, 09:12" or "Dec 3, 2026".
String whenLabel(DateTime when, {DateTime? now}) {
  final today = DateUtils.dateOnly(now ?? DateTime.now());
  final day = DateUtils.dateOnly(when);
  final time = DateFormat('HH:mm').format(when);
  if (day == today) return 'Today, $time';
  if (day == today.subtract(const Duration(days: 1))) return 'Yesterday, $time';
  return DateFormat('MMM d, yyyy').format(when);
}
