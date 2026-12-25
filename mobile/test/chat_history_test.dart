import 'package:autointel/models/chat_conversation.dart';
import 'package:autointel/screens/chat_history_screen.dart';
import 'package:autointel/screens/chat_screen.dart';
import 'package:autointel/services/api_service.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

/// A server holding saved chats in memory.
class FakeChatApi extends ApiService {
  final Map<String, SavedConversation> saved = {};
  final List<String?> sentWithId = [];
  int _next = 1;

  void seed(String id, String title, List<SavedChatMessage> messages) {
    saved[id] = SavedConversation(id: id, title: title, messages: messages);
  }

  @override
  Future<ChatReply> chat(
    List<Map<String, String>> messages, {
    String? conversationId,
  }) async {
    sentWithId.add(conversationId);
    final id = conversationId ?? 'new-${_next++}';
    final question = messages.last['content']!;
    final answer = 'Answer to $question';
    final old = saved[id];
    saved[id] = SavedConversation(
      id: id,
      title: old?.title ?? question,
      messages: [
        ...?old?.messages,
        SavedChatMessage(isUser: true, text: question),
        SavedChatMessage(isUser: false, text: answer),
      ],
    );
    return ChatReply(answer, conversationId: id);
  }

  @override
  Future<List<ChatConversationSummary>> listConversations() async => [
    for (final c in saved.values.toList().reversed)
      ChatConversationSummary(
        id: c.id,
        title: c.title,
        updatedAt: DateTime(2026, 12, 20, 9, 30),
        messageCount: c.messages.length,
      ),
  ];

  @override
  Future<SavedConversation> getConversation(String id) async => saved[id]!;

  @override
  Future<void> deleteConversation(String id) async => saved.remove(id);
}

Widget _app(Widget home) => MaterialApp(home: home);

void main() {
  testWidgets('a past conversation opens from history and continues in place', (
    tester,
  ) async {
    final api = FakeChatApi()
      ..seed('c1', 'Battery light on', const [
        SavedChatMessage(isUser: true, text: 'Battery light on'),
        SavedChatMessage(isUser: false, text: 'Check the alternator belt.'),
      ]);
    await tester.pumpWidget(_app(ChatScreen(api: api)));
    await tester.pumpAndSettle();

    await tester.tap(find.byTooltip('Chat history'));
    await tester.pumpAndSettle();
    expect(find.text('Chat history'), findsOneWidget);
    expect(find.text('Battery light on'), findsOneWidget);
    expect(find.textContaining('2 messages'), findsOneWidget);

    await tester.tap(find.text('Battery light on'));
    await tester.pumpAndSettle();
    expect(find.text('Check the alternator belt.'), findsOneWidget);

    await tester.enterText(find.byType(TextField), 'Is it safe to drive?');
    await tester.tap(find.byTooltip('Send'));
    await tester.pumpAndSettle();
    expect(find.text('Answer to Is it safe to drive?'), findsOneWidget);
    expect(api.sentWithId, ['c1']);
    expect(api.saved['c1']!.messages, hasLength(4));
  });

  testWidgets('a new chat is saved, and later messages go to the same one', (
    tester,
  ) async {
    final api = FakeChatApi();
    await tester.pumpWidget(_app(ChatScreen(api: api)));
    await tester.pumpAndSettle();

    await tester.enterText(find.byType(TextField), 'Oil change interval?');
    await tester.tap(find.byTooltip('Send'));
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField), 'And for diesel?');
    await tester.tap(find.byTooltip('Send'));
    await tester.pumpAndSettle();

    expect(api.sentWithId, [null, 'new-1']);
    expect(api.saved.keys, ['new-1']);

    // New chat starts over; its first message makes a second conversation.
    await tester.tap(find.byTooltip('New chat'));
    await tester.pumpAndSettle();
    expect(find.text('Ask me anything about your car'), findsOneWidget);
    await tester.enterText(find.byType(TextField), 'Tyre pressure?');
    await tester.tap(find.byTooltip('Send'));
    await tester.pumpAndSettle();
    expect(api.sentWithId.last, isNull);
    expect(api.saved, hasLength(2));
  });

  testWidgets('deleting a conversation asks first, then removes it', (
    tester,
  ) async {
    final api = FakeChatApi()
      ..seed('c1', 'Squeaky brakes', const [
        SavedChatMessage(isUser: true, text: 'Squeaky brakes'),
      ]);
    await tester.pumpWidget(_app(ChatHistoryScreen(api: api)));
    await tester.pumpAndSettle();

    await tester.tap(find.byTooltip('Delete conversation'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Cancel'));
    await tester.pumpAndSettle();
    expect(api.saved, contains('c1'));

    await tester.tap(find.byTooltip('Delete conversation'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Delete'));
    await tester.pumpAndSettle();
    expect(api.saved, isEmpty);
    expect(find.text('No conversations yet'), findsOneWidget);
  });

  testWidgets('no saved chats shows an explanation', (tester) async {
    await tester.pumpWidget(_app(ChatHistoryScreen(api: FakeChatApi())));
    await tester.pumpAndSettle();
    expect(find.text('No conversations yet'), findsOneWidget);
  });

  test('dates read as today, yesterday, or the date', () {
    final now = DateTime(2026, 12, 25, 18);
    expect(whenLabel(DateTime(2026, 12, 25, 14, 5), now: now), 'Today, 14:05');
    expect(
      whenLabel(DateTime(2026, 12, 24, 9, 12), now: now),
      'Yesterday, 09:12',
    );
    expect(whenLabel(DateTime(2026, 12, 3, 8), now: now), 'Dec 3, 2026');
  });
}
