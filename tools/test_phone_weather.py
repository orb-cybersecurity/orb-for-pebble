#!/usr/bin/env python3
"""Offline checks of the applied source for weather from a weather app on the phone."""
from pathlib import Path
import re
import sqlite3
import unittest

APP = Path(__file__).resolve().parents[1] / "mobileapp"
PEBBLE = APP / "pebble/src"
WEATHER = PEBBLE / "commonMain/kotlin/coredevices/pebble/weather"
ANDROID = PEBBLE / "androidMain/kotlin/coredevices/pebble/weather/phone"
LIBRARY = APP / "libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon"


def code(path: Path) -> str:
    """The source without its comments."""
    text = re.sub(r"/\*.*?\*/", "", path.read_text(), flags=re.S)
    return re.sub(r"(?m)(^|\s)//.*$", "", text)


class NoWeatherServiceTest(unittest.TestCase):
    def test_no_weather_code_can_reach_the_network_or_look_up_a_place(self):
        sources = [*WEATHER.rglob("*.kt"), *ANDROID.rglob("*.kt")]
        self.assertGreater(len(sources), 10)
        for path in sources:
            for word in ("HttpClient", "io.ktor", "java.net", "WebServices", "eocoder", "SystemGeolocation",
                         "getCurrentPosition"):
                with self.subTest(path=path.name, word=word):
                    self.assertNotIn(word, code(path))

    def test_no_source_names_the_service(self):
        for module in ("pebble", "util", "libpebble3", "composeApp", "androidApp"):
            for path in (APP / module / "src").rglob("*"):
                if path.suffix in (".kt", ".xml") and "Test" not in str(path):
                    self.assertNotIn("weather-api.repebble.com", path.read_text(), path)


class ReceiverTest(unittest.TestCase):
    def test_the_receiver_opens_and_answers_nothing(self):
        source = code(ANDROID / "PhoneWeatherReceiver.kt")
        receiver, extras = source.split("private class IntentExtras")
        self.assertNotRegex(receiver, r"xtra\(|\.extras|getBundle|goAsync|setResult|resultCode|resultData|abortBroadcast|\.data\b")
        self.assertEqual(['getByteArrayExtra("WeatherGz")', 'getStringExtra("WeatherJson")'],
                         re.findall(r"intent\.(\w+\([^)]*\))", extras))
        self.assertIn("catch (e: Throwable)", receiver)

    def test_the_marker_and_the_weather_are_outside_the_backup(self):
        source = code(ANDROID / "AndroidPhoneWeather.kt")
        self.assertEqual(1, source.count("File(context."))
        self.assertIn("File(context.noBackupFilesDir, name)", source)

    def test_the_log_names_no_place(self):
        # An error's own text can hold what the payload held, so only its class is logged.
        for path in [*(WEATHER / "phone").rglob("*.kt"), *ANDROID.rglob("*.kt")]:
            for line in re.findall(r"\bl?ogger[^\n]*\.[vdiwe](?:\([^)]*\))? ?\{[^\n]*", code(path)):
                for value in re.findall(r"\$\{?([\w.:]+)", line):
                    self.assertIn(value, ("reason", "name", "stored.size", "e::class.simpleName"), line)
                self.assertNotRegex(line, r"\.[vdiwe]\(e\)")


class WatchRecordsTest(unittest.TestCase):
    def test_clearing_empties_the_coordinates_of_deleted_rows_too(self):
        source = (LIBRARY / "database/dao/WeatherAppRealDao.kt").read_text()
        query = re.search(r'@Query\("([^"\n]+)"\)\s+suspend fun clearCoordinates\(\)', source)[1]
        with sqlite3.connect(":memory:") as db:
            db.execute("CREATE TABLE WeatherAppEntryEntity(`key` TEXT, latitude REAL, longitude REAL, deleted INTEGER)")
            db.executemany("INSERT INTO WeatherAppEntryEntity VALUES (?, 52.520008, 13.404954, ?)", [("a", 0), ("b", 1)])
            db.execute(query)
            self.assertEqual([("a", None, None, 0), ("b", None, None, 1)],
                             db.execute("SELECT * FROM WeatherAppEntryEntity").fetchall())


if __name__ == "__main__":
    unittest.main()
