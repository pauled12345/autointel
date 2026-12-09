import 'dart:convert';

import 'package:autointel/models/ai_diagnosis.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('parses sources and confidence from a grounded backend answer', () {
    final raw = jsonEncode({
      'plain_explanation': 'Lean mixture on bank 1.',
      'likely_causes': ['Air leak after the air flow sensor'],
      'severity': 'medium',
      'estimated_cost': '€20 - €600 (OBDex estimate)',
      'sources': [
        {'id': 'S1', 'citation': 'OBDex P0171 - System Too Lean Bank 1'},
        {'id': 'S2', 'citation': ''},
      ],
      'confidence': 'MEDIUM',
    });

    final d = AiDiagnosis.fromRaw(raw);

    expect(d.isGrounded, isTrue);
    expect(d.sources.single.citation, 'OBDex P0171 - System Too Lean Bank 1');
    expect(d.confidence, 'medium');
    expect(d.estimatedCost, contains('€20'));
  });

  test('answers saved before grounding existed load as unverified', () {
    final d = AiDiagnosis.fromRaw(jsonEncode({'plain_explanation': 'Old answer.'}));
    expect(d.isGrounded, isFalse);
    expect(d.confidence, 'low');
  });

  test('unknown confidence values fall back to low', () {
    final d = AiDiagnosis.fromRaw(jsonEncode({'plain_explanation': 'x', 'confidence': 'certain'}));
    expect(d.confidence, 'low');
  });

  test('free-tier answers are flagged so the app can offer Pro', () {
    expect(AiDiagnosis.fromRaw(jsonEncode({'plain_explanation': 'x', 'tier': 'free'})).isFree, isTrue);
    expect(AiDiagnosis.fromRaw(jsonEncode({'plain_explanation': 'x', 'tier': 'pro'})).isFree, isFalse);
    // Answers saved before tiers existed were AI-written.
    expect(AiDiagnosis.fromRaw(jsonEncode({'plain_explanation': 'x'})).isFree, isFalse);
  });
}
