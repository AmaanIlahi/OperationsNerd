"""The facts the chat model is told about the app must stay true. No database."""
import inspect
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agentic import chat, crm_facts
from agentic.routes_crm import router
from agentic.spec import empty_spec

LIST_PARAMETERS = {"business_id", "entity_key", "request", "limit", "offset"}


def record_features(routes):
    """Which of search, filters, export and delete the record routes offer."""
    found = set()
    for route in routes:
        if "/records" not in route.path:
            continue
        if "DELETE" in route.methods:
            found.add("delete_record")
        if "export" in route.path or ".csv" in route.path:
            found.add("export")
        if route.path.endswith("/records/{entity_key}") and "GET" in route.methods:
            extra = set(inspect.signature(route.endpoint).parameters) - LIST_PARAMETERS
            if extra & {"q", "query", "search"}:
                found.add("search")
            if extra - {"q", "query", "search"}:
                found.add("filter")     # any other list parameter narrows or orders the list
    return found


class CrmFactsTests(unittest.TestCase):
    def test_nothing_called_missing_has_shipped(self):
        shipped = record_features(router.routes) & crm_facts.MISSING
        self.assertEqual(shipped, set(), "The app now offers these; update agentic/crm_facts.py")

    def test_the_facts_cover_what_is_checked(self):
        self.assertLessEqual({"search", "filter", "export", "delete_record"}, crm_facts.MISSING)

    def test_the_detector_sees_the_record_routes(self):
        paths = [r.path for r in router.routes]
        self.assertIn("/businesses/{business_id}/records/{entity_key}", paths)

    def test_prompt_carries_the_facts_and_the_rule(self):
        prompt = chat.build_system_prompt(empty_spec("Shop"), None, [])
        for _, line in crm_facts.FACTS:
            self.assertIn(line, prompt)
        self.assertIn("say it is not available yet", prompt)
        self.assertIn("Modules on now: none.", prompt)
        self.assertLess(prompt.index("APP_FACTS (what"), prompt.index("<CURRENT_SPEC>"))

    def test_modules_on_come_from_the_workflow_context(self):
        context = {"modules": [{"id": "logistics", "status": "enabled"}, {"id": "accounting", "status": "disabled"},
                               {"id": "hr", "status": "enabled"}]}
        prompt = chat.build_system_prompt(empty_spec("Shop"), None, [], context)
        self.assertIn("Modules on now: Logistics, HR.", prompt)


if __name__ == "__main__":
    unittest.main()
