import 'dart:ui' show ImageFilter;

import 'package:flutter/material.dart';

import '../theme/app_theme.dart';

/// Bundled photos (CC0, see assets/images/CREDITS.md).
class AppImages {
  static const _dir = 'assets/images';
  static const highwayTrails = '$_dir/highway_trails.jpg';
  static const roadNight = '$_dir/road_night.jpg';
  static const interchange = '$_dir/interchange.jpg';
  static const garageCar = '$_dir/garage_car.jpg';
  static const parkingGarage = '$_dir/parking_garage.jpg';
  static const engineBelts = '$_dir/engine_belts.jpg';
  static const mechanicOil = '$_dir/mechanic_oil.jpg';
  static const fuelPump = '$_dir/fuel_pump.jpg';
  static const dashHighway = '$_dir/dash_highway.jpg';
  static const dashControls = '$_dir/dash_controls.jpg';

  static const all = [
    highwayTrails,
    roadNight,
    interchange,
    garageCar,
    parkingGarage,
    engineBelts,
    mechanicOil,
    fuelPump,
    dashHighway,
    dashControls,
  ];

  /// Decodes every photo once so screens don't flash in as they open.
  static Future<void> precacheAll(BuildContext context) => Future.wait([
    for (final path in all) precacheImage(AssetImage(path), context),
  ]);
}

/// A photo that fills its box, darkened towards [scrimEnd] so text placed
/// there stays readable. With [settle] the photo eases back from a slight
/// zoom when it first appears, like a camera finding focus; the system
/// "remove animations" setting turns that off.
class PhotoBackdrop extends StatefulWidget {
  final String asset;
  final Alignment alignment;
  final bool settle;

  /// Where the scrim is darkest, and how far up it reaches (0 to 1).
  final Alignment scrimEnd;
  final double scrimReach;

  /// Extra all-over darkening, for photos behind dense content.
  final double dim;

  /// Darkens the top edge too, for a photo with an app bar title on it.
  final bool topShade;

  const PhotoBackdrop({
    super.key,
    required this.asset,
    this.alignment = Alignment.center,
    this.settle = false,
    this.scrimEnd = Alignment.bottomCenter,
    this.scrimReach = 0.75,
    this.dim = 0.15,
    this.topShade = false,
  });

  @override
  State<PhotoBackdrop> createState() => _PhotoBackdropState();
}

class _PhotoBackdropState extends State<PhotoBackdrop>
    with SingleTickerProviderStateMixin {
  late final AnimationController _settle = AnimationController(
    vsync: this,
    duration: const Duration(milliseconds: 2400),
  );
  bool _started = false;

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (_started) return;
    _started = true;
    if (widget.settle && !reduceMotion(context)) {
      _settle.forward();
    } else {
      _settle.value = 1;
    }
  }

  @override
  void dispose() {
    _settle.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    Widget photo = Image.asset(
      widget.asset,
      fit: BoxFit.cover,
      alignment: widget.alignment,
      gaplessPlayback: true,
      excludeFromSemantics: true,
      color: widget.dim > 0 ? Colors.black.withValues(alpha: widget.dim) : null,
      colorBlendMode: widget.dim > 0 ? BlendMode.darken : null,
    );
    if (widget.settle) {
      photo = AnimatedBuilder(
        animation: _settle,
        builder: (context, child) {
          final t = Curves.easeOutCubic.transform(_settle.value);
          return Opacity(
            opacity: (0.35 + t).clamp(0.0, 1.0),
            child: Transform.scale(scale: 1.14 - 0.14 * t, child: child),
          );
        },
        child: photo,
      );
    }
    final end = widget.scrimEnd;
    final reach = widget.scrimReach;
    // The photo fades out to transparent over the page colour, rather than
    // having a dark gradient painted on top: painted layers each blend into
    // the last, partly covered pixel row and leave a hairline at the edge.
    return ColoredBox(
      color: AppColors.ink,
      child: Stack(
        fit: StackFit.expand,
        children: [
          ShaderMask(
            blendMode: BlendMode.dstIn,
            shaderCallback: (rect) => LinearGradient(
              begin: Alignment(-end.x, -end.y),
              end: end,
              colors: const [
                Colors.white,
                Color(0x8CFFFFFF),
                Color(0x00FFFFFF),
              ],
              stops: [1 - reach, 1 - reach * 0.4, 0.98],
            ).createShader(rect),
            child: ClipRect(child: photo),
          ),
          if (widget.topShade)
            const DecoratedBox(
              decoration: BoxDecoration(
                gradient: LinearGradient(
                  begin: Alignment.topCenter,
                  end: Alignment(0, -0.2),
                  colors: [Color(0x99000000), Color(0x00000000)],
                ),
              ),
            ),
        ],
      ),
    );
  }
}

/// A collapsing header with a photo behind the title. The photo moves at a
/// slower rate than the list as it scrolls away.
class PhotoSliverAppBar extends StatelessWidget {
  final String title;
  final String asset;
  final Alignment alignment;
  final List<Widget>? actions;
  final double expandedHeight;

  /// Shown under the title while the header is open.
  final Widget? caption;

  const PhotoSliverAppBar({
    super.key,
    required this.title,
    required this.asset,
    this.alignment = Alignment.center,
    this.actions,
    this.expandedHeight = 230,
    this.caption,
  });

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final top = MediaQuery.paddingOf(context).top;
    return SliverAppBar(
      pinned: true,
      stretch: true,
      expandedHeight: expandedHeight,
      backgroundColor: AppColors.ink,
      actions: actions,
      flexibleSpace: LayoutBuilder(
        builder: (context, constraints) {
          final collapsed = kToolbarHeight + top;
          final range = expandedHeight + top - collapsed;
          final open = range <= 0
              ? 0.0
              : ((constraints.maxHeight - collapsed) / range).clamp(0.0, 1.0);
          return FlexibleSpaceBar(
            collapseMode: CollapseMode.parallax,
            stretchModes: const [StretchMode.zoomBackground],
            titlePadding: EdgeInsetsDirectional.only(
              start: 20,
              bottom: 14 + 22 * open,
              end: 20,
            ),
            expandedTitleScale: 1.55,
            title: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  title,
                  style: theme.textTheme.headlineSmall?.copyWith(fontSize: 24),
                ),
                if (caption != null && open > 0.6)
                  Opacity(
                    opacity: ((open - 0.6) / 0.4).clamp(0.0, 1.0),
                    child: DefaultTextStyle.merge(
                      style: theme.textTheme.bodySmall?.copyWith(
                        fontSize: 9,
                        color: AppColors.text.withValues(alpha: 0.8),
                      ),
                      child: caption!,
                    ),
                  ),
              ],
            ),
            background: PhotoBackdrop(
              asset: asset,
              alignment: alignment,
              scrimReach: 0.85,
              dim: 0.2,
              topShade: true,
            ),
          );
        },
      ),
    );
  }
}

/// A dashboard warning lamp: a dot with a soft glow. [pulse] makes it breathe
/// while something is in progress, so the driver can see the app is working.
class StatusLamp extends StatefulWidget {
  final Color color;
  final double size;
  final bool pulse;

  const StatusLamp({
    super.key,
    required this.color,
    this.size = 10,
    this.pulse = false,
  });

  @override
  State<StatusLamp> createState() => _StatusLampState();
}

class _StatusLampState extends State<StatusLamp>
    with SingleTickerProviderStateMixin {
  late final AnimationController _c = AnimationController(
    vsync: this,
    duration: const Duration(milliseconds: 1100),
  );

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    _sync();
  }

  @override
  void didUpdateWidget(StatusLamp oldWidget) {
    super.didUpdateWidget(oldWidget);
    _sync();
  }

  void _sync() {
    if (widget.pulse && !reduceMotion(context)) {
      if (!_c.isAnimating) _c.repeat(reverse: true);
    } else {
      _c
        ..stop()
        ..value = 1;
    }
  }

  @override
  void dispose() {
    _c.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return AnimatedBuilder(
      animation: _c,
      builder: (context, _) {
        final glow = widget.pulse ? 0.25 + 0.55 * _c.value : 0.55;
        return AnimatedContainer(
          duration: const Duration(milliseconds: 300),
          width: widget.size,
          height: widget.size,
          decoration: BoxDecoration(
            color: widget.color,
            shape: BoxShape.circle,
            boxShadow: [
              BoxShadow(
                color: widget.color.withValues(alpha: glow),
                blurRadius: widget.size * 1.4,
                spreadRadius: widget.size * 0.15,
              ),
            ],
          ),
        );
      },
    );
  }
}

/// A round, frosted button for icons that sit on top of a photo.
class GlassIconButton extends StatelessWidget {
  final Widget icon;
  final String tooltip;
  final VoidCallback? onPressed;

  const GlassIconButton({
    super.key,
    required this.icon,
    required this.tooltip,
    this.onPressed,
  });

  @override
  Widget build(BuildContext context) {
    return ClipOval(
      child: BackdropFilter(
        filter: ImageFilter.blur(sigmaX: 12, sigmaY: 12),
        child: Material(
          color: Colors.black.withValues(alpha: 0.28),
          child: IconButton(
            icon: icon,
            tooltip: tooltip,
            color: AppColors.text,
            onPressed: onPressed,
          ),
        ),
      ),
    );
  }
}

/// Shrinks slightly while pressed, so a large tappable photo feels physical.
class PressScale extends StatefulWidget {
  final Widget child;
  final VoidCallback? onTap;
  final BorderRadius borderRadius;
  final String? semanticLabel;

  const PressScale({
    super.key,
    required this.child,
    required this.onTap,
    this.borderRadius = const BorderRadius.all(Radius.circular(AppRadii.panel)),
    this.semanticLabel,
  });

  @override
  State<PressScale> createState() => _PressScaleState();
}

class _PressScaleState extends State<PressScale> {
  bool _down = false;

  void _set(bool down) {
    if (_down != down) setState(() => _down = down);
  }

  @override
  Widget build(BuildContext context) {
    return Semantics(
      button: true,
      label: widget.semanticLabel,
      child: AnimatedScale(
        scale: _down ? 0.97 : 1,
        duration: const Duration(milliseconds: 120),
        curve: Curves.easeOut,
        child: ClipRRect(
          borderRadius: widget.borderRadius,
          child: Stack(
            children: [
              widget.child,
              Positioned.fill(
                child: Material(
                  type: MaterialType.transparency,
                  child: InkWell(
                    onTap: widget.onTap,
                    onHighlightChanged: _set,
                    splashColor: AppColors.amber.withValues(alpha: 0.12),
                    highlightColor: Colors.white.withValues(alpha: 0.04),
                  ),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

/// A photo card with a title and one line of detail along the bottom.
class PhotoTile extends StatelessWidget {
  final String asset;
  final IconData icon;
  final String label;
  final String detail;
  final VoidCallback onTap;
  final Alignment alignment;
  final double height;

  const PhotoTile({
    super.key,
    required this.asset,
    required this.icon,
    required this.label,
    required this.detail,
    required this.onTap,
    this.alignment = Alignment.center,
    this.height = 168,
  });

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return PressScale(
      onTap: onTap,
      semanticLabel: '$label. $detail',
      child: SizedBox(
        height: height,
        child: Stack(
          fit: StackFit.expand,
          children: [
            PhotoBackdrop(
              asset: asset,
              alignment: alignment,
              scrimReach: 0.8,
              dim: 0.25,
            ),
            Padding(
              padding: const EdgeInsets.all(14),
              child: ExcludeSemantics(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Icon(icon, color: AppColors.amber, size: 22),
                    const Spacer(),
                    Text(
                      label,
                      style: theme.textTheme.titleMedium?.copyWith(
                        height: 1.15,
                      ),
                    ),
                    const SizedBox(height: 2),
                    Text(
                      detail,
                      maxLines: 2,
                      overflow: TextOverflow.ellipsis,
                      style: theme.textTheme.bodySmall?.copyWith(
                        color: AppColors.text.withValues(alpha: 0.72),
                      ),
                    ),
                  ],
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

/// What an empty list says instead: what belongs here and how to add it.
class EmptyState extends StatelessWidget {
  final IconData icon;
  final String title;
  final String message;
  final Widget? action;

  const EmptyState({
    super.key,
    required this.icon,
    required this.title,
    required this.message,
    this.action,
  });

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: 32, vertical: 40),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          Container(
            width: 72,
            height: 72,
            decoration: BoxDecoration(
              color: AppColors.panel,
              shape: BoxShape.circle,
              border: Border.all(color: AppColors.line),
            ),
            child: Icon(icon, size: 32, color: AppColors.muted),
          ),
          const SizedBox(height: 20),
          Text(
            title,
            textAlign: TextAlign.center,
            style: theme.textTheme.headlineSmall,
          ),
          const SizedBox(height: 8),
          ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 320),
            child: Text(
              message,
              textAlign: TextAlign.center,
              style: theme.textTheme.bodyMedium?.copyWith(
                color: AppColors.muted,
              ),
            ),
          ),
          if (action != null) ...[const SizedBox(height: 24), action!],
        ],
      ),
    );
  }
}

/// A heading for a group of content, with an optional trailing control.
class SectionHeader extends StatelessWidget {
  final String title;
  final Widget? trailing;
  final EdgeInsetsGeometry padding;

  const SectionHeader({
    super.key,
    required this.title,
    this.trailing,
    this.padding = const EdgeInsets.fromLTRB(4, 0, 4, 10),
  });

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: padding,
      child: Row(
        children: [
          Expanded(
            child: Text(title, style: Theme.of(context).textTheme.titleMedium),
          ),
          if (trailing != null) trailing!,
        ],
      ),
    );
  }
}

/// A rounded panel for grouped content: the quiet surface most things sit on.
class Panel extends StatelessWidget {
  final Widget child;
  final EdgeInsetsGeometry padding;
  final Color? color;
  final Color? borderColor;

  const Panel({
    super.key,
    required this.child,
    this.padding = const EdgeInsets.all(16),
    this.color,
    this.borderColor,
  });

  @override
  Widget build(BuildContext context) {
    // A Material rather than a decorated box, so list rows inside it can
    // still show their tap ripple.
    return Material(
      color: color ?? AppColors.panel,
      clipBehavior: Clip.antiAlias,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(AppRadii.panel),
        side: borderColor == null
            ? BorderSide.none
            : BorderSide(color: borderColor!),
      ),
      child: Padding(padding: padding, child: child),
    );
  }
}

/// Fades and lifts [child] into place once, [delay] after it first builds.
/// Used for the one entrance sequence on the home screen only.
class Reveal extends StatefulWidget {
  final Widget child;
  final Duration delay;

  const Reveal({super.key, required this.child, this.delay = Duration.zero});

  @override
  State<Reveal> createState() => _RevealState();
}

class _RevealState extends State<Reveal> with SingleTickerProviderStateMixin {
  static const _run = Duration(milliseconds: 560);

  late final AnimationController _c = AnimationController(
    vsync: this,
    duration: widget.delay + _run,
  );

  // The delay is the first part of the controller's run, so there is no
  // timer left pending if the widget goes away early.
  late final Animation<double> _t = CurvedAnimation(
    parent: _c,
    curve: Interval(
      widget.delay.inMicroseconds / (widget.delay + _run).inMicroseconds,
      1,
      curve: Curves.easeOutCubic,
    ),
  );
  bool _started = false;

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (_started) return;
    _started = true;
    if (reduceMotion(context)) {
      _c.value = 1;
    } else {
      _c.forward();
    }
  }

  @override
  void dispose() {
    _c.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return AnimatedBuilder(
      animation: _t,
      builder: (context, child) => Opacity(
        opacity: _t.value,
        child: Transform.translate(
          offset: Offset(0, 18 * (1 - _t.value)),
          child: child,
        ),
      ),
      child: widget.child,
    );
  }
}
