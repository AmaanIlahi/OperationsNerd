"""The PostgreSQL runners work in the system temp folder, within socket path limits."""
import os, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
import test_integration
from operations_nerd.modules.logistics.tests import run_postgres

# A typical macOS temp folder, resolved: much longer than /tmp.
MAC_TEMP = "/private/var/folders/ab/abcdefghijklmnopqrstuvwxyz1234/T"
SOCKET_LIMIT = 103  # longest Unix socket path macOS accepts; Linux allows more


class Created(Exception):
    pass


class TempFolderTests(unittest.TestCase):
    def check(self, main, data_folder):
        seen = {}

        def record(*args, **kwargs):
            seen.update(kwargs)
            raise Created

        with patch.dict(os.environ, {"LOGISTICS_MODULE_TEST_DATABASE_URL": ""}), \
                patch.object(tempfile, "TemporaryDirectory", record):
            with self.assertRaises(Created):
                main()
        self.assertEqual(seen["dir"], tempfile.gettempdir())
        # mkdtemp adds 8 random characters to the prefix.
        socket = f"{MAC_TEMP}/{seen['prefix']}{'x' * 8}/{data_folder}/.s.PGSQL.5432"
        self.assertLessEqual(len(socket), SOCKET_LIMIT, socket)

    def test_integration_runner(self):
        self.check(test_integration.main, "postgres")

    def test_logistics_runner(self):
        self.check(run_postgres.main, "data")


if __name__ == "__main__":
    unittest.main()
