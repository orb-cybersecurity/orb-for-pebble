"""Keep the release logging and readable calendar colors."""
import re

PEBBLE = 'pebble/src/commonMain/kotlin/coredevices/pebble/'


def apply(parent):
    def r(path, old, new):
        count = (parent.APP / path).read_text().count(old)
        if count < 1: raise parent.ApplyError(f'{path}: missing repair anchor {old[:100]!r}')
        parent.edit(path, re.escape(old), lambda _: new, expect=count)
    r('libpebble3/build.gradle.kts', 'getByName("androidHostTest").dependencies {', 'getByName("androidHostTest").dependencies {\n            implementation("org.mockito:mockito-core:5.24.0")')
    r('pebble/build.gradle.kts', 'getByName("androidHostTest").kotlin.srcDir("../libpebble3/src/fuzzSupport/kotlin")', 'getByName("androidHostTest").kotlin.srcDir("../libpebble3/src/fuzzSupport/kotlin")\n        getByName("androidHostTest").dependencies { implementation("org.mockito:mockito-core:5.24.0") }')
    _colors(parent, r)
    from tools import apply_release_logs
    apply_release_logs.apply(parent)


def _colors(parent, r):
    path = PEBBLE + 'ui/CalendarScreen.kt'
    r(path, 'MaterialTheme.colorScheme.onPrimary', 'MaterialTheme.colorScheme.onErrorContainer')
    r(path, 'orbAccent', 'MaterialTheme.colorScheme.primary')
    # The old accent import is no longer used.
    parent.edit(path, r'^import theme.MaterialTheme.colorScheme.primary\n', '', expect=1)

    for name in ('WatchSettingsScreen.kt', 'LockerUtil.kt', 'LanguagePackDialogs.kt', 'Vibrations.kt'):
        path = PEBBLE + 'ui/' + name
        r(path, 'import theme.orbAccent\n', '')
        r(path, 'orbAccent', 'MaterialTheme.colorScheme.primary')

    path = PEBBLE + 'ui/InstallReview.kt'
    r(path, 'MaterialTheme.colorScheme.secondaryContainer.copy(alpha = 0.4f)', 'MaterialTheme.colorScheme.secondaryContainer')
    r(path, 'MaterialTheme.colorScheme.onSecondaryContainer.copy(alpha = 0.6f)', 'MaterialTheme.colorScheme.onSecondaryContainer')
