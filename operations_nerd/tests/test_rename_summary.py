"""Rename summaries on the proposal card must show the label from before the change."""
import json, shutil, sqlite3, subprocess, sys, unittest
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP))
from agentic.impact import compute_impacts
from agentic.operations import apply_each
from agentic.spec import empty_spec


def proposal():
    """A rename of an entity and of a field, with the impact saved alongside it."""
    spec = empty_spec("T")
    spec["entities"].append({"key": "crm_a", "label": "Member", "archived": False, "fields": [
        {"key": "f_name", "label": "Phone", "type": "text", "required": False, "archived": False}]})
    applied = apply_each(spec, [
        {"op": "update_field", "entity": "crm_a", "field": "f_name", "label": "Mobile"},
        {"op": "update_entity_type", "entity": "crm_a", "label": "Client"}])["applied"]
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE entities (id INTEGER, business_id INTEGER, entity_type TEXT)")
    conn.execute("CREATE TABLE entity_attributes (entity_type TEXT, entity_id INTEGER, attribute_name TEXT, value TEXT)")
    return [a["op"] for a in applied], compute_impacts(conn, 1, applied)


class RenameSummaryTests(unittest.TestCase):
    def test_saved_impact_keeps_the_old_labels(self):
        _, impact = proposal()
        self.assertEqual(impact[0]["field_label"], "Phone")
        self.assertEqual(impact[1]["entity_label"], "Member")

    @unittest.skipUnless(shutil.which("node"), "Node is needed to run the card's renderers")
    def test_card_shows_old_label_after_apply(self):
        html = (APP / "frontend_app" / "index.html").read_text(encoding="utf-8")
        start = html.index("const OP_TEXT = {")
        renderers = html[start:html.index("\n};", start) + 3]
        ops, impact = proposal()
        # The resolver answers with the new labels, as it does once the spec is applied.
        script = renderers + f"""
const ops = {json.dumps(ops)}, impact = {json.dumps(impact)};
const c = {{ entity: () => 'Client', field: () => 'Mobile' }};
console.log(JSON.stringify(ops.map((o, n) => OP_TEXT[o.op](o, c, impact[n]))));"""
        done = subprocess.run([shutil.which("node")], input=script, capture_output=True,
                              encoding="utf-8", timeout=60, check=True)
        self.assertEqual(json.loads(done.stdout), [
            "On “Client”, field “Phone”: rename it to “Mobile”",
            "Rename “Member” to “Client”"])


if __name__ == "__main__":
    unittest.main()
