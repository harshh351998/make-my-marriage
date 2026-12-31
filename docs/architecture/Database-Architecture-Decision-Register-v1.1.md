# Database Architecture Decision Register v1.1

**Status:** Review draft. This revision preserves the decision statuses from v1.0 and makes technical recommendations more precise.  
**Scope:** Database integrity, role privileges, history, migrations, API authorization, lifecycle, and PostgreSQL testing.  
**Repository baseline:** Phase 1.2 scaffold. No business tables, database roles, or Alembic revisions exist.

## Authority and status rules

The historical Repository Foundation Plan v2.2 and Corrected P0 Database Design v2.0 were not recovered. This register does not claim to reproduce either document. It uses the eight source documents listed below, the current repository and README, and project decisions explicitly confirmed by the user.

Status labels are preserved from v1.0:

- **Confirmed** means the user confirmed the principle. It does not approve every physical implementation detail.
- **Proposed** means this register recommends a technical or product decision that the user has not approved.
- **Unresolved** means current sources do not settle the decision.

No proposed detail in this register is silently promoted to a confirmed decision. Section references are used because stable PDF page references were unavailable in the existing text exports. The PDFs in docs/ remain the authoritative source files.

## Source inventory

| Source | Version and status | Relevant sections |
|---|---|---|
| [Make My Marriage Product Requirements.pdf](../Make%20My%20Marriage%20Product%20Requirements.pdf) | v1.2, Final Product Requirements Baseline | §§6–7, 9, 38–39 |
| [Make_My_Marriage_HLD_v1.3.pdf](../Make_My_Marriage_HLD_v1.3.pdf) | v1.3, Final reviewed architecture baseline | §§7–10, 28–29, 32–34 |
| [Make My Marriage_System_Design_Document.pdf](../Make%20My%20Marriage_System_Design_Document.pdf) | v1.3, Approved Architecture Baseline; detailed HLD companion | §§2, 4, 8–10, 26, 29, 31–34 |
| [Make My Marriage Database Design.pdf](../Make%20My%20Marriage%20Database%20Design.pdf) | v0.5, Consolidated logical database baseline | §§2–6, 16–17, 24, 27–28 |
| [Make My Marriage — Physical Database Design.pdf](../Make%20My%20Marriage%20%E2%80%94%20Physical%20Database%20Design.pdf) | v0.3, Consolidated technical baseline pending implementation validation | §§5–6, 14–15, 19, 24–25 |
| [Make My Marriage — Role and Permission Matrix.pdf](../Make%20My%20Marriage%20%E2%80%94%20Role%20and%20Permission%20Matrix.pdf) | v1.1, Revised access-control baseline | §§4–6, 19–23 |
| [Permission Catalogue and Role Mapping.pdf](../Permission%20Catalogue%20and%20Role%20Mapping.pdf) | v1.0, Proposed implementation baseline | §§5–8, 13, 15–17 |
| [Make My Marriage API Design.pdf](../Make%20My%20Marriage%20API%20Design.pdf) | v1.0, Proposed design baseline for technical review | §§4–8, 21–24 |

Two HLD v1.3 PDFs exist in the repository and both specify Docker for local development. That instruction is superseded by the later user-confirmed native Windows/no-Docker decision. The repository README and scaffold reflect the newer direction.

## Decision summary

| ID | Topic | Status preserved from v1.0 | Approval still required |
|---|---|---|---|
| DBADR-001 | Active workspace owner invariant | Invariant, membership pointer, and deferred-validation direction confirmed; exact implementation proposed | Final FK, lock, and lifecycle details |
| DBADR-002 | Ownership transfer and recovery | Transfer acceptance deferral confirmed; remaining workflow unresolved | Any transfer or recovery implementation |
| DBADR-003 | Membership periods and owner history | Lifecycle principles confirmed; physical shape proposed | Exact event/FK design |
| DBADR-004 | Active versus archived wedding families | Exact-one active-family invariant and deferred-enforcement direction confirmed; archive transitions proposed | Archive/reactivation details |
| DBADR-005 | Family deactivation and dependent records | Unresolved | Complete deactivation policy |
| DBADR-006 | Composite tenant-safe keys and FKs | Tenant isolation confirmed; exact key inventory proposed | Final candidate-key/FK inventory |
| DBADR-007 | Protected history and privileged functions | Protection goal/roles confirmed; function design proposed | Function/grant design |
| DBADR-008 | Actor-context trust boundary | Principle confirmed; operating contract proposed | Audit assertion contract |
| DBADR-009 | Database roles, grants, and bootstrap administrator | Role separation confirmed; exact grants/bootstrap unresolved | Full privilege/bootstrap plan |
| DBADR-010 | Alembic object ownership | Alembic authority confirmed; elevation procedure proposed | Temporary elevation protocol |
| DBADR-011 | Email verification and local delivery | Verification gate confirmed; delivery implementation unresolved | Local sink choice |
| DBADR-012 | PostgreSQL tests and concurrency | Database/concurrency testing requirement confirmed; protocol proposed | Test role and retry policy |
| DBADR-013 | API authorization mapping | Tenant/security principles confirmed; endpoint map unresolved | First-slice and full route map |
| DBADR-014 | Deletion, archival, and retention | Preservation principles confirmed; retention policy unresolved | Lifecycle and deletion policy |

## DBADR-001 — Active workspace owner invariant

**Topic:** Exactly one valid current owner for every active workspace.

**Current source position:** Product Requirements v1.2 §7.1 says one designated Workspace Owner exists at a time. Database Design v0.5 §4.3 says the role is singular and ownership changes are explicit and audited. Role and Permission Matrix v1.1 §4.1 requires one active owner per “wedding workspace.” Physical Database Design v0.3 §§5.1–5.3 requires ownership through an active membership, but omits the pointer from its workspace column list and only says the database “should” enforce one current owner. API Design v1.0 §§5.2–5.3 requires initial owner membership/history in one transaction. User-confirmed scope is one owner for each active workspace.

**Status:** The invariant, dedicated membership pointer, and deferred-validation direction are confirmed. Exact keys, trigger behavior, locking, and inactive-workspace semantics are proposed.

**Alternatives:**

1. Store only an owner role assignment and rely on application checks.
2. Store a current-owner user ID and validate membership separately.
3. Store a current-owner membership-period pointer on the workspace and validate its workspace and active state.
4. Store current ownership only as the latest row in an ownership-event table.

**Recommended decision:** Use a single current-owner membership-period pointer on the workspace. Do not duplicate current_owner_user_id; derive the user from the referenced membership. The membership table needs candidate keys on (workspace_id, membership_id) and (workspace_id, membership_id, user_id), for different FK targets. The workspace pointer uses the first. Ownership-history membership/user snapshots use the second.

Allow the pointer to be NULL during a transaction that creates a workspace. A deferred constraint trigger must reject commit if an ACTIVE workspace lacks a valid pointer or if the pointer references a non-ACTIVE membership in another workspace. An inactive workspace may have no current pointer; its ownership history remains. Re-activating a workspace requires assigning a valid active membership in that same transaction. This inactive behavior is a proposal, not a confirmed rule.

A partial unique index on active workspace membership periods prevents duplicate ACTIVE periods for one workspace/user. It cannot establish that an active workspace has an owner. The pointer plus deferred validation establishes one pointer and validates its target.

**Reasoning:** A pointer to a membership period avoids a second mutable owner identity. Composite FKs establish workspace/user consistency; deferred validation covers the lifecycle condition a FK cannot express.

**Security/data-integrity impact:** Prevents an active workspace from committing without a valid owner or with an owner period belonging to another workspace/user. API authorization is still required for reads and operations.

**Implementation dependency:** Membership-period table, candidate keys, history validation, parent locking, and PostgreSQL direct-SQL tests.

**Approval:** Do not reconfirm the invariant or pointer direction. Approve the exact nullable-pointer/commit-check and inactive-workspace policy before Physical Database Design v0.4.

## DBADR-002 — Ownership transfer and recovery

**Topic:** Transfer authority, recipient acceptance, and ownership recovery.

**Current source position:** API Design v1.0 §5.2 lists an ownership-transfer endpoint and §5.3 requires an active recipient membership. Permission Catalogue v1.0 §5.1 says ordinary ownership administration belongs to the Workspace Owner and transfer follows a separate confirmation workflow. No source defines persisted request states, recipient acceptance, concurrent account/membership status changes, or recovery. The confirmed implementation boundary defers recipient acceptance unless separately approved.

**Status:** Acceptance deferral is confirmed. Remaining transfer authority, acceptance, and recovery policy is unresolved.

**Alternatives:**

1. Immediate transfer initiated and completed by the current owner.
2. Current owner initiates and recipient accepts before the pointer changes.
3. Administrator-mediated recovery with separately approved break-glass policy.
4. Defer all ownership changes after initial workspace creation.

**Recommended decision:** Do not implement a transfer endpoint or transfer operation in the initial slice. Create initial ownership and its initial history event only. Before later transfer work, approve the workflow and authority rules. The recommended future flow is current-owner initiation and recipient acceptance, with account and membership state checked again at acceptance and commit. Do not automatically transfer ownership when an owner is suspended, ended, or deactivated.

For an approved future transfer, lock the workspace first, then relevant account and membership rows in stable order; verify the actor is authorized and the recipient’s account and membership are active; update the pointer and append history in one transaction; and rely on deferred validation at commit. The former owner remains an ordinary active member unless separately removed.

**Reasoning:** An API endpoint and the phrase “confirmation workflow” do not define a safe persisted workflow. Deferring the endpoint avoids an incomplete transfer path.

**Security/data-integrity impact:** Prevents unauthorized, unaccepted, or implicit ownership changes.

**Implementation dependency:** Approved transfer workflow, membership lifecycle, actor-validation contract, append-only history, and race tests.

**Approval:** Required before any ownership transfer or recovery implementation.

## DBADR-003 — Membership periods and ownership history

**Topic:** Membership identity, ACTIVE/SUSPENDED/ENDED transitions, rejoining, and ownership-period history.

**Current source position:** Physical Database Design v0.3 §5.2 calls for a partial unique index on active workspace/user membership while preserving history, and includes status, joined_at, and ended_at. §5.3 records previous/new owner user IDs, not membership-period IDs. Database Design v0.5 §§17 and 24 calls for transaction/concurrency controls and retained history. The user-confirmed membership policy defines ACTIVE, SUSPENDED, and ENDED semantics.

**Status:** Lifecycle principles confirmed; physical shape and event constraints proposed.

**Alternatives:**

1. Reuse one row through leave/rejoin cycles.
2. Store one row per period and enforce active-only uniqueness.
3. Store a current membership row plus a second complete period-history table.

**Recommended decision:** Use one membership row per period:

| Transition | Rule |
|---|---|
| ACTIVE → SUSPENDED | Same period and identity; access is disabled; append a suspension event. |
| SUSPENDED → ACTIVE | Same period and identity; allowed only if no conflicting ACTIVE period exists and the user remains eligible; append a restoration event. |
| ACTIVE → ENDED | Permanently close the period; set ended_at and append a termination event. |
| SUSPENDED → ENDED | Permanently close the period; append a termination event. |
| ENDED → any state | Prohibited. Rejoining creates a new membership row and period. |

PENDING invitation state, if retained, should be an invitation lifecycle, not an ACTIVE membership period. Do not silently reactivate or rewrite an ENDED period. Make membership id, workspace_id, user_id, and joined_at immutable. Use a partial unique index on (workspace_id, user_id) where status is ACTIVE. Store suspension, restoration, and termination as append-only events with actor, reason, timestamp, and affected period ID; current status/timestamps alone do not preserve repeated transitions.

Ownership history distinguishes INITIAL_ASSIGNMENT from TRANSFER and records previous/new membership-period IDs, corresponding user-ID snapshots, actor, reason, and timestamp. Composite FKs bind owner snapshots to membership periods in the same workspace. A history insert mechanism validates membership/user snapshot consistency. Actor authority for a transfer must be validated against the approved transfer workflow, not inferred merely from a supplied actor ID.

**Reasoning:** Period rows preserve separate membership episodes. Immutable identity makes ownership history stable, while lifecycle events preserve suspension/restoration cycles without overwriting prior facts.

**Security/data-integrity impact:** Prevents multiple current periods, reopening ended memberships, and owner-history references to inconsistent users/workspaces.

**Implementation dependency:** Membership checks, active partial index, immutable-identity enforcement, ownership-history keys, history function privileges, and lifecycle tests.

**Approval:** Lifecycle semantics are confirmed. Approve the event shape, snapshot constraints, and actor-validation behavior before the schema migration.

## DBADR-004 — Active and archived wedding family invariants

**Topic:** Exactly one active BRIDE and one active GROOM family for every active wedding.

**Current source position:** Physical Database Design v0.3 §6.1 states the active BRIDE/GROOM requirement. API Design v1.0 §6.2 says both families are created during wedding setup but does not expressly require atomicity. The user confirmed the exactly-one invariant, deferred-enforcement direction, atomic initial family creation, and no automatic family memberships/private grants.

**Status:** Invariant and deferred-enforcement direction are confirmed; exact trigger implementation and archive transitions are proposed.

**Alternatives:**

1. Application-only validation.
2. Partial unique indexes alone.
3. Partial unique indexes plus deferred constraint triggers and parent-row serialization.

**Recommended decision:** Use a partial unique index on (wedding_id, family_type) for ACTIVE family rows to prevent duplicates. Use deferred constraint validation to ensure the final transaction state has exactly one ACTIVE BRIDE and one ACTIVE GROOM for an ACTIVE wedding. Validate after family insert/update/delete and wedding status changes.

An ARCHIVED wedding is outside the active-family count invariant. Archiving preserves family rows, statuses, memberships, resource ownership, and history; it does not auto-deactivate or delete families. Reactivation must establish exactly one ACTIVE family of each type in the same transaction that makes the wedding active. Initial creation inserts the wedding, settings, both families, and required creator/owner relationships atomically. It must not create family memberships or private-family grants.

**Reasoning:** A partial unique index provides only “at most one.” Deferred validation provides “at least one” after the transaction’s complete state is available. Neither mechanism serializes concurrent writers by itself.

**Security/data-integrity impact:** Prevents active weddings with missing/duplicate family foundations and preserves archived history.

**Implementation dependency:** Wedding/family status checks, composite keys, parent locks, deferred checks, and rollback/concurrency tests.

**Approval:** The invariant, deferred-enforcement direction, and atomic initial creation are confirmed. Approve archive/reactivation semantics and exact lock/trigger design before migration.

## DBADR-005 — Family deactivation and dependent records

**Topic:** Deactivation effects on guests, expenses, organisers, assignments, and private records.

**Current source position:** Database Design v0.5 §§5.2 and 16 separates ownership, visibility, archival, and deletion. Physical Database Design v0.3 §§6 and 14 distinguishes family membership, guest affiliation, resource ownership, visibility, and append-only audit. Neither defines the full family-deactivation workflow.

**Status:** Unresolved.

**Alternatives:**

1. Block deactivation while dependent active resources exist.
2. Allow deactivation only after explicit, audited dispositions for dependents.
3. Deactivate and retain references, permitting a period with no active family custodian.
4. Automatically transfer resources or visibility to the other family/workspace owner.

**Recommended decision:** Reject automatic ownership or visibility changes. Keep family rows and history; no physical family deletion. Before deactivation, require a reviewed disposition for each dependent category:

| Dependent | Proposed handling |
|---|---|
| Guests and households | Preserve affiliation/owner-family references. Reassignment requires an authorized, audited action. Block deactivation if private records would have no authorized custodian. |
| Expenses and approvals | Preserve owner and approval history. Settle, explicitly cancel, or reassign pending workflows under an approved rule; never silently change finance ownership. |
| Organisers and assignments | End or revoke family-scoped assignments in the same transaction and append audit events. |
| Private family records | Preserve owner and visibility. Deactivation never makes them shared. Access is denied to users who no longer have valid membership; an explicit custodian/reassignment is required before deactivation if access would otherwise be lost. |
| Family memberships | Preserve each period. Family deactivation makes associated permissions ineffective; do not delete or repurpose membership rows. |

**Reasoning:** Family status changes must not expose private information, erase audit history, or orphan financial/work assignments.

**Security/data-integrity impact:** Prevents privacy leaks and preserves resource accountability while making inaccessible data an explicit blocked workflow rather than an implicit transfer.

**Implementation dependency:** Resource ownership/visibility model, assignment revocation, pending expense rules, and deactivation tests.

**Approval:** Required. No dependent-record behavior is confirmed by the source documents.

## DBADR-006 — Composite tenant-safe keys and foreign keys

**Topic:** Exact candidate keys and composite FKs for the initial identity/workspace/wedding/family foundation.

**Current source position:** Database Design v0.5 §§3.5/4.2 requires tenant-safe FKs. Physical Database Design v0.3 §§5–7 and 15.1 gives examples including UNIQUE(workspace_id, id) for weddings, UNIQUE(wedding_id, id) for families, and workspace/wedding-qualified child FKs. It says its examples must be reconciled into final DDL. The exact inventory below is a proposal, not existing schema.

**Status:** Tenant-isolation principle confirmed; exact key inventory proposed.

**Alternatives:**

1. UUID-only FKs and application validation.
2. Composite tenant-qualified FKs for tenant relationships plus application authorization.
3. PostgreSQL RLS as the primary enforcement mechanism.

**Recommended decision:** Keep globally unique UUID primary keys. Add composite candidate keys only for actual composite-FK targets. Do not add a redundant UNIQUE(workspace_id, user_id) across all membership periods because rejoining must preserve rows; use a partial unique index for active periods. A partial unique index cannot be a referenced candidate key.

### Candidate-key and FK inventory for the first database foundation

| Table | Candidate keys | Foreign-key relationships |
|---|---|---|
| users | PK(id). Email ownership uses its own active-normalized-email partial uniqueness; no tenant composite key. | Simple FK targets for user_id references. |
| user_sessions | PK(id). No composite candidate key required for the initial user-session relation. | user_id → users(id). |
| workspaces | PK(id). The owner pointer is nullable during a transaction; it is not a separate candidate key. | (id, current_owner_membership_id) → workspace_memberships(workspace_id, id), DEFERRABLE INITIALLY DEFERRED. Here `workspaces.id` is the workspace_id component; there is no `workspaces.workspace_id` column. |
| workspace_memberships | PK(id); UNIQUE(workspace_id, id) for the owner pointer; UNIQUE(workspace_id, id, user_id) for membership/user history snapshots. These two keys are not redundant because they have different referenced column sets. | workspace_id → workspaces(id); user_id → users(id). Active-only uniqueness: partial unique (workspace_id, user_id) where status is ACTIVE; not an FK target. |
| workspace_ownership_history | PK(id). No extra unique key unless another table references an event. | workspace_id → workspaces(id); (workspace_id, previous_membership_id, previous_owner_user_id) and (workspace_id, new_membership_id, new_owner_user_id) → workspace_memberships(workspace_id, id, user_id); actor_user_id → users(id). Initial event uses a defined null previous-owner tuple and a check that all previous-owner fields are consistently null. |
| weddings | PK(id); UNIQUE(workspace_id, id). | workspace_id → workspaces(id). Child rows carrying workspace_id use (workspace_id, wedding_id) → weddings(workspace_id, id). |
| wedding_settings | PK(id); UNIQUE(wedding_id) for one settings row per wedding. | wedding_id → weddings(id). No composite key is needed unless a future child relationship carries both workspace and wedding IDs. |
| families | PK(id); UNIQUE(wedding_id, id). Partial unique (wedding_id, family_type) where status is ACTIVE prevents duplicate active types; it is not a general FK target. | wedding_id → weddings(id). Family children use (wedding_id, family_id) → families(wedding_id, id). |
| family_memberships | PK(id). Add workspace_id and workspace_membership_id only if the approved schema requires a family member to reference the exact workspace-membership period. | (wedding_id, family_id) → families(wedding_id, id); user_id → users(id). If workspace membership is included, add (workspace_id, workspace_membership_id, user_id) → workspace_memberships(workspace_id, id, user_id) and (workspace_id, wedding_id) → weddings(workspace_id, id). Partial active uniqueness is (wedding_id, family_id, user_id) where status is ACTIVE. |

The owner-history triple key is needed only because the history record keeps both membership-period ID and the corresponding user snapshot. If v0.4 chooses membership ID only, remove the snapshot columns and triple key together; do not keep unused uniqueness.

### Tenant-qualified relationships already identified for later modules

These are explicitly identified by Physical Database Design v0.3 and must be made concrete before those modules are migrated:

| Tables/relationship | Required candidate key and composite FK |
|---|---|
| family_resource_access → families | families UNIQUE(wedding_id, id); FK (wedding_id, family_id). |
| family_resource_access → registered resource | wedding_resources UNIQUE(wedding_id, id); FK (wedding_id, resource_id) only if resource_id is the registry row ID. For actual typed resources, use a typed FK/table; the polymorphic registry alone cannot prove target type. |
| wedding_role_assignments → weddings | weddings UNIQUE(workspace_id, id); FK (workspace_id, wedding_id). |
| role_assignment_scopes → assignment and wedding resource | Each referenced parent needs a wedding-qualified candidate key. The current generic assignment_type/assignment_id cannot have a normal FK to multiple parent tables; use typed scope relations or retain this as a documented application-only reference until separately approved. |
| households ↔ primary-contact guest | Households and guests need wedding-qualified candidate keys. To prove the primary contact belongs to that household, guests needs UNIQUE(wedding_id, household_id, id), referenced by a deferred composite FK from household (wedding_id, id, primary_contact_guest_id). |
| guests → household and family owner | FKs (wedding_id, household_id) → households(wedding_id, id) and (wedding_id, record_owner_family_id) → families(wedding_id, id). Candidate keys on households and families are required. |
| guest_relationships → both guests | Candidate guests UNIQUE(wedding_id, id); both (wedding_id, guest_id) and (wedding_id, related_guest_id) reference it. |
| event_invitations → event and guest | Candidate events and guests UNIQUE(wedding_id, id); FKs (wedding_id, event_id) and (wedding_id, guest_id). Keep UNIQUE(event_id, guest_id) only as the stated one-invitation-per-event/guest business rule. |
| household_rsvp_submission_items → submission, household guest, and invitation | Add/retain wedding-qualified columns/keys so each item proves same wedding, same household guest, and same guest invitation. The exact key tuple must be documented in the module’s physical design before migration. |

Other future module tables must receive the same table-by-table inventory before implementation. No unlisted composite FK should be inferred from a UUID alone. Candidate keys must be added only where a listed FK needs that exact column set or a product uniqueness rule requires it.

**Reasoning:** Relational constraints prevent cross-tenant references. Exact target key arity matters: a three-column unique key does not replace a two-column candidate key for a two-column FK.

**Security/data-integrity impact:** Prevents cross-workspace/wedding references even if a service check is missed. These constraints do not authorize reads, and membership ACTIVE state still needs lifecycle validation.

**Implementation dependency:** Approved columns for exact membership-period relationships, final ERD, module-specific FK inventory, migration order, and negative FK tests.

**Approval:** Required for the added membership-period FK columns and the final candidate-key list before migrations. RLS remains optional defense in depth, not a replacement for API checks.

## DBADR-007 — Protected history and SECURITY DEFINER functions

**Topic:** Append-only history with no direct protected-history mutation by mmm_app.

**Current source position:** Physical Database Design v0.3 §14.2 says audit tables should be append-only for ordinary runtime roles. Permission Catalogue v1.0 §5.1 says roles must not rewrite audit history. The confirmed role design includes mmm_history_writer and prohibits direct protected-history writes by runtime.

**Status:** The history-protection goal and role name are confirmed; function ownership and callable surface are proposed.

**Alternatives:**

1. Give mmm_app direct INSERT and revoke UPDATE/DELETE.
2. Generate history from base-table triggers under a narrow history-writer role.
3. Expose a small number of operation-specific application functions that perform a state change and create history.
4. Expose a generic function accepting arbitrary actor/resource/event/payload fields.

**Recommended decision:** Reject option 4 and do not grant mmm_app direct INSERT/UPDATE/DELETE on protected history. Use two distinct function classes:

| Function class | Invocation and grants |
|---|---|
| Trigger-invoked history/validation functions | Return trigger; attached to approved base-table triggers. mmm_app does not receive EXECUTE and cannot create triggers. Migration owner receives only the EXECUTE needed to install the trigger. PUBLIC EXECUTE is revoked. The trigger invokes the function automatically on the covered table event. |
| Direct application operation functions | Optional and separately approved, individually named functions for a narrowly defined business operation, never generic history insertion. If approved, grant EXECUTE to mmm_app only on that function. It validates actor context, resource/workspace relationship, allowed operation, current state, and transition, then records history atomically. No transfer function until DBADR-002 is approved. |

Use `mmm_history_writer` as owner only for trigger-invoked history functions. Grant it schema USAGE; INSERT on each named protected history table; and USAGE on only the sequences those inserts actually consume. Grant SELECT only on base-table columns the function reads to validate the event: ownership history requires workspace id/status/current-owner pointer, membership workspace/id/user/status, and user id/account status; family history requires wedding id/status/workspace, family id/wedding/type/status, and only the membership/assignment columns actually checked. Do not grant broad base-table SELECT. The effective migration role creating the trigger must have EXECUTE on its trigger function at trigger-creation time; when it owns the just-created function, owner privileges satisfy this. Runtime roles do not need direct EXECUTE merely for an installed trigger to fire. Revoke PUBLIC EXECUTE explicitly; do not grant trigger-function EXECUTE to `mmm_app`.

Do not expose a generic history-insertion function. A `SECURITY DEFINER` operation function callable by `mmm_app` is a separate, proposed class; do not add one by default to the initial schema. If separately approved, it must be individually named and narrowly scoped, and its owner must have only the base-table privileges needed for that operation. It validates the authenticated actor context, actor account and membership state, resource/workspace relationship, allowed operation, expected prior state, and permitted transition, then changes state and causes history to be recorded in the same transaction. `mmm_app` receives EXECUTE only on approved operation functions and never on a function accepting arbitrary actor/resource/event values. No transfer function before DBADR-002 approval. If a safe owner boundary cannot be demonstrated using the four confirmed roles, defer that operation rather than grant broad access.

The transfer to mmm_history_writer has a PostgreSQL schema privilege prerequisite: at the moment an existing function’s owner changes, the new owner must have CREATE on the function’s schema. Recommended controlled sequence:

1. A privileged bootstrap administrator verifies the database, target schema, intended function signature, and reviewed Alembic revision.
2. The administrator temporarily grants `mmm_schema_owner` membership in `mmm_history_writer` with SET allowed and INHERIT/ADMIN disallowed, so the function's current owner is able to SET ROLE to the proposed new owner as PostgreSQL requires. The administrator temporarily grants CREATE on the target schema directly to `mmm_history_writer`. The administrator separately grants `mmm_migrator` a temporary SET-capable, non-inheriting, non-admin membership in `mmm_schema_owner`.
3. Alembic connects with migration-only credentials. The migration session verifies its login/effective roles, sets its effective role to `mmm_schema_owner`, and verifies `session_user = mmm_migrator` and `current_user = mmm_schema_owner`. It remains `mmm_schema_owner` for the owner change; it must not SET ROLE to `mmm_history_writer` before changing ownership because the current role must own the function.
4. Alembic creates the trigger function, revokes PUBLIC EXECUTE, installs the trigger while the creating role has EXECUTE, transfers ownership to `mmm_history_writer`, and verifies catalog owner, SECURITY DEFINER flag, function-local search_path, trigger binding, grants, and absence of unintended grants. PostgreSQL requires the current owner to be able to SET ROLE to the new owner and the new owner to hold CREATE on the function schema at transfer time. The temporary schema grant is therefore mandatory for this handoff.
5. Immediately after verification, the privileged administrator revokes the temporary schema CREATE from `mmm_history_writer` and the temporary memberships (`mmm_history_writer` from `mmm_schema_owner`, and `mmm_schema_owner` from `mmm_migrator`). Verify that `mmm_history_writer` retains only schema USAGE, named base-column SELECT, named history INSERT/sequence rights, and function ownership; it has no permanent CREATE.
6. A later replacement of a history-writer-owned function must use a separately reviewed path: temporarily enable the migration role to SET ROLE to the function owner (directly or through a checked role chain), temporarily grant any required schema CREATE, execute the revision under the actual function owner, then revoke all temporary privileges. Do not assume the initial create/transfer sequence also authorizes later replacement.

The exact role-membership option syntax and replacement behavior must be tested against PostgreSQL 18 before implementation. The rule that the proposed new owner has CREATE on the function schema at ownership transfer is documented by PostgreSQL 18 `ALTER FUNCTION`; the trigger creator's EXECUTE prerequisite is documented by `CREATE TRIGGER`. This is design guidance, not executed SQL or an approved grant script. See [ALTER FUNCTION](https://www.postgresql.org/docs/18/sql-alterfunction.html) and [CREATE TRIGGER](https://www.postgresql.org/docs/18/sql-createtrigger.html).

Every privileged function must use a fixed trusted search_path: `pg_catalog` first, the approved application schema next, and `pg_temp` last. Schema-qualify application tables/functions inside the body; no user-writable schema may precede trusted objects. Revoke EXECUTE from PUBLIC explicitly. Do not grant runtime EXECUTE on trigger-returning functions. Grant `mmm_app` EXECUTE only on individually named and approved operation functions, never a generic history writer. `mmm_history_writer` never gets permanent schema CREATE and `mmm_app` cannot SET ROLE to it.

**Reasoning:** Trigger-generated history and narrow operation functions avoid turning a generic audit-insert function into an arbitrary event-forgery API. Temporary schema CREATE satisfies PostgreSQL’s ownership-transfer check without making history_writer a permanent schema creator.

**Security/data-integrity impact:** Restricts history writes and function authority. SECURITY DEFINER mistakes can elevate access, so owner, search_path, object qualification, arguments, and grants require review.

**Implementation dependency:** Role setup, exact base-column SELECT requirements, trigger/function definitions, temporary grant workflow, default privileges, and negative privilege tests.

**Approval:** Required before creating or granting any privileged function.

## DBADR-008 — Actor-context trust boundary

**Topic:** How database history records the authenticated API actor.

**Current source position:** HLD v1.3 §26.1 requires the backend to resolve identity and membership. Role Matrix v1.1 §§6/20 puts authorization in FastAPI/service policy. Physical Database Design v0.3 §14.2 has actor fields. The confirmed principle says database actor context is not application authentication.

**Status:** Trust principle confirmed; same-connection operating contract proposed.

**Alternatives:**

1. Trust a client-supplied actor ID.
2. Treat a PostgreSQL custom setting as authentication proof.
3. Authenticate/authorize in FastAPI and pass transaction-local actor context solely for atomic auditing and database consistency checks.

**Recommended decision:** Use option 3. One SQLAlchemy Session transaction and one checked-out database connection must perform all of: application authorization; transaction-local actor context setup; parent locking; state mutation; protected history function/trigger work; and commit. Never set context on one connection and mutate on another. Rollback clears transaction-local context and state.

SET LOCAL app.actor_user_id is not proof of identity. Any holder of mmm_app credentials can set a custom GUC. Database functions may validate that the actor ID exists, is in the relevant tenant, and matches the allowed state transition; they cannot independently prove the web authentication unless a separately approved authentication channel is added. Keep request authentication and permission evaluation in FastAPI.

**Reasoning:** Keeps the state change and audit event atomic while accurately describing what the database can trust.

**Security/data-integrity impact:** Avoids split-transaction audit gaps but does not make forged context impossible after runtime credential compromise.

**Implementation dependency:** FastAPI session/transaction boundary, operation function contract, non-logged context handling, and audit tests.

**Approval:** The trust principle is confirmed. Approve actor assertions and the precise audit assurance before history functions are implemented.

## DBADR-009 — Database roles, grants, and bootstrap administrator

**Topic:** Object ownership, runtime access, migration access, history access, and initial privileged setup.

**Current source position:** README and Phase 1.2 code separate mmm_app runtime credentials from mmm_migrator Alembic credentials. User-confirmed architecture adds mmm_schema_owner and mmm_history_writer. The PDFs require least privilege and append-only audit but do not define this role set.

**Status:** The four role names and separation are confirmed; the exact privilege matrix and bootstrap path remain unresolved.

**Alternatives:**

1. Let runtime own application schema objects.
2. Separate a NOLOGIN schema owner, migration login, runtime login, and narrow history-writer role.
3. Use a superuser for runtime and migrations.

**Recommended decision:** Reject superuser runtime access and implement separate roles:

| Role | Proposed ownership/privileges |
|---|---|
| mmm_schema_owner | NOLOGIN. Owns application schema, tables, ordinary sequences, indexes, constraints, and ordinary functions. No runtime membership. |
| mmm_migrator | Dedicated Alembic login, separate from runtime settings. No business DML. No permanent broad role membership. Temporary SET ROLE capability only during a reviewed migration window. |
| mmm_app | Runtime login. CONNECT, schema USAGE, and exact table/sequence privileges needed for non-protected business operations. No schema CREATE, DDL, ownership, elevated membership, or direct protected-history INSERT/UPDATE/DELETE. |
| mmm_history_writer | NOLOGIN. Owns only approved privileged history functions; schema USAGE; narrow SELECT on base columns needed for validation; INSERT on specified history tables and only required sequence privileges. No permanent schema CREATE and no membership granted to mmm_app. |

Revoke PUBLIC schema CREATE, unnecessary database privileges, and PUBLIC EXECUTE on privileged functions. Set ALTER DEFAULT PRIVILEGES under the role that creates each class of future object. The exact per-table runtime SELECT/INSERT/UPDATE/DELETE grants and protected-history read grants are not yet approved and must be tabulated before bootstrap.

Use a separately controlled bootstrap administrator for role creation and privilege handoff. Do not put its credential in the repository, environment examples, command history, or logs. No credential value or account name is decided here. The bootstrap identity, secure local credential entry, rotation, and emergency recovery remain unresolved.

**Reasoning:** Separates ownership, controlled DDL, normal API access, and narrow history writes.

**Security/data-integrity impact:** Limits runtime compromise and prevents schema mutation or direct protected-history changes.

**Implementation dependency:** Exact grant matrix, bootstrap/admin procedure, function owner plan, default privileges, and role-negative tests.

**Approval:** Required before any database role creation or bootstrap.

## DBADR-010 — Alembic privilege elevation and object ownership

**Topic:** How Alembic changes objects while preserving intended ownership.

**Current source position:** README makes Alembic the sole schema migration authority and requires reviewed PostgreSQL-specific migrations. Physical Database Design v0.3 §§21/22/27 requires migration review, forward-compatible work, and testing. Repository alembic/env.py uses migration-only settings but no revision or model registration exists.

**Status:** Alembic authority is confirmed; temporary elevation sequence is proposed.

**Alternatives:**

1. Alembic logs in as mmm_schema_owner (not possible while it is NOLOGIN unless a privileged session sets role).
2. Permanent mmm_migrator membership in owner/history roles.
3. Temporary role membership and privilege window controlled by a bootstrap administrator.
4. Execute schema DDL outside Alembic.

**Recommended decision:** Keep all schema/function/trigger/constraint/grant changes represented by Alembic revisions. Do not use the runtime credential or perform unrecorded manual schema DDL. For each reviewed migration window:

1. A privileged bootstrap administrator records the intended database, revision, operator, start time, and required temporary memberships/privileges.
2. The administrator temporarily enables mmm_migrator login if it is disabled and grants only the required SET ROLE membership to mmm_schema_owner. For a function ownership transfer, apply DBADR-007’s temporary mmm_history_writer membership and schema CREATE grant only for that operation.
3. Alembic connects using MMM_MIGRATION_DB_USER/PASSWORD, never MMM_DB_USER/PASSWORD. On the same migration connection, env.py sets role to mmm_schema_owner and verifies session_user is mmm_migrator and current_user is mmm_schema_owner before any DDL. If either identity check fails, it aborts before running revisions.
4. Alembic executes the reviewed revision. Revision assertions verify expected owners of schema objects/functions and the expected Alembic revision. Function ownership changes are recorded in the versioned revision and independently logged by the privileged operator with actor, reason/change reference, timestamp, database, and post-change owner verification.
5. On normal success, the administrator revokes every temporary membership/CREATE grant and disables migration login if that is the approved operating policy. Verify the revocation and catalog ownership before application use resumes.

Failure and crash cleanup: On ordinary exception, Alembic rolls back its open transaction and closes the connection; an external privileged cleanup step still revokes role memberships/schema CREATE and disables login. If the host/process crashes, do not assume the cleanup handler ran or that commit outcome is known. Before any retry or application release, the bootstrap administrator disables mmm_migrator login, revokes all temporary membership/CREATE privileges, checks the Alembic revision and object/function owners, and determines whether to resume or restore. PostgreSQL role membership has no automatic expiry, so the proposal does not claim crash-proof automatic revocation. A process wrapper with finally cleanup is useful but is not sufficient for power loss.

**Reasoning:** Alembic remains the sole schema history while privilege escalation is temporary, explicit, and auditable.

**Security/data-integrity impact:** During the migration window, mmm_migrator can SET ROLE to the schema owner. The window must be short and never overlap normal runtime credential use.

**Implementation dependency:** Role-membership semantics tested on PostgreSQL 18, operator runbook, migration env checks, failure recovery, and empty-database verification.

**Approval:** Required before first migration. Runtime and migration credentials must remain separate.

## DBADR-011 — Email verification and local delivery

**Topic:** Require email verification before workspace creation without paid development email.

**Current source position:** API Design v1.0 §4 includes email verification and a PENDING account response; it requires verification before sensitive account operations but does not explicitly name workspace creation. User-confirmed decision requires verification before workspace creation and a local development sink.

**Status:** Verification gate and local-sink requirement are confirmed; sink/tool choice is unresolved.

**Alternatives:**

1. Local-only SMTP capture sink.
2. In-memory fake for all development.
3. Console/file delivery.
4. Paid provider in local development.

**Recommended decision:** Gate workspace creation on verified email. Keep delivery behind a replaceable adapter. Use a local-only SMTP capture sink for manual development and an in-memory fake for automated tests; no external forwarding by default and no Docker dependency. Store a hash of the verification token, enforce one-time use/expiry/rate limits, avoid account enumeration, and never log the token. Do not select or install a specific local sink until approved.

**Reasoning:** Satisfies the verified-account prerequisite without paid delivery and keeps tests deterministic.

**Security/data-integrity impact:** Prevents unverified identities from creating workspaces and limits token disclosure.

**Implementation dependency:** User/email schema, verification lifecycle, local adapter, rate limits, and endpoint guard.

**Approval:** Verification gate and local-sink requirement are confirmed. Explicit approval is still needed for a concrete sink and operational defaults.

## DBADR-012 — PostgreSQL tests and concurrency

**Topic:** Testing real PostgreSQL constraints, privileges, rollback, and concurrent operations.

**Current source position:** HLD v1.3 §29 and Database Design v0.5 §§17/26 call for PostgreSQL integration, transaction, constraint, and security tests. Physical Database Design v0.3 §19 requires locking, uniqueness, idempotency, and history. Current repository tests are unit/foundation tests only.

**Status:** PostgreSQL integration/concurrency testing is confirmed; fixture and retry details are proposed.

**Alternatives:**

1. SQLite-only tests.
2. PostgreSQL constraints with sequential integration tests.
3. PostgreSQL with isolated roles, direct SQL, rollback, two-session concurrency, and API tests.

**Recommended decision:** Use disposable PostgreSQL 18.7 test databases on the native local test instance or a separate test cluster. Never use make_my_marriage_dev as a test database. A fixture creates a uniquely named disposable database and non-production test roles from a separately controlled test administrator, tags the database with a test-run identifier, verifies the target name/cluster before cleanup, and drops only that exact test database/roles. Each parallel test worker gets its own database or an isolated schema plus independent role set; concurrency tests use two independent connections in the same test database. Do not reuse production/local-development credentials in tests.

### Required two-session tests

| Invariant | Session A | Session B | Required outcome |
|---|---|---|---|
| Owner transfer versus suspension | Locks the workspace, performs an approved transfer, and pauses before commit. | Attempts to suspend/end the current owner membership. | B waits; after A commits, B re-reads current state and is rejected unless it performs a separately approved valid operation. No ownerless active workspace commits. |
| Competing owner transfers | Locks workspace and changes owner/history. | Attempts a second transfer against the old owner state. | Operations serialize; B validates the now-current owner and cannot append a contradictory history event. |
| Family replacement race | Locks wedding and deactivates/reactivates a family type in one transaction. | Attempts a competing active-family change for the same wedding/type. | B waits or receives a uniqueness/validation failure; exactly one active family of the type remains at commit. |
| Opposite-family deactivation race | Attempts BRIDE deactivation. | Attempts GROOM deactivation concurrently. | Both cannot commit leaving zero of each; at least one transaction fails/rolls back under the invariant. |
| Archive/reactivation race | Archives or reactivates a wedding with required family changes. | Attempts concurrent family lifecycle changes. | Parent locking serializes status and family transitions; final state obeys the active-wedding invariant. |
| Atomic initial workspace/wedding creation | Inserts parent, child rows, pointer, and history, then rolls back after an injected failure. | Observes from another connection. | No partial workspace/owner/history or wedding/family rows are visible after rollback. |
| Direct runtime SQL | Connects as mmm_app and tries direct owner-pointer/status/history mutation. | Separately calls only granted operation functions. | Direct protected writes and role assumption fail; any permitted function performs its validated operation atomically. |
| Commit-time invariant | Uses a privileged test path to attempt a final invalid state without disabling triggers. | Observes the commit. | Deferred constraint failure aborts the complete transaction. |

READ COMMITTED is the proposed baseline. Under READ COMMITTED, commands use command-level snapshots. A transaction that waits for a parent lock must perform validation as a later statement after the wait; do not combine lock acquisition and row counting in one statement whose snapshot may predate the wait. The lock is acquired before mutation, retained through commit, and deferred validation then checks the transaction’s final state. Application services explicitly lock the parent first. Critical `mmm_app` owner/family lifecycle writes should be exposed only through separately approved operation-specific functions or service paths with equivalent parent locking; direct column/table privileges must not let runtime bypass that sequence. Any direct-DML path granted to another approved role must acquire the same parent lock before invariant mutation and be tested under two sessions. Deferred triggers alone do not serialize concurrent writers.

Acquire locks in a documented stable order: workspace parent, wedding parent, then affected membership/family rows ordered by primary key. Multi-parent work must lock parent IDs in stable order. Deadlocks abort a transaction; correctness must not depend on avoiding every deadlock.

### SQLSTATE and retry policy

- **PostgreSQL-defined transaction outcomes:** SQLSTATE `40P01` is `deadlock_detected`; SQLSTATE `40001` is `serialization_failure`. These are the transaction failure codes identified here as concurrency retry candidates; `40001` is principally relevant if isolation is raised above the proposed READ COMMITTED baseline. A code identifies the database outcome, not an unconditional command to retry.
- **Proposed application policy:** Retry only an idempotent/replay-safe whole transaction after rechecking authorization and current state. Do not treat constraint, authorization, validation, or arbitrary connection failures as concurrency retries.
- **Unresolved limit:** No retry count/backoff is confirmed. At most three attempts with bounded jitter is a proposal requiring approval; exhaustion should surface a retryable service error.

**Reasoning:** Application transactions alone cannot protect direct SQL clients or prove PostgreSQL-specific behavior. Real roles, separate sessions, and rollback assertions are necessary.

**Security/data-integrity impact:** Proves that race conditions fail safely and that runtime credentials cannot bypass tenant/history protections.

**Implementation dependency:** Disposable DB fixture, test-only role provisioning, transaction barriers, verified cluster configuration, and teardown safety.

**Approval:** The test requirement is confirmed. Approve test role provisioning, READ COMMITTED protocol, and retry limit before implementation.

## DBADR-013 — API authorization mapping

**Topic:** Convert the documented permission model into route/service checks.

**Current source position:** HLD v1.3 §§9/11 and Role Matrix v1.1 §§6/20 require account/session, workspace, wedding, role/assignment, visibility, field, and workflow checks. Permission Catalogue v1.0 §16 marks endpoint-to-permission mapping pending. API Design v1.0 §§22–23 says dependencies remain unvalidated and the API is not production-ready.

**Status:** Tenant and family-privacy principles are confirmed; route mapping is unresolved.

**Alternatives:**

1. Frontend navigation/filters and client-supplied IDs.
2. Coarse owner checks for all operations.
3. An approved per-endpoint map of identity, tenant, role, scope, field, and workflow checks.

**Recommended decision:** Never trust client-supplied ownership or frontend filtering. For the first vertical slice, enforce the minimum server-side rules for verified identity, active membership, workspace owner operations, wedding creation within the authorized workspace, and cross-tenant denial. Do not claim complete RBAC/ABAC. Before broader routes, approve a route-to-permission matrix using stable codes and explicit read/export/field rules.

**Reasoning:** The design sources require backend enforcement but mark exact endpoint mapping as pending.

**Security/data-integrity impact:** Blocks IDOR/cross-tenant access while preventing an incomplete role catalogue from being presented as implemented.

**Implementation dependency:** Authentication, membership periods, tenant FKs, same-transaction actor context, and two-user security tests.

**Approval:** Required for the first-slice authorization map and later full endpoint mapping.

## DBADR-014 — Deletion, archival, audit retention, and personal-data deletion

**Topic:** Preserve business history while providing a separately governed privacy-deletion path.

**Current source position:** Database Design v0.5 §16 distinguishes access revocation, relationship removal, soft deletion, archival, anonymization, permanent database deletion, and object-storage deletion. Physical Database Design v0.3 §§5–6/14 says important history must not be silently destroyed. Product Requirements v1.2 §9 defines wedding lifecycle/archive. Retention periods are not specified.

**Status:** Preserve history/no unsafe cascade principle is confirmed; retention and personal-data deletion policy remain unresolved.

**Alternatives:**

1. Cascade-delete an entire tenant tree.
2. Archive operational records and preserve audit history.
3. Anonymize selected personal fields while retaining referential audit facts.
4. Hard-delete only after a separately approved dependency/retention check.

**Recommended decision:** Separate audit retention from personal-data retention. Never use broad cascading deletes for workspaces, memberships, ownership history, weddings, families, financial records, or audit records. Archive and revoke access through state transitions. Keep audit events minimal and exclude secrets and unnecessary personal snapshots.

For a personal-data deletion request, first revoke sessions/tokens and end active memberships/assignments. Inventory references from account methods, profile/contact data, memberships, owner-history actor/owner IDs, family membership, role assignments, financial and business records, access audits, and general audit events. Anonymization may remove/replace PII in profile/contact/authentication records without rewriting event history; whether stable actor IDs can remain is a legal/policy decision, not assumed anonymous here. Hard deletion is blocked by retained FKs/history until the approved policy defines which references may be nulled, pseudonymized, retained, or removed. Use restrictive deletion behavior for integrity-critical references rather than silent cascade. Preserve an audit record of the deletion operation without copying the deleted PII into that record.

No legal retention duration, erasure exception, anonymization threshold, or jurisdiction-specific rule is proposed as fact. Those require legal/privacy approval.

**Reasoning:** Audit integrity and personal-data minimization have different purposes and retention bases; one generic delete policy cannot safely govern both.

**Security/data-integrity impact:** Avoids destructive cascade loss and avoids treating a pseudonymous identifier as automatically non-personal.

**Implementation dependency:** Legal/privacy review, per-entity data inventory, FK delete actions, object-storage cleanup, and auditable deletion workflows.

**Approval:** Required for anonymization behavior, hard-delete dependencies, audit retention, and all exceptions. No retention period is invented here.

## Workspace creation and circular owner FK sequence

This sequence is a proposal under DBADR-001 and DBADR-006; it is not SQL:

1. Migration creation order is: users; workspaces with nullable current-owner membership pointer; workspace_memberships with its workspace FK and the two candidate keys; then the deferred composite owner FK and deferred invariant trigger. The owner FK is added after the membership table exists, which resolves the DDL circular dependency.
2. In one API database transaction, insert the active workspace with owner pointer NULL; insert the initial ACTIVE owner membership; update the workspace pointer to that membership; append the INITIAL_ASSIGNMENT ownership event; commit.
3. The deferred FK checks that the referenced membership exists at commit. The deferred owner validator checks that the active workspace has a non-NULL pointer to an ACTIVE membership in that workspace. Initial ownership history validates the new membership/user snapshot and authenticated creator context.
4. Any failure rolls back the workspace, membership, pointer update, and history together. The API must use one SQLAlchemy Session/connection and transaction for actor context, all inserts/updates, and history invocation.

The pointer is initially unset only inside the transaction; it cannot remain unset for an ACTIVE workspace after commit. If the user instead approves an insert-time preallocated membership UUID with a non-null deferred FK, revise this sequence before DDL; do not mix both strategies.

## Alembic temporary privilege window and cleanup

This section cross-references and operationalizes DBADR-007; it does not establish a second grant path:

1. A privileged bootstrap administrator—not Alembic and not `mmm_app`—approves the target database, revision, operator, and temporary grant list. The administrator enables the migration login only for the window and grants `mmm_migrator` temporary SET-capable, non-inheriting, non-admin membership in `mmm_schema_owner`.
2. For an ownership transfer to `mmm_history_writer`, the administrator additionally grants `mmm_history_writer` temporary SET-capable membership to `mmm_schema_owner` and temporary CREATE on the function schema to `mmm_history_writer`. These are direct, time-bounded operational grants, not permanent default privileges. The direction matters: the current function owner (`mmm_schema_owner`) must be able to SET ROLE to the proposed new owner, and the new owner must have CREATE on the schema at transfer time.
3. Alembic uses only `MMM_MIGRATION_DB_USER`/`MMM_MIGRATION_DB_PASSWORD`. On the same migration connection it verifies login identity, executes `SET ROLE mmm_schema_owner`, and verifies both `session_user` and `current_user` before DDL. It aborts before the revision if any assertion fails. It must remain effective `mmm_schema_owner` during ALTER OWNER.
4. The revision records the intended owner and grant state; the privileged operator log records grantor, migration operator, reason/change reference, database, role edges and schema grant, start/end timestamps, Alembic revision, resulting function owner/attributes, and revocation verification. This makes transfer auditable even if the database migration transaction rolls back.
5. After success or ordinary failure, the administrator revokes every temporary role membership and schema CREATE grant and verifies those revocations plus Alembic revision/object ownership. Disable the migration login outside approved windows if the operational policy supports it.
6. After a process/host crash, assume neither cleanup nor outcome. Before application traffic or retry, disable the migration login, revoke all temporary grants, inspect migration version and catalogs, compare them with the revision audit, and explicitly decide resume/restore. PostgreSQL does not time-expire role membership; a `finally` handler is not crash-safe.

The exact membership-option syntax and cleanup runbook require PostgreSQL 18 validation and approval. PostgreSQL membership SET semantics are documented in [Role Membership](https://www.postgresql.org/docs/18/role-membership.html). Alembic remains the sole schema migration authority; runtime credentials remain separate.

## Cross-cutting owner/family concurrency protocol

This is a proposed protocol; it is not proof of production correctness:

1. **Begin one transaction/connection.** FastAPI authenticates/authorizes, sets transaction-local actor context, and performs the operation on the same SQLAlchemy connection.
2. **Acquire parent locks before invariant mutation.** Workspace ownership/membership operations lock the workspace parent. Family operations lock the wedding parent. If both are touched, acquire workspace IDs ascending, then wedding IDs ascending, then membership/family rows by primary key. Keep locks through commit/rollback.
3. **Re-read after lock waits.** Under READ COMMITTED, execute a fresh command after the wait to re-read actor/account/membership/current owner or wedding/family state. Do not combine the lock and aggregate count into one command with a snapshot that started before the wait.
4. **Mutate and append history atomically.** Only after state validation, change pointer/status/family rows and generate history in the same transaction. Immediate partial unique indexes reject duplicates.
5. **Run deferred final-state validation at commit.** The parent lock remains held while deferred checks validate every affected OLD and NEW workspace/wedding. Failure rolls back every business and history write.
6. **Constrain direct SQL.** `mmm_app` cannot directly change protected owner/lifecycle fields or protected history. It uses approved operation-specific paths that acquire the parent lock before DML. If a direct-DML privilege is approved for another role, an immediate database guard must acquire the same parent lock before mutation and be covered by the same tests. Privileged migration/bootstrap roles and superusers remain outside the runtime threat guarantee.

An AFTER DEFERRABLE INITIALLY DEFERRED trigger by itself does not serialize concurrent transactions. Parent locking must happen before invariant mutation, and deferred validation must re-read final state after waits. Multi-parent batches can deadlock; stable ordering reduces but cannot eliminate deadlocks. Deadlock-victim rollback preserves integrity only when all allowed write paths use the same protocol. PostgreSQL READ COMMITTED snapshot behavior is described in [Transaction Isolation](https://www.postgresql.org/docs/18/transaction-iso.html).

## Current repository fit

- README and runtime settings use a configurable PostgreSQL endpoint; user confirms PostgreSQL 18.7 was authenticated previously on port 5434. No database connection was made for v1.1.
- Docker is absent from the scaffold and not required by the current confirmed decision.
- Runtime and Alembic settings are separate. Alembic reads only migration settings through env.py. No roles or actual grants have been created or checked.
- Alembic has no revisions; Base.metadata has no domain models. No business tables, triggers, bootstrap scripts, or history functions exist.
- FastAPI has health endpoints only. The web page is a static landing page. Authentication, email-verification flow, workspace/wedding APIs, and tenant authorization are not implemented.
- Existing tests cover foundation/configuration behavior. PostgreSQL constraints, privileges, history, concurrency, rollback, and two-user API tests remain outstanding.
- README repeats the environment-file precedence explanation; this is editorial duplication, not a credential-source change.

## Remaining P0 decisions requiring approval

1. Approve the exact workspace owner FK, nullable-during-transaction pointer rule, parent locks, deferred validation, and inactive-workspace behavior.
2. Approve archive/reactivation family semantics and the complete family-deactivation disposition rules.
3. Approve the candidate-key/composite-FK inventory, including whether family/role memberships reference exact workspace-membership periods.
4. Approve the exact mmm_history_writer SELECT/INSERT/sequence privileges, function classes, SECURITY DEFINER owners, fixed search_path, and PUBLIC/runtime EXECUTE grants.
5. Approve who operates the bootstrap administrator, the temporary membership/CREATE window, migration SET ROLE checks, and crash cleanup procedure.
6. Approve the creation transaction and initial ownership/family history event contract.
7. Approve test database/role provisioning and test isolation. No test database or role is created by this register.
8. Approve the family deactivation and personal-data deletion dependency rules before those lifecycle operations are implemented.
9. Keep ownership transfer absent from the initial API; separately approve recipient acceptance and recovery before any transfer function/endpoint is built.

The confirmed invariant, ownership pointer direction, family exact-one/deferred direction, membership state meanings, email-verification gate, role separation, Alembic authority, and test requirement do not need reconfirmation. Their proposed physical implementation details still need approval as listed above.

## Safely deferred decisions

- Ownership-transfer acceptance workflow and recovery policy, provided transfer endpoints/functions are not implemented.
- Full RBAC/ABAC engine and broad route mapping beyond the first owner/tenant slice.
- PostgreSQL RLS as defense in depth.
- History read grants beyond the minimum approved API needs.
- MFA and production email provider.
- Legal retention periods, anonymization thresholds, and hard-delete exceptions.
- Detailed cross-tenant constraints for later guest, event, RSVP, finance, media, and operations modules, until those modules are designed; each must have its own candidate-key/FK inventory before migration.

Deferral must not make the initial schema incompatible with these later decisions or leave an incomplete route available.

## Recommended next-document sequence

### Physical Database Design v0.4

1. Carry forward only confirmed decisions as confirmed and preserve proposed/unresolved labels.
2. Define the complete first-scope table/key/FK inventory, including membership-period links and history snapshots.
3. Define lifecycle checks/transitions for workspace, membership, wedding, and family.
4. Specify parent lock protocol, OLD/NEW parent discovery, READ COMMITTED post-wait re-read, immediate uniqueness, deferred commit checks, and rollback semantics in prose.
5. Define history event fields, actor consistency, function classes, exact base-column SELECT requirements, and protected-history ownership.
6. Define archive, family deactivation, and personal-data deletion dependencies without legal durations.
7. Map every invariant to direct SQL, rollback, two-session concurrency, and API tests.

### Database Bootstrap and Migration Specification v1.0

1. Define isolated disposable PostgreSQL 18.7 test databases/roles and safe teardown.
2. Define bootstrap administrator credential handling, role creation order, schema/table/sequence/function ownership, per-role grants, default privileges, and PUBLIC revocations.
3. Define temporary migration membership, SET ROLE verification, temporary schema CREATE for function owner transfer, post-migration revocation, and crash cleanup.
4. Define runtime/migration connection separation and one-connection actor-context/history transactions.
5. Define Alembic model discovery and explicit reviewed revisions for PostgreSQL-specific indexes, functions, triggers, and deferred constraints.
6. Define empty-database upgrade, approved downgrade policy, owner checks, direct-SQL privilege tests, rollback tests, and concurrency tests.
7. After separate approval, implement the migrations and verify against PostgreSQL 18.7. This register creates no roles, SQL, database objects, or migrations.

## Limitation

This is a review register, not an approved physical ERD, executable DDL, validated PostgreSQL implementation, or reconstruction of the missing v2.2/v2.0 documents. All proposed details remain proposals until the user approves them.
