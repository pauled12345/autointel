import 'package:flutter/painting.dart';

final _bold = RegExp(r'\*\*(.+?)\*\*|__(.+?)__');
final _bullet = RegExp(r'^(\s*)[-*•]\s+');
final _heading = RegExp(r'^\s*#{1,6}\s+');

/// The assistant's reply as styled text: the light markdown the model writes
/// (**bold**, "- " bullets, "# " headings) shown as it is meant to look
/// rather than with the raw symbols.
TextSpan chatReplySpan(String text, TextStyle? style) {
  final bold = (style ?? const TextStyle()).copyWith(
    fontWeight: FontWeight.w700,
  );
  final spans = <InlineSpan>[];
  final lines = text.split('\n');
  for (var i = 0; i < lines.length; i++) {
    var line = lines[i];
    var lineStyle = style;
    if (_heading.hasMatch(line)) {
      line = line.replaceFirst(_heading, '');
      lineStyle = bold;
    }
    line = line.replaceFirstMapped(_bullet, (m) => '${m[1]}• ');
    _addInline(spans, line, lineStyle, bold);
    if (i < lines.length - 1) spans.add(const TextSpan(text: '\n'));
  }
  return TextSpan(style: style, children: spans);
}

void _addInline(
  List<InlineSpan> spans,
  String line,
  TextStyle? style,
  TextStyle bold,
) {
  var start = 0;
  for (final m in _bold.allMatches(line)) {
    if (m.start > start) {
      spans.add(TextSpan(text: line.substring(start, m.start), style: style));
    }
    spans.add(TextSpan(text: m[1] ?? m[2], style: bold));
    start = m.end;
  }
  if (start < line.length) {
    spans.add(TextSpan(text: line.substring(start), style: style));
  }
}
