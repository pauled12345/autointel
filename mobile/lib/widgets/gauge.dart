import 'dart:math' as math;

import 'package:flutter/material.dart';

import '../theme/app_theme.dart';

/// A round instrument for one live reading (RPM, speed, coolant…).
///
/// When [sweep] is true the needle does what a real cluster does at
/// ignition: it swings to full scale and settles back onto the reading. That
/// is the app's one signature motion and plays once, when live data first
/// arrives. After that the arc follows the reading smoothly.
class LiveGauge extends StatefulWidget {
  final String label;
  final String unit;
  final double value;
  final double max;
  final int decimals;

  /// Readings at or above this are drawn in the red "stop" colour.
  final double? warnAt;

  final bool sweep;

  const LiveGauge({
    super.key,
    required this.label,
    required this.unit,
    required this.value,
    required this.max,
    this.decimals = 0,
    this.warnAt,
    this.sweep = false,
  });

  @override
  State<LiveGauge> createState() => _LiveGaugeState();
}

class _LiveGaugeState extends State<LiveGauge> with TickerProviderStateMixin {
  late final AnimationController _sweep = AnimationController(
    vsync: this,
    duration: const Duration(milliseconds: 1500),
  );

  /// Eases the arc between readings, which arrive about once a second.
  late final AnimationController _follow = AnimationController(
    vsync: this,
    duration: const Duration(milliseconds: 450),
  );
  double _from = 0;
  double _to = 0;
  bool _started = false;

  double get _target =>
      widget.max <= 0 ? 0 : (widget.value / widget.max).clamp(0.0, 1.0);

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (_started) return;
    _started = true;
    _to = _target;
    _from = _to;
    _follow.value = 1;
    if (widget.sweep && !reduceMotion(context)) {
      _sweep.forward();
    } else {
      _sweep.value = 1;
    }
  }

  @override
  void didUpdateWidget(LiveGauge old) {
    super.didUpdateWidget(old);
    final next = _target;
    if (next != _to) {
      _from = _current();
      _to = next;
      if (reduceMotion(context)) {
        _follow.value = 1;
      } else {
        _follow.forward(from: 0);
      }
    }
  }

  @override
  void dispose() {
    _sweep.dispose();
    _follow.dispose();
    super.dispose();
  }

  double _followed() =>
      _from + (_to - _from) * Curves.easeOutCubic.transform(_follow.value);

  /// Up to full scale over the first 45%, then back down onto the reading.
  double _current() {
    final reading = _followed();
    final s = _sweep.value;
    if (s >= 1) return reading;
    if (s < 0.45) return Curves.easeOutCubic.transform(s / 0.45);
    final back = Curves.easeInOutCubic.transform((s - 0.45) / 0.55);
    return 1 + (reading - 1) * back;
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final warn = widget.warnAt != null && widget.value >= widget.warnAt!;
    final color = warn ? AppColors.red : AppColors.amber;
    final valueText = widget.value.toStringAsFixed(widget.decimals);
    return Semantics(
      label: '${widget.label}: $valueText ${widget.unit}',
      child: Container(
        padding: const EdgeInsets.fromLTRB(12, 14, 12, 12),
        decoration: BoxDecoration(
          color: AppColors.panel,
          borderRadius: BorderRadius.circular(AppRadii.panel),
          border: Border.all(
            color: warn ? AppColors.red.withValues(alpha: 0.5) : AppColors.line,
          ),
        ),
        child: ExcludeSemantics(
          child: Column(
            children: [
              Expanded(
                child: AnimatedBuilder(
                  animation: Listenable.merge([_sweep, _follow]),
                  builder: (context, _) => CustomPaint(
                    painter: _GaugePainter(
                      fraction: _current(),
                      color: color,
                      redFrom: widget.warnAt == null || widget.max <= 0
                          ? null
                          : widget.warnAt! / widget.max,
                    ),
                    child: Center(
                      child: Padding(
                        padding: const EdgeInsets.only(top: 10),
                        child: Column(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            FittedBox(
                              child: Text(
                                valueText,
                                style: AppText.readout.copyWith(
                                  fontSize: 30,
                                  color: warn ? AppColors.red : AppColors.text,
                                ),
                              ),
                            ),
                            Text(
                              widget.unit,
                              style: theme.textTheme.bodySmall?.copyWith(
                                color: AppColors.muted,
                                fontSize: 12,
                              ),
                            ),
                          ],
                        ),
                      ),
                    ),
                  ),
                ),
              ),
              const SizedBox(height: 6),
              Text(
                widget.label,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: theme.textTheme.bodySmall?.copyWith(
                  fontWeight: FontWeight.w600,
                  color: AppColors.text.withValues(alpha: 0.85),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _GaugePainter extends CustomPainter {
  final double fraction;
  final Color color;

  /// Where the red zone starts on the scale (0 to 1), if this reading has one.
  final double? redFrom;

  _GaugePainter({required this.fraction, required this.color, this.redFrom});

  static const _start = math.pi * 0.75; // 7:30 on a clock face
  static const _span = math.pi * 1.5; // to 4:30

  @override
  void paint(Canvas canvas, Size size) {
    final side = math.min(size.width, size.height * 1.12);
    final radius = side / 2 - 6;
    final center = Offset(size.width / 2, size.height / 2 + radius * 0.12);
    final rect = Rect.fromCircle(center: center, radius: radius);

    // Tick marks every twentieth of the scale; the ones past the warning
    // point are red, as on a rev counter.
    for (var i = 0; i <= 20; i++) {
      final major = i % 2 == 0;
      final a = _start + _span * i / 20;
      final outer = radius + 1;
      final inner = radius - (major ? 9 : 5);
      final tick = Paint()
        ..color =
            (redFrom != null && i / 20 >= redFrom!
                    ? AppColors.red
                    : AppColors.muted)
                .withValues(alpha: major ? 0.7 : 0.35)
        ..strokeWidth = major ? 2 : 1.2
        ..strokeCap = StrokeCap.round;
      canvas.drawLine(
        center + Offset(math.cos(a), math.sin(a)) * inner,
        center + Offset(math.cos(a), math.sin(a)) * outer,
        tick,
      );
    }

    final track = Paint()
      ..color = AppColors.raised
      ..style = PaintingStyle.stroke
      ..strokeWidth = 7
      ..strokeCap = StrokeCap.round;
    canvas.drawArc(rect.deflate(14), _start, _span, false, track);

    if (fraction <= 0.001) return;
    final sweep = _span * fraction;
    final glow = Paint()
      ..color = color.withValues(alpha: 0.35)
      ..style = PaintingStyle.stroke
      ..strokeWidth = 11
      ..strokeCap = StrokeCap.round
      ..maskFilter = const MaskFilter.blur(BlurStyle.normal, 6);
    canvas.drawArc(rect.deflate(14), _start, sweep, false, glow);
    final arc = Paint()
      ..color = color
      ..style = PaintingStyle.stroke
      ..strokeWidth = 7
      ..strokeCap = StrokeCap.round;
    canvas.drawArc(rect.deflate(14), _start, sweep, false, arc);

    // Needle tip: a bright dot at the end of the arc.
    final a = _start + sweep;
    final tip = center + Offset(math.cos(a), math.sin(a)) * (radius - 14);
    canvas.drawCircle(tip, 5, Paint()..color = AppColors.text);
    canvas.drawCircle(tip, 2.5, Paint()..color = color);
  }

  @override
  bool shouldRepaint(_GaugePainter old) =>
      old.fraction != fraction || old.color != color || old.redFrom != redFrom;
}
