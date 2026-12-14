import 'dart:convert';

/// A reference the backend verified the diagnosis against.
class DiagnosisSource {
  final String id;
  final String citation;

  const DiagnosisSource({required this.id, required this.citation});
}

/// A rich, structured AI diagnosis for a single fault code.
class AiDiagnosis {
  final String plainExplanation;
  final List<String> likelyCauses;
  final List<String> symptoms;
  final String severity;
  final String recommendedAction;
  final String repairDifficulty;
  final String estimatedCost;

  /// References the answer is grounded in. Empty means the answer came from
  /// the model's general knowledge and was not checked against the database.
  final List<DiagnosisSource> sources;

  /// How well the evidence supports the answer: "low", "medium" or "high".
  /// Set by the backend from what it retrieved, never by the model alone.
  final String confidence;

  /// "free" (verified database answer, no AI) or "pro" (AI-written).
  final String tier;

  /// Set when a Pro driver has used today's AI diagnoses, so this is the
  /// database answer instead; explains why.
  final String? limitMessage;

  const AiDiagnosis({
    required this.plainExplanation,
    this.likelyCauses = const [],
    this.symptoms = const [],
    this.severity = 'medium',
    this.recommendedAction = '',
    this.repairDifficulty = 'medium',
    this.estimatedCost = '',
    this.sources = const [],
    this.confidence = 'low',
    this.tier = 'pro',
    this.limitMessage,
  });

  /// The database answer because of the plan (not because of a daily limit).
  bool get isFree => tier == 'free' && limitMessage == null;

  bool get isGrounded => sources.isNotEmpty;

  /// Parses a backend `ai_explanation` value, which is a JSON string. Falls
  /// back to treating plain text as the explanation when it isn't JSON.
  factory AiDiagnosis.fromRaw(String? raw, {String fallbackSeverity = 'medium'}) {
    if (raw == null || raw.trim().isEmpty) {
      return AiDiagnosis(
        plainExplanation: 'No explanation available.',
        severity: fallbackSeverity,
      );
    }
    try {
      final decoded = jsonDecode(raw);
      if (decoded is Map<String, dynamic>) {
        return AiDiagnosis.fromJson(decoded);
      }
    } catch (_) {
      // not JSON — fall through to plain text
    }
    return AiDiagnosis(
      plainExplanation: raw.trim(),
      severity: fallbackSeverity,
    );
  }

  factory AiDiagnosis.fromJson(Map<String, dynamic> json) {
    return AiDiagnosis(
      plainExplanation: (json['plain_explanation'] as String?)?.trim() ?? '',
      likelyCauses: _stringList(json['likely_causes']),
      symptoms: _stringList(json['symptoms']),
      severity: (json['severity'] as String?) ?? 'medium',
      recommendedAction: (json['recommended_action'] as String?)?.trim() ?? '',
      repairDifficulty: (json['repair_difficulty'] as String?) ?? 'medium',
      estimatedCost: (json['estimated_cost'] as String?)?.trim() ?? '',
      sources: _sources(json['sources']),
      confidence: _confidence(json['confidence']),
      tier: json['tier'] == 'free' ? 'free' : 'pro',
      limitMessage: json['limit_reached'] == true
          ? ((json['limit_message'] as String?)?.trim().isNotEmpty == true
              ? (json['limit_message'] as String).trim()
              : "You've used today's AI diagnoses.")
          : null,
    );
  }

  static List<DiagnosisSource> _sources(dynamic value) {
    if (value is! List) return const [];
    return value
        .whereType<Map>()
        .map((e) => DiagnosisSource(
              id: (e['id'] ?? '').toString(),
              citation: (e['citation'] ?? '').toString().trim(),
            ))
        .where((s) => s.citation.isNotEmpty)
        .toList();
  }

  static String _confidence(dynamic value) {
    const allowed = {'low', 'medium', 'high'};
    final text = value?.toString().toLowerCase();
    return allowed.contains(text) ? text! : 'low';
  }

  static List<String> _stringList(dynamic value) {
    if (value is List) {
      return value
          .map((e) => e.toString().trim())
          .where((e) => e.isNotEmpty)
          .toList();
    }
    return const [];
  }
}
