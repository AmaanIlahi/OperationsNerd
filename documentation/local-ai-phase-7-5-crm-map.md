# Phase 7.5 · CRM workbook review

The single sheet **CRM questions** covers A1:E25. The 24 prompts and their original capability labels are development material. The source has 12 “Can do today”, six “Workaround” and six “Not yet”. The labels below describe the integrated build. The original XLSX is unchanged. Owner review remains open.

The [test loader](../scripts/crm75/evaluate.py) verifies the workbook digest, row order and IDs, then reads only the owner question for each API call. The [guides](../operations_nerd/umbrella/crm_guide.py) have semantic names and contain no prompt table. UI support, advice and verified data reads are different capabilities.

| ID | Surface | Expected behavior on this branch |
| --- | --- | --- |
| Q1 | Assistant | Add a Select field on the existing customer type with explicit source options. An older row needs manual backfill. |
| Q2 | Assistant and form | Phone and Date are supported. The server validates format and actual calendar dates. |
| Q3 | Assistant and form | Mark Email required. Check old blanks first. The next create or edit enforces required fields. The table warning is for invalid present values, so do not promise a missing badge. |
| Q4 | Assistant | For repeating memberships use a separate type with its own dates and a link to the parent customer. |
| Q5 | Assistant and form | Use many orders to one customer. Select the customer on the order. A reversed or one-to-one link would change what owners could enter. |
| Q6 | Definition only, workaround | Many-to-many and one-to-many can be defined. Their record pickers are unavailable. Use one enrollment per pair with two editable many-to-one links. No pair uniqueness guarantee. |
| Q7 | Assistant | Rename the existing label, preserving its key. A replacement type would have different records. |
| Q8 | Assistant | Archive hides rather than deleting stored values. Restore the same field to bring it back. Dependencies can veto changes. |
| Q9 | History | Inspect a version and confirm Revert to this version. Reversion appends a version and can hide newer fields. It cannot undo data entry. |
| Q10 | Conditional | Check actual active mappings. Enabled or enabling modules require compatible fields, links and preserved mapped choices. A label alone cannot establish the reason for refusal. |
| Q11 | Workaround | Use optional variant fields or a separate linked type. No category-dependent required rules. |
| Q12 | Workaround | A controlled Stage on each lead or deal represents progress. No board or automatic transitions. |
| Q13 | Logistics only | No generic CRM workbook upload. With Logistics enabled, use Import, select Customers, preview a CSV, review errors and counts, then approve manually. Keep stable keys. |
| Q14 | Logistics only | Customer template columns are external_key, name and address. Address is optional in the file. Review mapping and required CRM fields. Order and shipment templates differ. |
| Q15 | Manual prevention | Inspect existing rows, load more and verify identifiers. No general automatic merge or deduplication. Import replay rules are narrower. Local help can count repeated values without merging. |
| Q16 | Unavailable | No city filter on the record grid. Browser search covers only loaded content. |
| Q17 | Unavailable | No saved filters or reusable segments. |
| Q18 | Workaround | Define Activity with date, notes and a link back to the contact. Use a new row per event. |
| Q19 | Workaround | Track a date and use an external calendar for alerts. CRM does not notify. |
| Q20 | Grid total, local count | The grid shows the total. Core stores UTC creation time. Local help can count creation this or last calendar month through the snapshot. A signup date, sale date and import timestamp can differ. Withhold an unreliable count on malformed time data. |
| Q21 | Unavailable | No CRM dashboard builder. Other modules have their own enabled reports. |
| Q22 | Partial validation | Required Number still permits negatives. No custom nonnegative rule on a generic field. Module commands may enforce stricter rules. |
| Q23 | Assistant and form | Separate header and lines. Link each line to its order and item. Avoid repeated header totals. |
| Q24 | Reviewed mappings | Check supplier, customer, location, item, order and order line against the manifest. Orders need number, currency and customer. Lines need quantity, unit price in minor units, required-by date, order and item. Carrier is optional. |

## Product checks

The [integrated UI](../operations_nerd/frontend_app/index.html) renders generated forms, History and the proposal controls. The link picker requests at most 500 targets. Check the [record implementation](../operations_nerd/agentic/records.py), [value checks](../operations_nerd/agentic/values.py), [key model](../operations_nerd/agentic/spec.py), [version store](../operations_nerd/agentic/store.py), [UTC defaults](../operations_nerd/db/schema_postgres.sql) and [starter types](../operations_nerd/umbrella/base.py). A business created with Empty still gets common starter types. The app offers a separate Assistant to propose changes, subject to its configured provider. Local help never submits one.

Import scope comes from the [Logistics screen](../operations_nerd/frontend_app/logistics.js), [parser](../operations_nerd/umbrella/imports.py), [role contract](../operations_nerd/modules/logistics/manifest.py) and [binding checks](../operations_nerd/umbrella/bindings.py).

## Conversation research

A [HubSpot community thread on shared contacts](https://community.hubspot.com/t/bulk-uploads-associating-multiple-companies-to-a-single-contact/55766) illustrates how multiple relationships and duplicate identities can appear in a single request. [HubSpot import troubleshooting](https://knowledge.hubspot.com/import-and-export/troubleshoot-import-errors) suggested cases involving ambiguous matches, invalid values and repeat attempts. [Pipedrive activity guidance](https://support.pipedrive.com/en/article/activities) and [pipeline prioritization](https://support.pipedrive.com/en/article/how-are-deals-ordered-in-the-pipeline-view) informed separate cases for past interactions, future callbacks and sales stages. These sources informed task selection only. All application claims were checked against the local branch. No customer posts, data or answer keys go to inference.
