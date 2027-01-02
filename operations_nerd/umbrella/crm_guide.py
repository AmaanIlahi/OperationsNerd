"""Owner instructions for the integrated CRM. Never a command or proposal."""
GUIDES = {
    'business_setup': (
        'first steps, choosing a template, describing a business and its processes to the assistant',
        'Choose New business and a template, or Empty for a custom setup. Even Empty starts with Employee, Customer and Location. '
        'In Assistant, describe who you serve, what you sell, and one typical transaction. Name what repeats, which details are mandatory and how records relate. '
        'Start small. Review Proposed changes and any warnings before Approve. Test with one example in CRM before adding more.'),
    'proposal_review': (
        'understand or review a proposed change, approve, reject or correct an assistant suggestion',
        'In Assistant, check Proposed changes line by line. Verify labels, field types, required flags, link direction and impact warnings. '
        'Rejected operations are excluded. Choose Reject and explain any correction, or Approve only if the whole remaining change is right. Check the new version in History.'),
    'stale_proposal': (
        'stale, conflicting or out-of-date proposal after another schema change',
        'Check the current version in History. An out-of-date proposal cannot safely apply to the changed CRM. Refresh and ask Assistant again using the current labels. Review the new changes before approval.'),
    'new_conversation': (
        'reset a conversation, persistence of messages or chat history',
        'New conversation clears the visible Assistant thread. It does not undo approved changes or erase saved proposals. Prior messages can return on reload. Local help uses separate temporary context.'),
    'add_field': (
        'store a new detail or category on a record, attribution, origin or referral tracking',
        'Ask Assistant for a field on the existing record type. For a short, consistent list such as referral sources, use a single-select dropdown and give the allowed choices. Review, approve and use Edit to fill older records.'),
    'field_types': (
        'choose data types for details such as contact information, dates, amounts or choices',
        'Use Phone for phone numbers, Email for email addresses and Date for birthdays or deadlines. Use Text for codes with leading zeros, Number for quantities, Boolean for yes/no, Select for one choice or Multiselect for several.'),
    'required': (
        'make a field compulsory, missing required details on existing rows',
        'Check older records for blanks and fill them first. Ask Assistant to mark the field required on the correct type. Review the impact before approval. Creation and editing enforce it. Existing blanks remain and may need filling on the next edit.'),
    'record_types': (
        'track another kind of record with its own details or repeated history',
        'Use a separate record type when the detail can recur or needs its own history. In Assistant, describe its fields and a many-to-one link back to its owner. For example, each membership can have its own dates and customer. Review and approve before entering records.'),
    'link_records': (
        'define a relationship, foreign key or link from many records to one parent, one-to-one',
        'Put the link on the child pointing to the parent. For example, many orders can point to one customer. Ask Assistant for a many-to-one link, review its direction and approve. Create the parent first, then select it on the child form. One-to-one also prevents reusing the target.'),
    'many_to_many': (
        'both sides can have multiple related records, many to many or junction type',
        'A many-to-many link can be defined but cannot be edited on the record form. Use a joining record type such as Enrollment with two many-to-one links, one to each side. Create one joining record per pair. Check for an existing pair first.'),
    'rename': (
        'rename a record type or field and retain values',
        'Ask Assistant to rename the existing label. Check that the proposal says rename before approving. The permanent key and values stay in place. Creating a replacement would give it a different key.'),
    'archive': (
        'retire, remove, archive, hide or restore a field or type without losing data',
        'Ask Assistant to archive the field or record type. Review dependencies before approval. Archiving hides stored data and can hide related links. Ask to restore the same entry later to recover visibility. Protected mappings can block the change.'),
    'history': (
        'undo a structural change, roll back, revert or inspect version history',
        'Open History, select an earlier version and inspect it. Revert to this version requires confirmation and creates a new version. It restores the structure only. Records and edits stay intact, and fields absent in that version become hidden. Check module dependencies first.'),
    'protected_mapping': (
        'cannot change type of a mapped SKU or other field, module dependency or protected mapping',
        'An enabled or enabling module can block a change that breaks its mappings. For example, Logistics expects SKU as text. Check the active mapping and the rejection reason. Keep the mapped field intact and consider a separate field for the new use.'),
    'conditional': (
        'different fields or requirements by category, conditional forms or product variants',
        'CRM has no category-specific field rules. Use optional fields for details such as size and color. If a category needs its own mandatory fields, consider a separate linked detail type while retaining the shared record.'),
    'pipeline': (
        'sales progress, opportunity stages, pipeline or kanban',
        'Use a Stage dropdown with your sales steps and outcomes on a deal or lead. Keep separate deals when a customer can buy more than once. Update Stage with Edit. There is no pipeline board or automatic stage movement.'),
    'customer_import': (
        'upload, bulk load or migrate customers from a spreadsheet or CSV',
        'CRM has no general spreadsheet importer. For customer CSVs, use Logistics → Import → Customers when enabled. Download CSV template, use stable external keys, then Preview import. Check matches, errors and counts before Approve and import. Never change keys to retry an uncertain import.'),
    'import_columns': (
        'CSV template headings, import columns or file layout',
        'For a customer file use Logistics → Import → Customers → Download CSV template. Keep external_key and name. Address uses the address column and depends on the mapping. Keep each external_key stable and unique. Preview import checks the file. Other import types have different templates.'),
    'duplicates': (
        'avoid or merge duplicate contacts, unique customer records or repeated imports',
        'CRM does not automatically deduplicate or merge customers. Check existing records with Load more and compare a stable identifier such as an email or customer code before creating another. Names alone may repeat. Keep import keys stable.'),
    'filter': (
        'filter or narrow the records shown by city or another value',
        'The CRM record table has no field filter. Use Load more to review additional records. A browser search only covers loaded text and can miss other pages.'),
    'saved_views': (
        'save, reuse or bookmark a filtered list, segment or view',
        'There are no saved lists or reusable filtered views in CRM. Keep the criteria separately. A bookmark will not preserve a filter.'),
    'activities': (
        'log calls, meetings, customer interactions, notes or activity history',
        'Use an Activity record type with a date, interaction type and notes. Add a many-to-one link from Activity to Customer or the relevant contact type. Enter one activity per conversation to keep the history.'),
    'follow_up': (
        'reminders, notifications, callbacks or follow-up scheduling',
        'Add a Follow-up date field on the contact or activity and review it manually. CRM does not send reminders or automatic notifications. Use your calendar for an alert.'),
    'date_counts': (
        'how to find record creation counts for a month',
        'The CRM table shows a total, without a date breakdown. Local help can count records created this month or last month in UTC. Specify the record type. A creation timestamp can differ from a sale or signup date.'),
    'dashboards': (
        'sales dashboard, charts or visual analytics',
        'CRM has no dashboard builder. Enabled Logistics and Accounting modules have their own reports. A count of CRM records cannot establish sales revenue.'),
    'validation': (
        'prevent bad data, range checks, negative amounts or custom validation rules',
        'Use the correct type and mark the field required if it must be filled. Number checks numeric input but still permits negative values. CRM has no custom minimum or range rule. Review values manually before saving.'),
    'order_lines': (
        'multiple products or line items on one order',
        'Keep one order header. Give each order line its own quantity and unit price, with many-to-one links to the order and the item. Create the order and items first, then one line per product entry.'),
    'logistics_setup': (
        'prerequisites and CRM mappings to enable Logistics',
        'Logistics needs supplier, customer and location names, items with name, SKU and unit, orders with number, currency and a customer link, and separate order lines with quantity, unit price in minor units, required-by date and links to order and item. Open Logistics and review the role mappings before approving.'),
    'create_record': (
        'manually enter a new record in an existing tab',
        'Choose the CRM record tab, check for duplicates, then use New with the type name. Fill required details, select any parent and choose Create. Check the resulting row before entering another.'),
    'edit_record': (
        'correct an existing record value',
        'Find the record in the CRM tab, using Load more if needed. Check its identity, choose Edit, correct the value and review required fields and links before Save changes. History does not undo row edits.'),
    'invalid_values': (
        'warning about stored values that no longer fit, retired dropdown choice or failed field conversion',
        'Stored values can stop fitting after a type or option change. Read the warning on the row, check the original value and use Edit to supply a valid replacement. Review required fields before Save changes. A blank required field is a separate issue.'),
    'link_picker': (
        'cannot select a linked record, missing dropdown entry or uneditable link',
        'The form edits many-to-one and one-to-one links from the source. The picker requests up to 500 targets. Verify the target exists, check direction and stop if the correct selection is missing or ambiguous. Do not save a guessed or cleared link.'),
    'uncertain_save': (
        'uncertain submission, timeout after saving, duplicate retry risk',
        'Do not submit again yet. Check the original record, import key or proposal status and History first. A timeout cannot confirm failure. Changing a name or key can create duplicates. Resolve the first attempt with the owner before retrying.'),
    'delete_record': (
        'delete or permanently erase a row',
        'There is no Delete control on the CRM record table. Verify the row and discuss retention with the owner. Archiving a type hides every record of that type.'),
}


def guide(topic, logistics_enabled):
    text = GUIDES[topic][1]
    if topic in ('customer_import', 'import_columns', 'logistics_setup', 'protected_mapping'):
        status = 'enabled' if logistics_enabled else 'not enabled'
        return f'Logistics is {status} in this business. ' + text
    return text
