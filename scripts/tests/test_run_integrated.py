"""The launcher may only mention the local fallback when it actually uses it."""
import contextlib, io, os, sys, tempfile, types, unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import run_integrated

SENTENCE = "No existing Supabase database is used by the local fallback."


def startup_output(environment):
    """Run main() in a throwaway root with PostgreSQL and the web server faked."""
    fakes = {"pgserver": MagicMock(), "psycopg": MagicMock(),
             "dotenv": types.SimpleNamespace(load_dotenv=lambda *a, **k: None),
             "uvicorn": MagicMock()}
    output, cwd = io.StringIO(), os.getcwd()
    with tempfile.TemporaryDirectory() as folder:
        (Path(folder) / "operations_nerd").mkdir()
        try:
            with patch.dict(sys.modules, fakes), patch.dict(os.environ, environment, clear=True), \
                    patch.object(run_integrated, "ROOT", Path(folder)), patch.object(sys, "argv", ["run_integrated.py"]), \
                    patch.object(sys, "path", list(sys.path)), \
                    patch.object(run_integrated.tempfile, "gettempdir", return_value=folder), \
                    contextlib.redirect_stdout(output):
                run_integrated.main()
        finally:
            os.chdir(cwd)
    return output.getvalue()


class StartupMessageTests(unittest.TestCase):
    def test_local_fallback_says_so(self):
        self.assertIn(SENTENCE, startup_output({}))

    def test_configured_database_does_not(self):
        output = startup_output({"OPERATIONS_DATABASE_URL": "postgresql://example.invalid/control"})
        self.assertNotIn(SENTENCE, output)
        self.assertIn("Chat provider: stub.", output)


if __name__ == "__main__":
    unittest.main()
