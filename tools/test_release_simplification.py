"""Connection integration and unchanged orb1 database compatibility."""
import hashlib
import json
import re
import sqlite3
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / 'mobileapp'
LIB = 'libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/'


def normalized(body):
    return '\n'.join(line.strip() for line in body.splitlines()
                     if line.strip() and not line.strip().startswith('//') and not re.search(r'\b(?:logger|Logger)\.', line))


# Recorded from the applied 2.2.0.5-orb1 source. Logging messages are excluded.
ORB1_FUNCTIONS = [('libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/connection/bt/ble/pebble/PebbleBle.kt',
  '        val watchServices =',
  '        logger.d("reversedConfig',
  '3e1ca6cdbba611deb9e6b32c41a5c8fba3e7980ab25cdf76779306cc958e991a'),
 ('libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/connection/bt/ble/pebble/PebbleBle.kt',
  '    override suspend fun disconnect()',
  '    override val disconnected',
  '434e805a61bd414ce4123b3d9389b7cbe918d082bb0e1e40cfb6e1db6985e739'),
 ('libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/connection/TransportConnector.kt',
  '    override fun disconnect()',
  '    private suspend fun doAfterConnection',
  'd4ea7fc1e49b61f4dd677bbc672c43ad62c55625f219f37546560d3953e087e4'),
 ('libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/connection/WatchManager.kt',
  '    private suspend fun ConnectionScope.cleanup()',
  '    private fun disconnectFrom',
  '0003b40d868a074e481d57d8d90a1a52015aa9618aaed839c69726853cff994a'),
 ('libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/connection/WatchManager.kt',
  '    override fun requestDisconnection(',
  '    private fun connectTo',
  '05ad3e53552087f525f568081eca477d7a388ec8b58fce9dc9572f5f4430aacc'),
 ('libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/connection/bt/ble/pebble/PebbleBle.kt',
  '    companion object {',
  '\n}\n',
  '1c5f5b4887dacef8341f9784bda3ffcae1e323e3203b8e2227d576b598aca618')]


class ReleaseSimplificationTest(unittest.TestCase):
    def test_orb1_transport_timing_and_cleanup_are_retained(self):
        for path, start, end, digest in ORB1_FUNCTIONS:
            with self.subTest(path=path, start=start):
                body = (APP / path).read_text().split(start, 1)[1].split(end, 1)[0]
                self.assertEqual(digest, hashlib.sha256(normalized(body).encode()).hexdigest())

    def test_phone_check_precedes_protocol_and_failure_uses_normal_disconnect(self):
        source = (APP / LIB / 'connection/bt/ble/pebble/PebbleBle.kt').read_text()
        self.assertLess(source.index('device.phoneBondForSession()'), source.index('ppog.run('))
        manager = (APP / LIB / 'connection/WatchManager.kt').read_text()
        observer = manager.split('watchPairingFailures(identifier, appContext, ', 1)[1].split('\n            }', 1)[0]
        self.assertIn('it.copy(pairingRequired = true)', observer)
        self.assertIn('pebbleConnector.disconnect()', observer)
        self.assertNotIn('cancel(', observer)
        self.assertIn('if (device.connectGoal && !hasConnectionAttempt && btUsable)', manager)
        self.assertIn('connectionFailureInfo = failureInfo,', manager)
        self.assertIn('pairingRequired = it.pairingRequired || newReason == ConnectionFailureReason.PairAgain', manager)
        self.assertIn('newProps != device.knownWatchProps || device.connectionFailureInfo != null || device.pairingRequired', manager)
        self.assertIn('connectionFailureInfo = null', manager.split('// Watch just connected', 1)[1].split('// Clear scan', 1)[0])

    def test_manual_language_install_uses_orb1_path(self):
        source = (APP / 'pebble/src/commonMain/kotlin/coredevices/pebble/services/LanguagePackRepository.kt').read_text()
        manual = source.split('suspend fun install(', 1)[1].split('/** Checks each watch', 1)[0]
        self.assertNotIn('updateConsent', manual)
        self.assertNotIn('resumeLanguageUpdates', source)

    def test_orb1_database_reopens_with_watch_goals_and_download_metadata(self):
        schema_path = 'libpebble3/schema/io.rebble.libpebblecommon.database.Database/57.json'
        before = json.loads(subprocess.check_output(['git', '-C', str(APP), 'show', f'HEAD:{schema_path}'], text=True))['database']
        after = json.loads((APP / schema_path).read_text())['database']
        self.assertEqual(before, after, 'No schema migration is introduced by update decisions or digests')
        database = (APP / LIB / 'database/Database.kt').read_text()
        self.assertIn('version = 57,', database)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'orb1.db'
            with sqlite3.connect(path) as db:
                for entity in before['entities']:
                    db.execute(entity['createSql'].replace('${TABLE_NAME}', entity['tableName']))
                db.execute('PRAGMA user_version=57')
                for table, overrides in [
                    ('KnownWatchItem', dict(transportIdentifier='watch-on', transportType='BluetoothLe', connectGoal=1)),
                    ('KnownWatchItem', dict(transportIdentifier='watch-off', transportType='BluetoothLe', connectGoal=0)),
                    ('LockerEntryEntity', dict(id='00000000-0000-0000-0000-000000000001', title='Dialer for Pebble', version='3.3')),
                ]:
                    entity = next(e for e in before['entities'] if e['tableName'] == table)
                    values = {f['columnName']: (0 if f['affinity'] in ('INTEGER', 'REAL') else '') if f.get('notNull', False) else None
                              for f in entity['fields']}
                    values.update(overrides)
                    names = ','.join('"' + name + '"' for name in values)
                    db.execute(f'INSERT INTO "{table}" ({names}) VALUES ({",".join("?" for _ in values)})', tuple(values.values()))
            with sqlite3.connect(path) as db:
                self.assertEqual(57, db.execute('PRAGMA user_version').fetchone()[0])
                self.assertEqual([('watch-off', 0), ('watch-on', 1)], db.execute('SELECT transportIdentifier, connectGoal FROM KnownWatchItem ORDER BY transportIdentifier').fetchall())
                self.assertEqual(('Dialer for Pebble', '3.3'), db.execute('SELECT title, version FROM LockerEntryEntity').fetchone())


if __name__ == '__main__':
    unittest.main()
