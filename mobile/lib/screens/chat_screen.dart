import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../services/api_service.dart';
import '../theme/app_theme.dart';
import '../utils/chat_text.dart';
import '../widgets/load_state.dart';
import '../widgets/visuals.dart';
import 'chat_history_screen.dart';
import 'paywall_screen.dart';

/// Full-screen AI chat assistant. Users can ask the AutoIntel assistant about
/// anything automotive — diagnostics, maintenance, fuel economy, and more.
class ChatScreen extends StatefulWidget {
  /// Optional message to send immediately (e.g. context about a fault code).
  final String? initialPrompt;

  /// A saved conversation to open and continue.
  final String? conversationId;

  /// Injectable for tests. Defaults to a real [ApiService].
  final ApiService? api;

  const ChatScreen({
    super.key,
    this.initialPrompt,
    this.conversationId,
    this.api,
  });

  @override
  State<ChatScreen> createState() => _ChatScreenState();
}

class _ChatMsg {
  final bool isUser;
  final String text;

  /// An app-side notice (error, limit), never sent back to the model.
  final bool isNotice;

  const _ChatMsg(this.isUser, this.text, {this.isNotice = false});
}

class _ChatScreenState extends State<ChatScreen> {
  late final ApiService _api = widget.api ?? ApiService();
  final TextEditingController _controller = TextEditingController();
  final ScrollController _scroll = ScrollController();
  final List<_ChatMsg> _messages = [];

  bool _busy = false;

  /// Where the server saves this chat; null until the first answer.
  String? _conversationId;

  /// Opening a saved conversation: in progress, or why it failed.
  bool _opening = false;
  String? _openError;
  String? _openingId;

  @override
  void initState() {
    super.initState();
    if (widget.conversationId != null) {
      _open(widget.conversationId!);
    } else if (widget.initialPrompt != null &&
        widget.initialPrompt!.isNotEmpty) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        _send(widget.initialPrompt!);
      });
    }
  }

  @override
  void dispose() {
    _controller.dispose();
    _scroll.dispose();
    super.dispose();
  }

  /// Loads a saved conversation into the screen, to read or continue.
  Future<void> _open(String id) async {
    setState(() {
      _opening = true;
      _openError = null;
      _openingId = id;
      _messages.clear();
      _conversationId = null;
    });
    try {
      final saved = await _api.getConversation(id);
      if (!mounted || _openingId != id) return;
      setState(() {
        _conversationId = saved.id;
        _messages.addAll([
          for (final m in saved.messages) _ChatMsg(m.isUser, m.text),
        ]);
      });
      _scrollToBottom(animate: false);
    } catch (_) {
      if (mounted && _openingId == id) {
        setState(
          () => _openError =
              "Couldn't open this conversation. Check your connection and try again.",
        );
      }
    } finally {
      if (mounted && _openingId == id) setState(() => _opening = false);
    }
  }

  void _newChat() {
    setState(() {
      _messages.clear();
      _conversationId = null;
      _openError = null;
      _openingId = null;
      _opening = false;
    });
    _controller.clear();
  }

  Future<void> _showHistory() async {
    final picked = await Navigator.of(context).push<String>(
      MaterialPageRoute(
        builder: (_) => ChatHistoryScreen(
          api: widget.api,
          onDeleted: (id) {
            if (id == _conversationId || id == _openingId) _newChat();
          },
        ),
      ),
    );
    if (picked != null && mounted && picked != _conversationId) _open(picked);
  }

  Future<void> _send(String text) async {
    final trimmed = text.trim();
    if (trimmed.isEmpty || _busy || _opening) return;

    setState(() {
      _messages.add(_ChatMsg(true, trimmed));
      _busy = true;
    });
    _controller.clear();
    _scrollToBottom();

    try {
      final reply = await _api.chat([
        for (final m in _messages)
          if (!m.isNotice)
            {'role': m.isUser ? 'user' : 'assistant', 'content': m.text},
      ], conversationId: _conversationId);
      if (mounted) {
        setState(() {
          _conversationId = reply.conversationId;
          _messages.add(_ChatMsg(false, reply.text));
        });
      }
    } on ProRequiredException {
      if (mounted) {
        setState(() {
          _messages.removeLast();
          _messages.add(
            const _ChatMsg(
              false,
              'The AI mechanic is part of AutoIntel Pro.',
              isNotice: true,
            ),
          );
        });
        Navigator.of(
          context,
        ).push(MaterialPageRoute(builder: (_) => const PaywallScreen()));
      }
    } on ChatLimitException catch (e) {
      if (mounted) {
        setState(() {
          // Unsent: keep it out of the history so a retry doesn't send it twice.
          _messages.removeLast();
          _controller.text = trimmed;
          _messages.add(_ChatMsg(false, e.message, isNotice: true));
        });
      }
    } catch (_) {
      if (mounted) {
        setState(() {
          _messages.removeLast();
          _controller.text = trimmed;
          _messages.add(
            const _ChatMsg(
              false,
              'Sorry, I could not reach the assistant. Please check your connection and try again.',
              isNotice: true,
            ),
          );
        });
      }
    } finally {
      if (mounted) setState(() => _busy = false);
      _scrollToBottom();
    }
  }

  void _scrollToBottom({bool animate = true}) {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!_scroll.hasClients) return;
      if (!animate) {
        _scroll.jumpTo(_scroll.position.maxScrollExtent);
        return;
      }
      _scroll.animateTo(
        _scroll.position.maxScrollExtent,
        duration: const Duration(milliseconds: 200),
        curve: Curves.easeOut,
      );
    });
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final showWelcome = _messages.isEmpty && !_opening && _openError == null;
    // Switching chats mid-answer would put the answer in the wrong one.
    final canSwitch = !_busy;
    return Scaffold(
      extendBodyBehindAppBar: showWelcome,
      appBar: AppBar(
        backgroundColor: showWelcome ? Colors.transparent : AppColors.ink,
        actions: [
          if (_messages.isNotEmpty || _openError != null)
            IconButton(
              tooltip: 'New chat',
              icon: const Icon(Icons.add_comment_outlined),
              onPressed: canSwitch ? _newChat : null,
            ),
          IconButton(
            tooltip: 'Chat history',
            icon: const Icon(Icons.history_rounded),
            onPressed: canSwitch ? _showHistory : null,
          ),
          const SizedBox(width: 4),
        ],
        title: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Text('AutoIntel Assistant'),
            Row(
              children: [
                const StatusLamp(color: AppColors.green, size: 7),
                const SizedBox(width: 6),
                Text(
                  'AI mechanic',
                  style: theme.textTheme.bodySmall?.copyWith(
                    color: AppColors.text.withValues(alpha: 0.8),
                  ),
                ),
              ],
            ),
          ],
        ),
      ),
      body: Column(
        children: [
          Expanded(
            child: _opening
                ? const LoadingView()
                : _openError != null
                ? LoadErrorView(
                    message: _openError!,
                    onRetry: () => _open(_openingId!),
                  )
                : _messages.isEmpty
                ? _EmptyChat(onPick: _send)
                : ListView.builder(
                    controller: _scroll,
                    padding: const EdgeInsets.fromLTRB(16, 12, 16, 12),
                    itemCount: _messages.length + (_busy ? 1 : 0),
                    itemBuilder: (context, index) {
                      if (index == _messages.length) {
                        return const _TypingBubble();
                      }
                      return _MessageBubble(
                        key: ValueKey(index),
                        message: _messages[index],
                      );
                    },
                  ),
          ),
          _buildInputBar(),
        ],
      ),
    );
  }

  Widget _buildInputBar() {
    return Container(
      decoration: const BoxDecoration(
        color: AppColors.ink,
        border: Border(top: BorderSide(color: AppColors.line)),
      ),
      child: SafeArea(
        top: false,
        child: Padding(
          padding: const EdgeInsets.fromLTRB(12, 10, 12, 10),
          child: Row(
            children: [
              Expanded(
                child: TextField(
                  controller: _controller,
                  maxLength: 4000,
                  maxLengthEnforcement: MaxLengthEnforcement.enforced,
                  buildCounter:
                      (
                        context, {
                        required currentLength,
                        required isFocused,
                        maxLength,
                      }) => null,
                  textInputAction: TextInputAction.send,
                  textCapitalization: TextCapitalization.sentences,
                  minLines: 1,
                  maxLines: 4,
                  onSubmitted: _send,
                  decoration: InputDecoration(
                    hintText: 'Ask about your car…',
                    isDense: true,
                    contentPadding: const EdgeInsets.symmetric(
                      horizontal: 18,
                      vertical: 14,
                    ),
                    border: OutlineInputBorder(
                      borderRadius: BorderRadius.circular(26),
                      borderSide: const BorderSide(color: AppColors.line),
                    ),
                    enabledBorder: OutlineInputBorder(
                      borderRadius: BorderRadius.circular(26),
                      borderSide: const BorderSide(color: AppColors.line),
                    ),
                    focusedBorder: OutlineInputBorder(
                      borderRadius: BorderRadius.circular(26),
                      borderSide: const BorderSide(
                        color: AppColors.amber,
                        width: 1.4,
                      ),
                    ),
                  ),
                ),
              ),
              const SizedBox(width: 8),
              IconButton.filled(
                tooltip: 'Send',
                style: IconButton.styleFrom(
                  backgroundColor: AppColors.amber,
                  foregroundColor: AppColors.onAmber,
                  disabledBackgroundColor: AppColors.raised,
                  fixedSize: const Size(50, 50),
                ),
                onPressed: _busy ? null : () => _send(_controller.text),
                icon: const Icon(Icons.arrow_upward_rounded),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

/// A message bubble that grows in from its own side when it first appears.
class _MessageBubble extends StatelessWidget {
  final _ChatMsg message;

  const _MessageBubble({super.key, required this.message});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final isUser = message.isUser;
    final maxWidth = MediaQuery.sizeOf(context).width * 0.8;

    final Widget bubble;
    if (message.isNotice) {
      bubble = Center(
        child: Container(
          margin: const EdgeInsets.symmetric(vertical: 8),
          padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
          constraints: BoxConstraints(maxWidth: maxWidth),
          decoration: BoxDecoration(
            color: AppColors.amber.withValues(alpha: 0.08),
            borderRadius: BorderRadius.circular(AppRadii.control),
            border: Border.all(color: AppColors.amber.withValues(alpha: 0.3)),
          ),
          child: Row(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Padding(
                padding: EdgeInsets.only(top: 6),
                child: StatusLamp(color: AppColors.amber, size: 8),
              ),
              const SizedBox(width: 10),
              Flexible(
                child: Text(message.text, style: theme.textTheme.bodyMedium),
              ),
            ],
          ),
        ),
      );
    } else {
      bubble = Align(
        alignment: isUser ? Alignment.centerRight : Alignment.centerLeft,
        child: Container(
          margin: const EdgeInsets.symmetric(vertical: 5),
          padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
          constraints: BoxConstraints(maxWidth: maxWidth),
          decoration: BoxDecoration(
            color: isUser ? AppColors.amber : AppColors.panel,
            border: isUser ? null : Border.all(color: AppColors.line),
            borderRadius: BorderRadius.only(
              topLeft: const Radius.circular(20),
              topRight: const Radius.circular(20),
              bottomLeft: Radius.circular(isUser ? 20 : 6),
              bottomRight: Radius.circular(isUser ? 6 : 20),
            ),
          ),
          child: isUser
              ? SelectableText(
                  message.text,
                  style: theme.textTheme.bodyLarge?.copyWith(
                    color: AppColors.onAmber,
                    fontWeight: FontWeight.w500,
                  ),
                )
              : SelectableText.rich(
                  chatReplySpan(
                    message.text,
                    theme.textTheme.bodyLarge?.copyWith(
                      color: AppColors.text,
                      fontWeight: FontWeight.w400,
                    ),
                  ),
                ),
        ),
      );
    }

    if (reduceMotion(context)) return bubble;
    return TweenAnimationBuilder<double>(
      tween: Tween(begin: 0, end: 1),
      duration: const Duration(milliseconds: 260),
      curve: Curves.easeOutCubic,
      builder: (context, t, child) => Opacity(
        opacity: t,
        child: Transform.scale(
          scale: 0.92 + 0.08 * t,
          alignment: isUser ? Alignment.bottomRight : Alignment.bottomLeft,
          child: child,
        ),
      ),
      child: bubble,
    );
  }
}

/// Three dots that rise in turn while the assistant is writing.
class _TypingBubble extends StatefulWidget {
  const _TypingBubble();

  @override
  State<_TypingBubble> createState() => _TypingBubbleState();
}

class _TypingBubbleState extends State<_TypingBubble>
    with SingleTickerProviderStateMixin {
  late final AnimationController _c = AnimationController(
    vsync: this,
    duration: const Duration(milliseconds: 1100),
  );

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (reduceMotion(context)) {
      _c.value = 0.5;
    } else if (!_c.isAnimating) {
      _c.repeat();
    }
  }

  @override
  void dispose() {
    _c.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return Semantics(
      label: 'The assistant is writing',
      child: Align(
        alignment: Alignment.centerLeft,
        child: Container(
          margin: const EdgeInsets.symmetric(vertical: 5),
          padding: const EdgeInsets.symmetric(horizontal: 18, vertical: 16),
          decoration: BoxDecoration(
            color: AppColors.panel,
            border: Border.all(color: AppColors.line),
            borderRadius: const BorderRadius.only(
              topLeft: Radius.circular(20),
              topRight: Radius.circular(20),
              bottomLeft: Radius.circular(6),
              bottomRight: Radius.circular(20),
            ),
          ),
          child: AnimatedBuilder(
            animation: _c,
            builder: (context, _) => Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                for (var i = 0; i < 3; i++) _dot((_c.value - i * 0.18) % 1.0),
              ],
            ),
          ),
        ),
      ),
    );
  }

  Widget _dot(double phase) {
    // A short hop at the start of each cycle, resting the remainder.
    final hop = phase < 0.4
        ? Curves.easeInOut.transform(1 - (phase / 0.2 - 1).abs())
        : 0.0;
    return Container(
      margin: const EdgeInsets.symmetric(horizontal: 3),
      child: Transform.translate(
        offset: Offset(0, -5 * hop),
        child: Container(
          width: 8,
          height: 8,
          decoration: BoxDecoration(
            color: Color.lerp(AppColors.muted, AppColors.amber, hop),
            shape: BoxShape.circle,
          ),
        ),
      ),
    );
  }
}

class _EmptyChat extends StatelessWidget {
  final void Function(String) onPick;

  const _EmptyChat({required this.onPick});

  static const _suggestions = [
    'Why is my check-engine light on?',
    'When should I change my oil?',
    'What makes a car burn more fuel?',
    'Is it safe to drive with the battery light on?',
  ];

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final top = MediaQuery.paddingOf(context).top;
    return ListView(
      padding: EdgeInsets.zero,
      children: [
        SizedBox(
          height: 250 + top,
          child: const PhotoBackdrop(
            asset: AppImages.dashHighway,
            alignment: Alignment(0, 0.2),
            settle: true,
            scrimReach: 0.75,
            dim: 0.1,
            topShade: true,
          ),
        ),
        Padding(
          padding: const EdgeInsets.fromLTRB(20, 0, 20, 24),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                'Ask me anything about your car',
                style: theme.textTheme.displaySmall,
              ),
              const SizedBox(height: 10),
              Text(
                'Diagnostics, maintenance, fuel economy — I\'m here to help.',
                style: theme.textTheme.bodyLarge?.copyWith(
                  color: AppColors.muted,
                ),
              ),
              const SizedBox(height: 24),
              for (final s in _suggestions)
                Padding(
                  padding: const EdgeInsets.only(bottom: 8),
                  child: Material(
                    color: AppColors.panel,
                    borderRadius: BorderRadius.circular(AppRadii.control),
                    child: InkWell(
                      borderRadius: BorderRadius.circular(AppRadii.control),
                      onTap: () => onPick(s),
                      child: Padding(
                        padding: const EdgeInsets.symmetric(
                          horizontal: 16,
                          vertical: 14,
                        ),
                        child: Row(
                          children: [
                            Expanded(
                              child: Text(s, style: theme.textTheme.bodyMedium),
                            ),
                            const Icon(
                              Icons.north_east_rounded,
                              size: 18,
                              color: AppColors.amber,
                            ),
                          ],
                        ),
                      ),
                    ),
                  ),
                ),
            ],
          ),
        ),
      ],
    );
  }
}
