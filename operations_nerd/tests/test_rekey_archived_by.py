"""rekey_spec must remap a link's archived_by along with its endpoints.

archived_by names the entity whose archiving cascaded to the link. When a
template is turned into a business every entity key is regenerated, so a
stale archived_by points at an entity that no longer exists: the generated
spec fails validation (business creation 500s) and restoring the entity
would never bring the link back.
"""

import copy
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from agentic.spec import rekey_spec
from agentic.validator import validate_spec


def template_spec():
    return {
        "business": {"name": "Template"},
        "entities": [
            {"key": "crm_old_a", "label": "A", "archived": True, "fields": []},
            {"key": "crm_old_b", "label": "B", "archived": False, "fields": []},
        ],
        "links": [{
            "key": "l_old", "label": "A-B", "from": "crm_old_a",
            "to": "crm_old_b", "cardinality": "many_to_one",
            "archived": True, "archived_by": "crm_old_a",
        }],
    }


def test_template_is_valid_before_rekey():
    assert validate_spec(template_spec()) == []


def test_archived_by_follows_the_rekeyed_entity():
    out = rekey_spec(template_spec())
    archived_entity = out["entities"][0]
    assert archived_entity["key"] != "crm_old_a"
    assert out["links"][0]["archived_by"] == archived_entity["key"]
    assert validate_spec(out) == []


def test_links_without_archived_by_stay_without_it():
    spec = template_spec()
    spec["entities"][0]["archived"] = False
    spec["links"][0]["archived"] = False
    del spec["links"][0]["archived_by"]
    out = rekey_spec(spec)
    assert "archived_by" not in out["links"][0]
    assert validate_spec(out) == []


def test_input_spec_is_not_mutated():
    spec = template_spec()
    before = copy.deepcopy(spec)
    rekey_spec(spec)
    assert spec == before


if __name__ == "__main__":
    tests = [(n, f) for n, f in sorted(globals().items())
             if n.startswith("test_") and callable(f)]
    for name, fn in tests:
        fn()
        print(f"PASS {name}")
    print(f"\n{len(tests)} tests passed")
