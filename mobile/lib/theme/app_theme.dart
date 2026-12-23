import 'package:flutter/material.dart';

/// AutoIntel's look: a car's instrument cluster at night.
///
/// The surfaces are asphalt and gunmetal and stay quiet so photos and data
/// carry the screen. Colour is used the way a dashboard uses warning lamps,
/// so it always means something: amber is "check this" and the main action,
/// red is "stop", green is "fine". Nothing else is brightly coloured.
class AppColors {
  static const ink = Color(0xFF12171C); // asphalt: the page
  static const panel = Color(0xFF1A2128); // gunmetal: grouped content
  static const raised = Color(0xFF232C35); // controls on a panel
  static const line = Color(0xFF2E3943);
  static const text = Color(0xFFEDF1F4); // cluster backlight
  static const muted = Color(0xFF8E9BA7);

  static const amber = Color(0xFFF5A623); // check lamp, primary action
  static const amberDeep = Color(0xFFC7801A);
  static const onAmber = Color(0xFF1C1203);
  static const red = Color(0xFFFF5247); // stop lamp
  static const green = Color(0xFF34D399); // all-clear lamp
  static const blue = Color(0xFF6CB4EE); // headlight blue: information
}

/// Font families bundled in assets/fonts (SIL Open Font License).
class AppFonts {
  /// Barlow takes after highway signs and number plates: plain, legible at
  /// a glance, and at home on a car app.
  static const body = 'Barlow';

  /// The condensed cut sets headlines, fault codes and gauge readouts, where
  /// big numbers have to fit in a narrow space.
  static const display = 'BarlowCondensed';
}

/// Corner radii follow hierarchy rather than one value everywhere: photos and
/// heroes are the softest, rows and inputs the tightest.
class AppRadii {
  static const hero = 28.0;
  static const panel = 20.0;
  static const control = 14.0;
}

/// Text styles that the Material text theme has no slot for.
class AppText {
  /// Big condensed readout: gauge values, fault codes, totals.
  static const readout = TextStyle(
    fontFamily: AppFonts.display,
    fontWeight: FontWeight.w600,
    fontSize: 34,
    height: 1.0,
    letterSpacing: -0.2,
    fontFeatures: [FontFeature.tabularFigures()],
  );
}

/// Whether to skip decorative motion. Honours the system "remove animations"
/// setting; motion that answers a tap still plays, but shorter.
bool reduceMotion(BuildContext context) =>
    MediaQuery.maybeDisableAnimationsOf(context) ?? false;

ThemeData buildAppTheme() {
  const scheme = ColorScheme.dark(
    primary: AppColors.amber,
    onPrimary: AppColors.onAmber,
    primaryContainer: Color(0xFF3B2A0E),
    onPrimaryContainer: Color(0xFFFFD9A1),
    secondary: AppColors.blue,
    onSecondary: Color(0xFF07192A),
    secondaryContainer: Color(0xFF16324A),
    onSecondaryContainer: Color(0xFFCDE6FA),
    tertiary: AppColors.green,
    onTertiary: Color(0xFF032016),
    surface: AppColors.ink,
    onSurface: AppColors.text,
    onSurfaceVariant: AppColors.muted,
    surfaceContainerLowest: Color(0xFF0D1115),
    surfaceContainerLow: Color(0xFF161C22),
    surfaceContainer: AppColors.panel,
    surfaceContainerHigh: AppColors.panel,
    surfaceContainerHighest: AppColors.raised,
    outline: AppColors.line,
    outlineVariant: Color(0xFF3A4652),
    error: AppColors.red,
    onError: Color(0xFF2B0603),
    errorContainer: Color(0xFF431612),
    onErrorContainer: Color(0xFFFFCFCA),
  );

  final base = ThemeData(
    useMaterial3: true,
    brightness: Brightness.dark,
    colorScheme: scheme,
    scaffoldBackgroundColor: AppColors.ink,
    fontFamily: AppFonts.body,
  );

  TextStyle display(
    TextStyle? s,
    double size, {
    FontWeight w = FontWeight.w600,
  }) => (s ?? const TextStyle()).copyWith(
    fontFamily: AppFonts.display,
    fontSize: size,
    fontWeight: w,
    height: 1.05,
    letterSpacing: -0.3,
  );

  final t = base.textTheme;
  final textTheme = t
      .copyWith(
        displayLarge: display(t.displayLarge, 56, w: FontWeight.w700),
        displayMedium: display(t.displayMedium, 46, w: FontWeight.w700),
        displaySmall: display(t.displaySmall, 38, w: FontWeight.w700),
        headlineLarge: display(t.headlineLarge, 34),
        headlineMedium: display(t.headlineMedium, 30),
        headlineSmall: display(t.headlineSmall, 26),
        titleLarge: t.titleLarge?.copyWith(
          fontSize: 20,
          fontWeight: FontWeight.w600,
          letterSpacing: -0.1,
        ),
        titleMedium: t.titleMedium?.copyWith(
          fontSize: 17,
          fontWeight: FontWeight.w600,
        ),
        titleSmall: t.titleSmall?.copyWith(
          fontSize: 15,
          fontWeight: FontWeight.w600,
        ),
        bodyLarge: t.bodyLarge?.copyWith(fontSize: 16, height: 1.45),
        bodyMedium: t.bodyMedium?.copyWith(fontSize: 15, height: 1.45),
        bodySmall: t.bodySmall?.copyWith(fontSize: 13, height: 1.4),
        labelLarge: t.labelLarge?.copyWith(
          fontSize: 15,
          fontWeight: FontWeight.w600,
        ),
      )
      .apply(bodyColor: AppColors.text, displayColor: AppColors.text);

  final controlShape = RoundedRectangleBorder(
    borderRadius: BorderRadius.circular(AppRadii.control),
  );

  return base.copyWith(
    textTheme: textTheme,
    splashFactory: InkSparkle.splashFactory,
    pageTransitionsTheme: const PageTransitionsTheme(
      builders: {
        TargetPlatform.android: FadeForwardsPageTransitionsBuilder(),
        TargetPlatform.windows: FadeForwardsPageTransitionsBuilder(),
      },
    ),
    appBarTheme: AppBarTheme(
      backgroundColor: AppColors.ink,
      foregroundColor: AppColors.text,
      surfaceTintColor: Colors.transparent,
      elevation: 0,
      scrolledUnderElevation: 0,
      centerTitle: false,
      titleTextStyle: textTheme.headlineSmall?.copyWith(fontSize: 26),
    ),
    cardTheme: CardThemeData(
      color: AppColors.panel,
      elevation: 0,
      margin: EdgeInsets.zero,
      clipBehavior: Clip.antiAlias,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(AppRadii.panel),
      ),
    ),
    listTileTheme: ListTileThemeData(
      iconColor: AppColors.muted,
      titleTextStyle: textTheme.bodyLarge?.copyWith(
        fontWeight: FontWeight.w600,
      ),
      subtitleTextStyle: textTheme.bodySmall?.copyWith(color: AppColors.muted),
      shape: controlShape,
    ),
    navigationBarTheme: NavigationBarThemeData(
      backgroundColor: AppColors.panel,
      surfaceTintColor: Colors.transparent,
      height: 68,
      elevation: 0,
      indicatorColor: AppColors.amber.withValues(alpha: 0.16),
      indicatorShape: const StadiumBorder(),
      labelTextStyle: WidgetStateProperty.resolveWith((states) {
        final selected = states.contains(WidgetState.selected);
        return TextStyle(
          fontFamily: AppFonts.body,
          fontSize: 12,
          fontWeight: selected ? FontWeight.w700 : FontWeight.w500,
          color: selected ? AppColors.amber : AppColors.muted,
        );
      }),
      iconTheme: WidgetStateProperty.resolveWith((states) {
        final selected = states.contains(WidgetState.selected);
        return IconThemeData(
          color: selected ? AppColors.amber : AppColors.muted,
          size: 24,
        );
      }),
    ),
    filledButtonTheme: FilledButtonThemeData(
      style: FilledButton.styleFrom(
        backgroundColor: AppColors.amber,
        foregroundColor: AppColors.onAmber,
        disabledBackgroundColor: AppColors.raised,
        disabledForegroundColor: AppColors.muted,
        minimumSize: const Size(48, 52),
        textStyle: const TextStyle(
          fontFamily: AppFonts.body,
          fontWeight: FontWeight.w700,
          fontSize: 16,
        ),
        shape: controlShape,
      ),
    ),
    outlinedButtonTheme: OutlinedButtonThemeData(
      style: OutlinedButton.styleFrom(
        foregroundColor: AppColors.text,
        minimumSize: const Size(48, 52),
        side: const BorderSide(color: AppColors.line, width: 1.2),
        textStyle: const TextStyle(
          fontFamily: AppFonts.body,
          fontWeight: FontWeight.w600,
          fontSize: 15,
        ),
        shape: controlShape,
      ),
    ),
    textButtonTheme: TextButtonThemeData(
      style: TextButton.styleFrom(
        foregroundColor: AppColors.amber,
        textStyle: const TextStyle(
          fontFamily: AppFonts.body,
          fontWeight: FontWeight.w600,
          fontSize: 15,
        ),
      ),
    ),
    iconButtonTheme: IconButtonThemeData(
      style: IconButton.styleFrom(foregroundColor: AppColors.text),
    ),
    inputDecorationTheme: InputDecorationTheme(
      filled: true,
      fillColor: AppColors.panel,
      contentPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 16),
      labelStyle: const TextStyle(color: AppColors.muted),
      floatingLabelStyle: const TextStyle(color: AppColors.amber),
      hintStyle: const TextStyle(color: AppColors.muted),
      prefixIconColor: AppColors.muted,
      suffixIconColor: AppColors.muted,
      border: OutlineInputBorder(
        borderRadius: BorderRadius.circular(AppRadii.control),
        borderSide: const BorderSide(color: AppColors.line),
      ),
      enabledBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(AppRadii.control),
        borderSide: const BorderSide(color: AppColors.line),
      ),
      focusedBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(AppRadii.control),
        borderSide: const BorderSide(color: AppColors.amber, width: 1.6),
      ),
      errorBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(AppRadii.control),
        borderSide: const BorderSide(color: AppColors.red),
      ),
      focusedErrorBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(AppRadii.control),
        borderSide: const BorderSide(color: AppColors.red, width: 1.6),
      ),
    ),
    dialogTheme: DialogThemeData(
      backgroundColor: AppColors.panel,
      surfaceTintColor: Colors.transparent,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(AppRadii.hero),
      ),
      titleTextStyle: textTheme.headlineSmall,
      contentTextStyle: textTheme.bodyMedium,
    ),
    bottomSheetTheme: const BottomSheetThemeData(
      backgroundColor: AppColors.panel,
      surfaceTintColor: Colors.transparent,
      showDragHandle: true,
      dragHandleColor: AppColors.line,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(
          top: Radius.circular(AppRadii.hero),
        ),
      ),
    ),
    snackBarTheme: SnackBarThemeData(
      behavior: SnackBarBehavior.floating,
      backgroundColor: AppColors.raised,
      contentTextStyle: textTheme.bodyMedium,
      shape: controlShape,
    ),
    chipTheme: ChipThemeData(
      backgroundColor: AppColors.raised,
      side: BorderSide.none,
      shape: const StadiumBorder(),
      labelStyle: textTheme.bodySmall?.copyWith(fontWeight: FontWeight.w600),
    ),
    switchTheme: SwitchThemeData(
      thumbColor: WidgetStateProperty.resolveWith(
        (s) => s.contains(WidgetState.selected)
            ? AppColors.onAmber
            : AppColors.muted,
      ),
      trackColor: WidgetStateProperty.resolveWith(
        (s) => s.contains(WidgetState.selected)
            ? AppColors.amber
            : AppColors.raised,
      ),
      trackOutlineColor: WidgetStateProperty.all(Colors.transparent),
    ),
    progressIndicatorTheme: const ProgressIndicatorThemeData(
      color: AppColors.amber,
      linearTrackColor: AppColors.raised,
    ),
    dividerTheme: const DividerThemeData(
      color: AppColors.line,
      thickness: 1,
      space: 1,
    ),
    floatingActionButtonTheme: FloatingActionButtonThemeData(
      backgroundColor: AppColors.amber,
      foregroundColor: AppColors.onAmber,
      elevation: 0,
      highlightElevation: 0,
      shape: controlShape,
      extendedTextStyle: const TextStyle(
        fontFamily: AppFonts.body,
        fontWeight: FontWeight.w700,
        fontSize: 15,
      ),
    ),
  );
}
