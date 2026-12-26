# AI-based Automated Task Management System

Research and proposed implementation plan — 21 September 2026.

## Delivered in this change

- Removed uploaded-letter summarisation, summary-by-subject, summary downloads and their generation/formatting functions.
- Kept question answering, reply drafting, source search, OCR, incremental ingestion, authentication and existing file-routing code.
- Old summary-only session results are no longer displayed. Existing stored summary history and its database schema remain untouched to preserve data.
- No live database migration, account reassignment, file deletion or index rebuild was performed.

## Publicly verified eOffice reference

NIC describes receipt scanning and registration, receipt-to-file linking, file movement, noting, draft preparation/approval, signing and dispatch. These are the workflow references, not a claim that this application is eOffice.

Source: [NIC eOffice overview](https://www.nic.gov.in/project/eoffice/).

The public eFile 7.0 manual describes drafts for approval, draft versions and restrictions on editing approved drafts. These inform proposed approval controls below.

Source: [NIC eFile 7.0 manual, government-hosted](https://dgpm.gov.in/DGPMwebSiteData/EOffice/eOffice_%28eFile%29_User_Manual_Ver_7.0.pdf).

No proprietary code, government branding or logos will be copied. The roles and office isolation below are this project's proposed design, not a verified description of eOffice's administrative structure.

## Existing implementation and gaps

The project already has receipts, cases, routing, notes, draft records, approvals, dispatch records and movement history. Reuse these rather than introducing duplicate workflow tables.

Accounts currently have ADMIN/USER roles, password hashing and appointment/section fields. Public registration makes the first account ADMIN. That is not the requested controlled Super Admin setup and must be replaced in the approved account-management phase.

There is no office ownership field on users or letters. Several letter/search and case-detail functions lack a consistently enforced office-and-user scope. Therefore the current application must NOT be treated as an isolated multi-office deployment. Hiding UI controls alone will not fix this.

Existing appointment-holder replacement reuses an account. The requested individual-account model should instead transfer an appointment to a new personal account and preserve the previous actor's audit identity. Local signature declarations must not be represented as certified DSC/eSign.

## Decisions required before roles and migration

1. Supply each office's actual name and the initial Super Admin's existing username (or the intended username if new). Do not send passwords in chat.
2. Map existing accounts and letters/files to their owning offices. Unassigned records must not become globally visible.
3. Confirm whether users see only assigned/shared files or all files within their office; proposed default is assigned/shared only.
4. Approve this phased plan. No inferred names, automatic privilege elevation or guessed ownership.

## Proposed phases after approval

### 1. Safe migration and office ownership

- Take a consistent SQLite backup and preserve uploaded files and search-index backups before migration; test restoration.
- Add offices and ownership fields using versioned, additive migrations. Stage legacy rows until the confirmed mapping is applied.
- Validate counts, hashes, relationship links and account logins before making office ownership mandatory. Do not drop legacy tables or reset databases.
- Review global uniqueness of usernames, letter numbers, receipt numbers and document hashes for multi-office use before changing constraints.

### 2. Accounts and backend authorisation

| Role | Proposed scope |
| --- | --- |
| Super Admin | Manage own office's Admins and Users, permitted roles, activation and deactivation |
| Admin | Manage Users and allocate work only within granted permissions and own office |
| User | View authorised letters/files, act on assigned tasks, submit updates and drafts |

- Provision initial Super Admin through an explicit owner-controlled setup; remove public role-granting registration. Normal accounts are created by authorised administrators.
- Keep unique personal usernames and salted password hashes; do not display or log passwords. Review recovery and login throttling before broader deployment.
- Deny by default and resolve active user/office/permissions on the backend for every operation. Do not trust a role cached in the browser session.
- Enforce permissions on direct ID access, letter lists, subject search, original-file downloads, OCR uploads, recipient lists, references, case actions, notes and drafts.
- Apply the same scope BEFORE AI retrieval, draft generation or context construction. Partition/filter search-index metadata and reindex legacy records once after confirmed mapping; preserve incremental processing thereafter.
- Prevent privilege escalation, removal of the last active Super Admin and cross-office routing unless an explicitly approved sharing policy exists. Record account/permission changes in an audit trail.

### 3. Complete and secure the existing workflow

- Register receipt, attach to file, assign/forward, add notes, record action, submit for approval and track pending work/deadlines.
- Check permitted state transitions and current holder/approver on the backend, including concurrent changes.
- Keep versioned drafts; human approval is required before issue/dispatch. Editing approved content requires a new version and reapproval.
- Preserve action history and personal actor identity. Integrate genuine signing only as a separately approved feature.
- Keep AI question answering and reviewable draft replies; no dedicated summary feature.

## Acceptance checks for subsequent phases

- Cross-office and unassigned-record access fails via lists, direct IDs, references, downloads and AI retrieval.
- Users cannot self-promote, assign unauthorised recipients or access another user's restricted files.
- Inactive accounts and stale sessions cannot continue operations; the final active Super Admin cannot be disabled accidentally.
- Existing documents, links, hashes and login credentials survive migration and rollback tests.
- Draft approval/version rules, notes, assignment, pending deadlines and audit history work end to end.
- OCR and watermark handling, metadata extraction, reference matching, subject/letter search and incremental embedding have regression coverage.

These phases are proposed, not implemented or security-certified by the summary-removal change.
