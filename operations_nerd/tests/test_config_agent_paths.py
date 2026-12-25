"""The config agent must never read or write outside packs/<pack_id>/.

pack_id comes from the HTTP caller and target_file from the model's reply.
Neither was checked before being joined onto a path, so a target_file of
"../../x" made validate_proposed_file write the proposed content outside
its throwaway pack copy (and report "pass"), and a pack_id of "../agentic"
read files outside the packs folder. apply() already refused non-editable
files; propose()/validate_proposed_file() did not.

Run it the way CI does, from the operations_nerd folder:

    python tests/test_config_agent_paths.py

Plain script, no pytest, no model call: call_llm is stubbed.
"""

import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from config_agent import service
from config_agent.service import ConfigAgentError

PASS, FAIL = 0, 0


def check(label, fn):
    global PASS, FAIL
    try:
        fn()
        PASS += 1
        print(f"  ok        {label}")
    except AssertionError as e:
        FAIL += 1
        print(f"  FAILED    {label}: {e}")


def expect_refused(fn):
    try:
        fn()
    except ConfigAgentError:
        return
    raise AssertionError("expected ConfigAgentError, got no error")


print("A model reply naming a file outside the editable list is refused")
marker = os.path.join(tempfile.gettempdir(), "config-agent-paths-test-marker.txt")
if os.path.exists(marker):
    os.remove(marker)


def traversal_target_writes_nothing():
    # tmp_pack_dir is <tmp>/realestate, so ../../<marker> lands in the
    # system temp dir, outside the throwaway copy validate() cleans up.
    expect_refused(lambda: service.validate_proposed_file(
        "realestate", "../../config-agent-paths-test-marker.txt", "written outside\n"))
    assert not os.path.exists(marker), "proposed content was written outside the pack copy"


check("validate_proposed_file refuses a traversing target_file", traversal_target_writes_nothing)
check("validate_proposed_file refuses a non-editable pack file",
      lambda: expect_refused(
          lambda: service.validate_proposed_file("realestate", "pack.yaml", "id: x\n")))


def propose_refuses_traversal_target():
    service.call_llm = lambda prompt, response_schema=None: json.dumps({
        "target_file": "../../config-agent-paths-test-marker.txt",
        "new_content": "written outside\n",
        "explanation": "stubbed model reply",
    })
    expect_refused(lambda: service.propose("realestate", "add a field"))
    assert not os.path.exists(marker), "proposed content was written outside the pack copy"


check("propose refuses a traversing target_file from the model", propose_refuses_traversal_target)

print("A pack_id that is not a single folder name is refused")
for bad in ("../agentic", "..", ".", "", "a/b", "a\\b", "/etc", "realestate/"):
    check(f"pack_id {bad!r} is refused",
          lambda bad=bad: expect_refused(lambda: service.load_current_files(bad)))

print("Shipped packs still work")
check("load_current_files reads a shipped pack",
      lambda: (_ for _ in ()).throw(AssertionError("no questionnaire read"))
      if not service.load_current_files("realestate")["questionnaire.yaml"] else None)


def valid_proposal_still_validates():
    current = service.load_current_files("realestate")["questionnaire.yaml"]
    result = service.validate_proposed_file("realestate", "questionnaire.yaml", current)
    assert result == ("pass", []), f"unchanged questionnaire should pass, got {result}"


check("validate_proposed_file still passes an unchanged editable file",
      valid_proposal_still_validates)

if os.path.exists(marker):
    os.remove(marker)
print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
