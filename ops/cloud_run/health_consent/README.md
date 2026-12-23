# Health consent and retirement
Ranking and the former daily overall emotion display are permanently retired. Do not restore old generation, reservation, RPC, routes, data or screens. Static HTTP 410 compatibility responses deny obsolete requests.
The retirement SQL is retained as a migration record, not a feature. The production ranking migration and derived-artifact cleanup were already applied on 2026-12-23.
The remaining consent revision, aggregate access and monthly source migrations require a coordinated API/worker/push/daily release. Activate the new consent document only when the new client and server are ready. Do not open registration or sales as part of this release.

Withdrawal management: apply `withdrawal-management.sql` before deploying the management-route API; deploy the matching client notice, then apply `activate-withdrawal-v2.sql`. This is not a grant: former grants stay invalid until new explicit consent. Historical withdrawals retain private saved-record read/delete and existing account/subscription management, with no generation permission.
