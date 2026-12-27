"""
What the app can and cannot do today, as told to the chat model. This is the
one place to change when a feature ships: tests/test_agentic_crm_facts.py fails
if a feature listed as missing has appeared in the API.
"""

MODULE_NAMES = {"logistics": "Logistics", "accounting": "Accounting", "hr": "HR"}

# (what the line says is missing, the line itself)
FACTS = [
    ({"search", "filter", "sort", "saved_list"},
     "Record lists show every record in the order added. There is no search, filtering, sorting or saved lists. "
     "Closest: the browser's find can search what is on screen."),
    ({"dashboard", "count_by_date"},
     "There are no custom dashboards or counts by date, only the total number of records of each type. "
     "Fixed reports exist only if Accounting or Logistics is on."),
    ({"reminder"},
     "There are no reminders or notifications. A date field can hold the date, but nothing will notify anyone. "
     "Only if Accounting is on, its reports list overdue invoices and bills. "
     "Only if HR is on, onboarding tasks have due dates."),
    ({"send_email"},
     "The app sends no email. An Email field only stores the address."),
    ({"export"},
     "There is no export or download of records."),
    (set(),
     "The CRM itself has no spreadsheet import. Only if Logistics is on, its Import screen takes CSV files of "
     "customers, draft orders and draft shipments and offers a column template. "
     "Only if Accounting is on, it imports bank files."),
    ({"duplicate_check"},
     "There is no duplicate check on records. Closest: look through the list before adding one."),
    ({"value_rule"},
     "The only value rules are the field type, required and dropdown choices. Negative numbers are accepted."),
    ({"connect_many"},
     "A many-to-many or one-to-many link can be created, but records cannot be connected through it yet. "
     "Closest: a type in between, such as Enrollment, that links to each side."),
    ({"delete_record"},
     "Single records cannot be deleted or archived; edit them instead. "
     "Record types, fields and links can be archived and restored."),
    ({"undo_record_edit"},
     "History can revert setup changes, which hides fields added since. Record edits cannot be undone."),
]

MISSING = frozenset().union(*(missing for missing, _ in FACTS))


def facts_text(workflow_context=None) -> str:
    """The facts, ending with the modules that are on for this business."""
    modules = (workflow_context or {}).get("modules", [])
    on = [MODULE_NAMES.get(m["id"], m["id"]) for m in modules if m.get("status") == "enabled"]
    return "\n".join([f"- {line}" for _, line in FACTS] + [f"Modules on now: {', '.join(on) or 'none'}."])
