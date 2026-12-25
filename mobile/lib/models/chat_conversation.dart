/// One saved AI mechanic conversation, as the history list shows it.
class ChatConversationSummary {
  final String id;
  final String title;
  final DateTime updatedAt;
  final int messageCount;

  const ChatConversationSummary({
    required this.id,
    required this.title,
    required this.updatedAt,
    required this.messageCount,
  });

  factory ChatConversationSummary.fromJson(Map<String, dynamic> json) =>
      ChatConversationSummary(
        id: json['id'] as String,
        title: json['title'] as String? ?? 'Conversation',
        updatedAt: DateTime.parse(json['updated_at'] as String).toLocal(),
        messageCount: json['message_count'] as int? ?? 0,
      );
}

/// One message in a saved conversation.
class SavedChatMessage {
  final bool isUser;
  final String text;

  const SavedChatMessage({required this.isUser, required this.text});

  factory SavedChatMessage.fromJson(Map<String, dynamic> json) =>
      SavedChatMessage(
        isUser: json['role'] == 'user',
        text: json['content'] as String? ?? '',
      );
}

/// A saved conversation with its messages, oldest first.
class SavedConversation {
  final String id;
  final String title;
  final List<SavedChatMessage> messages;

  const SavedConversation({
    required this.id,
    required this.title,
    required this.messages,
  });

  factory SavedConversation.fromJson(Map<String, dynamic> json) =>
      SavedConversation(
        id: json['id'] as String,
        title: json['title'] as String? ?? 'Conversation',
        messages: [
          for (final m in (json['messages'] as List? ?? const []))
            SavedChatMessage.fromJson(m as Map<String, dynamic>),
        ],
      );
}

/// The assistant's answer, and the conversation it was saved in (null when
/// the server didn't save it).
class ChatReply {
  final String text;
  final String? conversationId;

  const ChatReply(this.text, {this.conversationId});
}
