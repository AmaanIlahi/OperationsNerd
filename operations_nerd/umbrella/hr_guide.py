"""HR screen facts. Only the short descriptions are supplied to the classifier."""

GUIDES = {
    'setup': (
        'enable or connect HR, map existing CRM lists',
        'In HR, match Employees and Locations to your CRM record types. Each needs a Name field. '
        'Email for employees and Address for locations are optional. Add missing fields in CRM first. '
        'Use Review HR setup, check both mappings, then Approve and enable HR. Enabling does not hire anyone.'),
    'hire': (
        'first hire, adding staff, missing person in hire list',
        'Start in Staff → Open employee records. Create or find the person in CRM first. '
        'In Staff → Hire employee, select that record and enter a unique employee number, job title and start date. '
        'Location and department are optional. Employment type defaults to full_time. '
        'The employee number and original start date are fixed. If they already worked here, check Staff for the existing record and use Rehire employee for a return.'),
    'identity': (
        'change employee name or email, correct employee number or initial hire date, duplicate person',
        'For a name or email correction, use Staff → Open employee records and edit the linked CRM record. '
        'The employee number and original start date are fixed. Update employment cannot change them. '
        'Check History and ask the owner to review a mistaken identity. Avoid creating a duplicate.'),
    'update': (
        'promote, transfer, change role, site, department, job or employment type, effective date restrictions',
        'In Staff → Update employment, choose an active employee and enter the new job title, department, '
        'work location or employment type. Choose an effective date on or after the latest event in History. '
        'Use full_time, part_time, contractor, temporary or intern. The current view shows the latest saved '
        'version immediately, even for a future date. The original start date and employee number stay fixed.'),
    'history': (
        'find HR change history, effective dates, audit trail, reconcile past events',
        'Open History → Employment history for changes, effective dates and version order. '
        'The Staff table shows the latest version, even when future-dated. Changes cannot predate the latest event. '
        'Leave history shows ledger events and changes in days. Use Leave for request status and holds. '
        'The History tab has no shift or onboarding event log.'),
    'exit': (
        'end employment, resignation, termination, offboarding, impact on future shifts and leave',
        'Use Staff → End employment for an active employee. Check History first. The end date must be on or '
        'after the latest event and a reason is required. The change takes effect in the workspace immediately. '
        'It cancels shifts after the end date, all pending leave and later approved leave. For approved leave '
        'spanning the end date, only weekdays through that date stay charged. The rest is credited back. '
        'The record and history remain.'),
    'rehire': (
        'returning or seasonal staff, restart date, prior service, balance after rehire',
        'Use Staff → Rehire employee and select the former employee. The rehire date must be strictly after '
        'the end date. Keep the same record, number, original start date and history. The new employment '
        'period sets the earliest leave and shift date. The leave balance carries over. A grant already '
        'made for that year cannot be granted again.'),
    'policy': (
        'configure or change paid, unpaid, tracked or untracked leave types and annual allowance',
        'In Allowances → Set leave allowance, choose a lowercase code, name, paid status and whether to track '
        'a balance. Enter whole or half days. Whole-day leave counts Monday through Friday, including public holidays. Untracked leave requires zero allowance. Paid status and tracking '
        'are independent. For an existing code only the allowance can change. Use a new code for different '
        'settings. Setting an allowance does not grant days to staff. Pending or approved leave blocks overlapping weekdays across types. Opposite halves of one day can coexist.'),
    'grant': (
        'grant or accrue leave, annual entitlement, proration rule, repeat or automatic accrual',
        'After defining a tracked type, use Allowances → Accrue annual leave for the active employee, type '
        'and year. This is a manual grant once per employee, type and year. In the current employment start '
        'year the app prorates by calendar days from that start through December 31 inclusive, rounding down '
        'to a half day. A rehire uses the new period start and cannot create a second grant for the year. '
        'There is no automatic monthly accrual or year-end reset.'),
    'request': (
        'request time off, book a partial day, working days, weekends, holidays, overlaps between leave requests',
        'In Leave → Request leave, select an active employee, type and inclusive dates within the current '
        'employment period. Whole days count Monday through Friday, including public holidays on weekdays. '
        'For half a day choose Morning or Afternoon on a single weekday. Hourly bookings are unavailable. '
        'Pending or approved requests block overlapping weekdays across types. Opposite halves of one day can coexist.'),
    'holds': (
        'balance versus available leave, pending holds, impact of approval or rejection, insufficient leave',
        'Leave → Leave balances shows each type separately. Available equals balance minus pending days. '
        'A pending request holds days without debiting the balance. Approval removes the hold and debits the '
        'same amount once, so available stays the same. Rejection or pending cancellation releases the hold '
        'without a debit. Untracked types have no available balance.'),
    'decision': (
        'where to approve, deny or reject a pending time off request',
        'In Leave → Leave requests, check the request number, dates and pending status. Choose Approve leave '
        'or Reject leave. Rejection requires a reason and releases the hold. Approval debits the balance once '
        'and removes the hold. A conflicting scheduled shift blocks approval until resolved in Shifts.'),
    'cancel': (
        'cancel, withdraw, edit or reschedule time off, undo approval or correct leave already started',
        'Use Leave → Cancel leave for a pending request, or for approved leave only before its start date '
        '(UTC). Cancelling approved leave restores the days. To change dates, verify cancellation before '
        'requesting the replacement. Once approved leave has started, or for a prior employment period, '
        'cancellation is blocked. Review History with the owner. There is no adjustment form.'),
    'adjust': (
        'correct leave balance, manual adjustment, ledger error',
        'Compare Leave → Leave balances and Leave requests with History → Leave history first. Check grants, '
        'holds and approval debits. The engine supports a reasoned adjustment in integer half-days for active '
        'staff and tracked leave, but there is no adjustment form. Ask the owner to reconcile it. '
        'Do not grant the year twice or change the policy to correct one balance.'),
    'shift': (
        'schedule work, rota, roster at a location, shift lengths, overnight or adjacent shifts, double booking across sites',
        'Use Shifts → Schedule shift. Pick an active employee, a mapped work location and a work date on or '
        'after the current employment start. End time must be later on the same day. One shift cannot cross '
        'midnight. Back-to-back shifts may touch. Overlapping shifts for the same employee are blocked even '
        'at different locations. Check approved leave too. There is no direct edit or self-service swap. Use Cancel shift with a reason before scheduling a replacement.'),
    'change_shift': (
        'remove, cancel, change, move, swap or find cover for a scheduled shift',
        'Open Shifts → Work shifts and check the person, location and times. Use Cancel shift with a reason. '
        'There is no direct edit or self-service swap. If a replacement is needed, verify cancellation '
        'and coverage before using Schedule shift. Check the new assignment for conflicts.'),
    'conflict': (
        'interaction between shifts and time off, approval conflict, morning or afternoon overlap',
        'Pending leave does not block scheduling. A scheduled shift blocks approval of overlapping leave. '
        'Approval does not remove shifts automatically. Review coverage and resolve the shift in Shifts → '
        'Cancel shift before approving. Approved leave also blocks new conflicting shifts. Morning leave '
        'conflicts with starts before 12:00 and afternoon leave with ends after 12:00. A whole-day range '
        'blocks shifts on every included date, even a weekend inside it.'),
    'onboarding': (
        'onboarding checklist, assign tasks, due dates, completion or reopening',
        'Use Onboarding → Add onboarding task for active staff. Enter a task title. The optional due date '
        'cannot precede the current employment start. Check the Onboarding checklist and use Complete '
        'onboarding task for a pending item. The engine can reopen a completed item for active staff, '
        'but there is no reopen button. Ask the owner to review mistakes.'),
    'attendance': (
        'clock in or out, attendance, timesheets, hours actually worked, breaks or overtime',
        'Shifts → Work shifts shows scheduled times only. There is no time clock, attendance log, break '
        'tracking or overtime calculation. Verify actual hours separately before relying on them.'),
    'recruiting': (
        'job postings, applicants, recruitment, interviews, offers and resumes',
        'This HR workspace has no applicant tracking, job postings, interviews or offer workflow. '
        'Once a hire is agreed, start with their CRM record and use Staff → Hire employee.'),
    'self_service': (
        'employee logins, manager permissions, notifications, reminders, automatic approvals, signing documents',
        'This workspace is owner-operated. It has no employee self-service portal, manager approval chain, '
        'automatic reminders or document signing. Coordinate separately and review requests in Leave '
        'and tasks in Onboarding.'),
    'talent': (
        'performance reviews, appraisals, goals, training, certifications, disciplinary cases',
        'There is no performance review, case management or training records workflow here. Onboarding '
        'supports simple checklist items. Keep sensitive details out of checklist titles and chat.'),
}
