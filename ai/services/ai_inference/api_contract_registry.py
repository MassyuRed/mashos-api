from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional, Tuple

from fastapi import Request

API_CONTRACT_POLICY_VERSION = "2026-04-20.myprofile-lookup.v1"

REQUEST_POLICY_ADDITIVE_ONLY = "additive-only"
RESPONSE_POLICY_ADDITIVE_ONLY = "additive-only"
OWNER_PUBLIC_API = "public-api"


@dataclass(frozen=True)
class ApiContractEntry:
    method: str
    path: str
    contract_id: str
    owner: str
    request_policy: str
    response_policy: str
    deprecated: bool = False
    replacement: Optional[str] = None
    notes: Optional[str] = None


PUBLIC_API_CONTRACTS: Tuple[ApiContractEntry, ...] = (
    ApiContractEntry('GET', '/emlis/threads/by-input/{emotion_id}', 'emlis.thread.read.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Q4 mode-gated reader; authenticated owner, persisted snapshots, no generation; additive can_write'),
    ApiContractEntry('POST', '/emlis/threads/{thread_id}/answers', 'emlis.thread.answer.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Q4 admitted writes only; one answer per issued question, meaning before body'),
    ApiContractEntry('POST', '/emlis/threads/{thread_id}/actions', 'emlis.thread.action.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Q4 admitted writes only; skip/stop or confirmed transient failure retry; Q3 explicit continuation within server budget'),
    ApiContractEntry('POST', '/emlis/threads/{thread_id}/frames', 'emlis.thread.frame_feedback.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Q4 admitted writes only; owned tentative frame confirmation, rejection or correction; no question budget'),
    ApiContractEntry('POST', '/emlis/threads/{thread_id}/corrections', 'emlis.thread.interpretation_correction.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Owned completed natural reply; exact target excerpt and user explanation, persisted separate source; existing question budget unchanged'),
    ApiContractEntry('GET', '/emlis/map-updates', 'emlis.map_updates.list.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Paid owner, current map notes including paused entries'),
    ApiContractEntry('POST', '/emlis/map-updates/{entry_id}', 'emlis.map_updates.change.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Edit, delete, pause or resume a map note at its expected revision'),
    ApiContractEntry('GET', '/emlis/interpretation-updates', 'emlis.interpretation_updates.list.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Paid owner, paged private explanations and rereads'),
    ApiContractEntry('POST', '/emlis/interpretation-updates/{entry_id}', 'emlis.interpretation_updates.change.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Paid owner, expected revision, edit, delete or change future use'),
    ApiContractEntry('GET', '/app/bootstrap', 'app.bootstrap.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Runtime guardrail / maintenance switch'),
    ApiContractEntry('GET', '/app/startup', 'app.startup.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Auth-required startup bundle for unread / popup / lightweight prefetch only; Home hydration moved to /home/state'),
    ApiContractEntry('GET', '/home/state', 'home.state.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Auth-required Home hydration bundle. DeepInsight state is read through its own route.'),
    ApiContractEntry('POST', '/ops/client-events', 'ops.client_events.write.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Best-effort RN client observability event ingest; no product state mutation'),
    ApiContractEntry('POST', '/emotion/submit', 'emotion.submit.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Legacy payloads must remain accepted; input_feedback.comment_text stays stable while input_feedback.emlis_ai remains additive-only across observation-kernel metadata expansions'),
    ApiContractEntry('GET', '/emotion/reflection/quota', 'emotion.reflection.quota.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Current-month publish quota / capability probe for Home reflection flow', deprecated=True, replacement='/emotion/piece/quota'),
    ApiContractEntry('POST', '/emotion/reflection/preview', 'emotion.reflection.preview.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Preview-only reflection generation; does not canonical-save Home input', deprecated=True, replacement='/emotion/piece/preview'),
    ApiContractEntry('POST', '/emotion/reflection/publish', 'emotion.reflection.publish.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Publishes a preview draft and reuses Home write fan-out / cache invalidation', deprecated=True, replacement='/emotion/piece/publish'),
    ApiContractEntry('POST', '/emotion/reflection/cancel', 'emotion.reflection.cancel.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Cancels a preview draft without mutating canonical Home input state', deprecated=True, replacement='/emotion/piece/cancel'),
    ApiContractEntry('GET', '/input/summary', 'input.summary.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('GET', '/account/profile/me', 'account.profile.me.read.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('GET', '/account/display-name/availability', 'account.display_name.availability.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Self-edit display name preflight availability check'),
    ApiContractEntry('PATCH', '/account/profile/me', 'account.profile.me.patch.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('POST', '/account/delete', 'account.delete.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Delete lifecycle is server-owned'),
    ApiContractEntry('GET', '/account/profile', 'account.profile.read.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('GET', '/account/id-search', 'account.id_search.read.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Signed-in exact Share ID lookup returning account ID and display name'),
    ApiContractEntry('POST', '/moderation/reports', 'moderation.reports.create.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('GET', '/moderation/blocks', 'moderation.blocks.list.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('PUT', '/moderation/blocks/{user_id}', 'moderation.blocks.put.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('DELETE', '/moderation/blocks/{user_id}', 'moderation.blocks.delete.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('GET', '/account/visibility/me', 'account.visibility.me.read.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('PATCH', '/account/visibility/me', 'account.visibility.me.patch.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('GET', '/account/status', 'account.status.read.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('GET', '/account/profile-create', 'account.profile_create.read.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, deprecated=True, notes='Retired compatibility route (HTTP 410)'),
    ApiContractEntry('GET', '/friends/feed', 'friends.feed.read.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, deprecated=True, replacement='/emotion-log/feed'),
    ApiContractEntry('GET', '/friends/manage', 'friends.manage.read.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, deprecated=True, notes='Retired compatibility route'),
    ApiContractEntry('GET', '/friends/unread-status', 'friends.unread.status.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, deprecated=True, replacement='/emotion-log/unread-status'),
    ApiContractEntry('POST', '/friends/unread/read-feed', 'friends.unread.read_feed.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, deprecated=True, replacement='/emotion-log/unread/read-feed'),
    ApiContractEntry('POST', '/friends/unread/read-requests', 'friends.unread.read_requests.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, deprecated=True, replacement='/follow/requests/read'),
    ApiContractEntry('GET', '/emotion-log/feed', 'emotion_log.feed.read.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Current EmotionLog feed replacement for legacy /friends/feed'),
    ApiContractEntry('GET', '/emotion-log/unread-status', 'emotion_log.unread.status.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Current EmotionLog unread replacement for legacy /friends/unread-status'),
    ApiContractEntry('POST', '/emotion-log/unread/read-feed', 'emotion_log.unread.read_feed.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Current EmotionLog feed read marker'),
    ApiContractEntry('GET', '/report-reads/status', 'report_reads.status.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('POST', '/report-reads/mark', 'report_reads.mark.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('GET', '/report-reads/myweb-unread-status', 'report_reads.myweb_unread.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Unread badge tracks publish-governed MyWeb artifacts only', deprecated=True, replacement='/report-reads/analysis-unread-status'),
    ApiContractEntry('GET', '/myweb/home-summary', 'myweb.home_summary.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, deprecated=True, replacement='/analysis/home-summary'),
    ApiContractEntry('GET', '/myweb/reports/{report_id}/weekly-days', 'myweb.report.weekly_days.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Detail is readable only for publish-governed weekly reports', deprecated=True, replacement='/analysis/reports/{report_id}/weekly-days'),
    ApiContractEntry('GET', '/myprofile/reports/history', 'myprofile.reports.history.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='History excludes non-publishable self-structure rows', deprecated=True, replacement='/self-structure/reports/history'),
    ApiContractEntry('GET', '/myprofile/latest/status', 'myprofile.latest.status.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Lightweight latest self-structure version probe for in-app banner polling', deprecated=True, replacement='/self-structure/latest/status'),
    ApiContractEntry('GET', '/myprofile/reports/{report_id}', 'myprofile.reports.detail.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Detail is readable only for publishable self-structure rows', deprecated=True, replacement='/self-structure/reports/{report_id}'),
    ApiContractEntry('DELETE', '/emotion/history/{emotion_id}', 'emotion.history.delete.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('GET', '/myprofile/follow-list', 'myprofile.follow_list.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, deprecated=True, replacement='/follow/list'),
    ApiContractEntry('GET', '/myprofile/lookup', 'myprofile.lookup.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Exact-match Connect ID lookup for in-app search/follow only; no display_name or Share ID fallback', deprecated=True, replacement='/connect/lookup'),
    ApiContractEntry('GET', '/mymodel/qna/detail', 'mymodel.qna.detail.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, deprecated=True, replacement='/piece/detail'),
    ApiContractEntry('GET', '/mymodel/qna/echoes/history', 'mymodel.qna.echoes.history.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, deprecated=True, replacement='/piece/resonances/history'),
    ApiContractEntry('GET', '/mymodel/qna/discoveries/history', 'mymodel.qna.discoveries.history.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, deprecated=True, notes='Retired compatibility route'),
    ApiContractEntry('POST', '/activity/login', 'activity.login.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Client login heartbeat / streak touch'),
    ApiContractEntry('GET', '/deep-insight', 'deep_insight.state.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('PATCH', '/deep-insight/theme-notification', 'deep_insight.theme_notification.update.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('POST', '/deep-insight/questions', 'deep_insight.questions.issue.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('GET', '/deep-insight/questions/{question_id}', 'deep_insight.questions.read.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('POST', '/deep-insight/answers', 'deep_insight.answers.submit.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('GET', '/notices/current', 'notice.current.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('GET', '/notices/history', 'notice.history.list.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('POST', '/notices/read', 'notice.read.mark.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('POST', '/notices/popup-seen', 'notice.popup_seen.mark.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('GET', '/report-distribution/settings', 'report_distribution.settings.read.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Bundled MyWeb/MyProfile distribution push settings'),
    ApiContractEntry('PATCH', '/report-distribution/settings', 'report_distribution.settings.patch.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Bundled MyWeb/MyProfile distribution push settings'),
    ApiContractEntry('GET', '/emotion/history/search', 'emotion.history.search.read.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('POST', '/emotion/history/search', 'emotion.history.search.query.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('POST', '/emotion/secret', 'emotion.secret.update.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, deprecated=True, notes='Retired compatibility route (HTTP 410)'),
    ApiContractEntry('POST', '/friends/request', 'friends.request.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, deprecated=True, replacement='/follow/request'),
    ApiContractEntry('POST', '/friends/requests/{request_id}/accept', 'friends.requests.accept.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, deprecated=True, replacement='/follow/requests/{request_id}/accept'),
    ApiContractEntry('POST', '/friends/requests/{request_id}/reject', 'friends.requests.reject.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, deprecated=True, replacement='/follow/requests/{request_id}/reject'),
    ApiContractEntry('POST', '/friends/requests/{request_id}/cancel', 'friends.requests.cancel.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, deprecated=True, replacement='/follow/requests/{request_id}/cancel'),
    ApiContractEntry('POST', '/friends/remove', 'friends.remove.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, deprecated=True, replacement='/follow/remove'),
    ApiContractEntry('GET', '/friends/notification-settings', 'friends.notification_settings.read.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, deprecated=True, replacement='/emotion-notifications/settings'),
    ApiContractEntry('POST', '/friends/notification-settings/{friend_user_id}', 'friends.notification_settings.update.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, deprecated=True, replacement='/emotion-notifications/settings/{friend_user_id}'),
    ApiContractEntry('GET', '/emotion-notifications/settings', 'emotion_notifications.settings.read.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Current EmotionNotification settings read surface'),
    ApiContractEntry('POST', '/emotion-notifications/settings/{friend_user_id}', 'emotion_notifications.settings.update.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Current EmotionNotification settings update surface'),
    ApiContractEntry('GET', '/global_summary', 'global_summary.read.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Daily app-wide aggregate counters; current JST day prefers synchronous refresh, historical days prefer READY artifacts, legacy table/RPC fallback retained'),
    ApiContractEntry('GET', '/profile-create/questions', 'profile.create.questions.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, deprecated=True, notes='Retired compatibility route (HTTP 410)'),
    ApiContractEntry('POST', '/profile-create/answers', 'profile.create.answers.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, deprecated=True, notes='Retired compatibility route (HTTP 410)'),
    ApiContractEntry('POST', '/mymodel/infer', 'mymodel.infer.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('GET', '/mymodel/qna/discoveries/reflections', 'mymodel.qna.discoveries.reflections.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, deprecated=True, notes='Retired compatibility route'),
    ApiContractEntry('GET', '/mymodel/qna/echoes/reflections', 'mymodel.qna.echoes.reflections.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, deprecated=True, replacement='/piece/resonances/pieces'),
    ApiContractEntry('GET', '/mymodel/qna/list', 'mymodel.qna.list.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, deprecated=True, replacement='/piece/library'),
    ApiContractEntry('GET', '/mymodel/qna/unread', 'mymodel.qna.unread.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, deprecated=True, replacement='/piece/unread'),
    ApiContractEntry('GET', '/mymodel/qna/unread-status', 'mymodel.qna.unread_status.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, deprecated=True, replacement='/piece/unread-status', notes='MyModel Home reflections unread aggregated across self + followed owners'),
    ApiContractEntry('POST', '/mymodel/qna/view', 'mymodel.qna.view.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, deprecated=True, replacement='/piece/view'),
    ApiContractEntry('POST', '/mymodel/qna/resonance', 'mymodel.qna.resonance.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, deprecated=True, replacement='/piece/resonance'),
    ApiContractEntry('POST', '/mymodel/qna/echoes/submit', 'mymodel.qna.echoes.submit.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, deprecated=True, replacement='/piece/resonances/submit'),
    ApiContractEntry('POST', '/mymodel/qna/echoes/delete', 'mymodel.qna.echoes.delete.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, deprecated=True, replacement='/piece/resonances/delete'),
    ApiContractEntry('POST', '/mymodel/qna/discoveries/submit', 'mymodel.qna.discoveries.submit.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, deprecated=True, notes='Retired compatibility route'),
    ApiContractEntry('POST', '/mymodel/qna/discoveries/delete', 'mymodel.qna.discoveries.delete.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, deprecated=True, notes='Retired compatibility route'),
    ApiContractEntry('GET', '/mymodel/recommend/users', 'mymodel.recommend.users.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, deprecated=True, replacement='/nexus/recommend/users'),
    ApiContractEntry('POST', '/myprofile/follow', 'myprofile.follow.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, deprecated=True, replacement='/follow/create'),
    ApiContractEntry('GET', '/myprofile/follow-requests/incoming', 'myprofile.follow_requests.incoming.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, deprecated=True, replacement='/follow/requests/incoming'),
    ApiContractEntry('GET', '/myprofile/follow-requests/outgoing', 'myprofile.follow_requests.outgoing.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, deprecated=True, replacement='/follow/requests/outgoing'),
    ApiContractEntry('POST', '/myprofile/follow-request/cancel', 'myprofile.follow_request.cancel.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, deprecated=True, replacement='/follow/request/cancel'),
    ApiContractEntry('POST', '/myprofile/follow-requests/approve', 'myprofile.follow_requests.approve.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, deprecated=True, replacement='/follow/requests/approve'),
    ApiContractEntry('POST', '/myprofile/follow-requests/reject', 'myprofile.follow_requests.reject.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, deprecated=True, replacement='/follow/requests/reject'),
    ApiContractEntry('GET', '/myprofile/follow-stats', 'myprofile.follow_stats.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, deprecated=True, replacement='/follow/stats'),
    ApiContractEntry('POST', '/myprofile/unfollow', 'myprofile.unfollow.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, deprecated=True, replacement='/follow/delete'),
    ApiContractEntry('POST', '/myprofile/remove-follower', 'myprofile.remove_follower.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, deprecated=True, replacement='/follow/remove-follower'),
    ApiContractEntry('POST', '/myprofile/monthly/ensure', 'myprofile.monthly.ensure.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, deprecated=True, replacement='/self-structure/monthly/ensure', notes='On-demand self-structure generation trigger'),
    ApiContractEntry('GET', '/myweb/reports/ready', 'myweb.reports.ready.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, deprecated=True, replacement='/analysis/reports/ready', notes='Shared publish governance + tier retention window'),
    ApiContractEntry('POST', '/myweb/reports/ensure', 'myweb.reports.ensure.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, deprecated=True, replacement='/analysis/reports/ensure', notes='On-demand MyWeb report generation trigger'),
    ApiContractEntry('GET', '/ranking/emotions', 'ranking.emotions.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, deprecated=True, notes='Permanently retired; static 410 only'),
    ApiContractEntry('GET', '/ranking/emotions/self', 'ranking.emotions.self.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, deprecated=True, notes='Permanently retired; static 410 only'),
    ApiContractEntry('GET', '/ranking/input_count', 'ranking.input_count.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, deprecated=True, notes='Retired compatibility route'),
    ApiContractEntry('GET', '/ranking/input_length', 'ranking.input_length.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, deprecated=True, notes='Retired compatibility route'),
    ApiContractEntry('GET', '/ranking/login_streak', 'ranking.login_streak.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, deprecated=True, notes='Retired compatibility route'),
    ApiContractEntry('GET', '/ranking/mymodel_used', 'ranking.mymodel_used.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, deprecated=True, notes='Retired compatibility route'),
    ApiContractEntry('GET', '/ranking/mymodel_questions', 'ranking.mymodel_questions.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, deprecated=True, notes='Retired compatibility route'),
    ApiContractEntry('GET', '/ranking/mymodel_resonances', 'ranking.mymodel_resonances.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, deprecated=True, notes='Retired compatibility route'),
    ApiContractEntry('GET', '/ranking/mymodel_discoveries', 'ranking.mymodel_discoveries.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, deprecated=True, notes='Retired compatibility route'),
    ApiContractEntry('GET', '/subscription/bootstrap', 'subscription.bootstrap.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Runtime subscription sales / plan config; plans may include additive emlis_ai metadata and marketing lines'),
    ApiContractEntry('POST', '/analysis/if-route/scenario-sets', 'analysis.if_route.scenario_sets.create.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Authenticated Premium owner; immutable IF or explicit Saved intent; no generated observation facts'),
    ApiContractEntry('GET', '/analysis/if-route/scenario-sets', 'analysis.if_route.scenario_sets.list.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Authenticated Premium owner; immutable IF or explicit Saved intent; no generated observation facts'),
    ApiContractEntry('GET', '/analysis/if-route/scenario-sets/{artifact_id}', 'analysis.if_route.scenario_sets.read.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Authenticated Premium owner; immutable IF or explicit Saved intent; no generated observation facts'),
    ApiContractEntry('DELETE', '/analysis/if-route/scenario-sets/{artifact_id}', 'analysis.if_route.scenario_sets.delete.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Authenticated Premium owner; immutable IF or explicit Saved intent; no generated observation facts'),
    ApiContractEntry('POST', '/analysis/saved-route-intents', 'analysis.saved_route_intents.create.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Authenticated Premium owner; immutable IF or explicit Saved intent; no generated observation facts'),
    ApiContractEntry('GET', '/analysis/saved-route-intents', 'analysis.saved_route_intents.list.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Authenticated Premium owner; immutable IF or explicit Saved intent; no generated observation facts'),
    ApiContractEntry('GET', '/analysis/saved-route-intents/{artifact_id}', 'analysis.saved_route_intents.read.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Authenticated Premium owner; immutable IF or explicit Saved intent; no generated observation facts'),
    ApiContractEntry('DELETE', '/analysis/saved-route-intents/{artifact_id}', 'analysis.saved_route_intents.delete.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Authenticated Premium owner; immutable IF or explicit Saved intent; no generated observation facts'),
    ApiContractEntry('GET', '/analysis/home-summary', 'analysis.home_summary.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('GET', '/analysis/kokoro-weather', 'analysis.kokoro_weather.live.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Owner-only input aggregation; JST today/week/month with existing history retention. Optional include_records adds dated emotion selections and recorded strengths and supports a selected range of at most 31 days. Optional revisions_only returns current period digests for unread badges.'),
    ApiContractEntry('POST', '/analysis/reports/ensure', 'analysis.reports.ensure.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Analysis core reportValidity meta is additive under content_json.reportValidity; no diagnosis or overclaim output'),
    ApiContractEntry('GET', '/analysis/reports/ready', 'analysis.reports.ready.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Read-side contract may include additive content_json.reportValidity meta'),
    ApiContractEntry('GET', '/analysis/reports/{report_id}', 'analysis.reports.detail.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Detail may include additive content_json.reportValidity meta'),
    ApiContractEntry('GET', '/analysis/reports/{report_id}/weekly-days', 'analysis.report.weekly_days.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('GET', '/report-reads/analysis-unread-status', 'report_reads.analysis_unread.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('POST', '/self-structure/map-corrections', 'self_structure.map_corrections.create.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Authenticated owner exact map target and separate person explanation; immutable source, next current-map refresh'),
    ApiContractEntry('GET', '/self-structure/map-corrections', 'self_structure.map_corrections.read.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Authenticated owner exact map target and separate person explanation; immutable source, next current-map refresh'),
    ApiContractEntry('GET', '/self-structure/latest/status', 'self_structure.latest.status.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('GET', '/self-structure/latest', 'self_structure.latest.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Latest self-structure meta may include additive reportValidity and content_json.watashiMap'),
    ApiContractEntry('POST', '/self-structure/monthly/ensure', 'self_structure.monthly.ensure.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Self-structure reports attach additive content_json.reportValidity and content_json.watashiMap meta'),
    ApiContractEntry('GET', '/self-structure/reports/history', 'self_structure.reports.history.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('GET', '/self-structure/reports/{report_id}', 'self_structure.reports.detail.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Detail meta may include additive reportValidity and content_json.watashiMap'),
    ApiContractEntry('GET', '/connect/lookup', 'connect.lookup.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('POST', '/follow/request', 'follow.request.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('POST', '/follow/requests/{request_id}/accept', 'follow.requests.accept.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('POST', '/follow/requests/{request_id}/reject', 'follow.requests.reject.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('POST', '/follow/requests/{request_id}/cancel', 'follow.requests.cancel.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('POST', '/follow/remove', 'follow.remove.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('POST', '/follow/create', 'follow.create.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('POST', '/follow/delete', 'follow.delete.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('POST', '/follow/remove-follower', 'follow.remove_follower.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('GET', '/follow/stats', 'follow.stats.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('GET', '/follow/list', 'follow.list.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('GET', '/follow/followers/content-visibility', 'follow.followers.content_visibility.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Authenticated author settings for current followers'),
    ApiContractEntry('PATCH', '/follow/followers/{follower_user_id}/content-visibility', 'follow.followers.content_visibility.patch.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Authenticated author updates one or both independent sharing fields for a current follower'),
    ApiContractEntry('GET', '/follow/following/{owner_user_id}/content-reception', 'follow.following.content_reception.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Authenticated viewer reads their posting and emotion notification reception for a followed account'),
    ApiContractEntry('PATCH', '/follow/following/{owner_user_id}/content-reception', 'follow.following.content_reception.patch.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Authenticated viewer changes their own reception of posts or emotion notifications'),
    ApiContractEntry('GET', '/follow/requests/incoming', 'follow.requests.incoming.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('GET', '/follow/requests/outgoing', 'follow.requests.outgoing.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('POST', '/follow/request/cancel', 'follow.request.cancel.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('POST', '/follow/requests/approve', 'follow.requests.approve.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('POST', '/follow/requests/reject', 'follow.requests.reject.simple.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('POST', '/follow/requests/read', 'follow.requests.read.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('GET', '/public/profile/by-share-code', 'public.profile.by_share_code.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('GET', '/emotion/piece/quota', 'emotion.piece.quota.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('POST', '/emotion/piece/preview', 'emotion.piece.preview.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Emotion input -> Piece preview; piece_text is the current display answer while reflection_text remains compat; visibility/generation/transform/safety metadata is additive'),
    ApiContractEntry('POST', '/emotion/piece/publish', 'emotion.piece.publish.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Publishes an existing preview draft by status transition only; publish must not regenerate or alter piece_text'),
    ApiContractEntry('POST', '/emotion/piece/cancel', 'emotion.piece.cancel.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('GET', '/nexus/pieces', 'nexus.pieces.list.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('GET', '/nexus/pieces/unread-status', 'nexus.pieces.unread_status.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('PUT', '/nexus/pieces/{q_instance_id}/read', 'nexus.pieces.read.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Marks a currently visible post read without incrementing view metrics'),
    ApiContractEntry('GET', '/nexus/pieces/{q_instance_id}', 'nexus.pieces.detail.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('PUT', '/nexus/pieces/{q_instance_id}/resonance', 'nexus.pieces.resonance.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('DELETE', '/nexus/pieces/{q_instance_id}', 'nexus.pieces.delete.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Deletes only the viewer-owned Piece and related per-instance read/reaction state'),
    ApiContractEntry('GET', '/nexus/history/resonances', 'nexus.history.resonances.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('GET', '/nexus/recommend/users', 'nexus.recommend.users.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('GET', '/nexus/emotion-log', 'nexus.emotion_log.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Nexus Home-side EmotionLog preview proxy'),
    ApiContractEntry('GET', '/nexus/emotion-ranking', 'nexus.emotion_ranking.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, deprecated=True, notes='Permanently retired; static 410 only'),
    ApiContractEntry('GET', '/piece/library', 'piece.library.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('GET', '/piece/unread', 'piece.unread.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('GET', '/piece/unread-status', 'piece.unread_status.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('GET', '/piece/detail', 'piece.detail.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('POST', '/piece/view', 'piece.view.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('POST', '/piece/resonance', 'piece.resonance.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('GET', '/piece/resonances/pieces', 'piece.resonances.pieces.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('POST', '/piece/resonances/submit', 'piece.resonances.submit.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('POST', '/piece/resonances/delete', 'piece.resonances.delete.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('GET', '/piece/resonances/history', 'piece.resonances.history.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('GET', '/ranking/piece_resonances', 'ranking.piece_resonances.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, deprecated=True, notes='Retired compatibility route'),
    ApiContractEntry('GET', '/ranking/piece_views', 'ranking.piece_views.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, deprecated=True, notes='Retired compatibility route'),
    ApiContractEntry('GET', '/subscription/me', 'subscription.me.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY),
    ApiContractEntry('GET', '/subscription/test-checkout', 'subscription.test-checkout.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Owner-bound Plus store test checkout availability'),
    ApiContractEntry('POST', '/subscription/downgrade-to-free', 'subscription.downgrade-to-free.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Owner-only release of an app-managed tier to Free'),
    ApiContractEntry('POST', '/subscription/update', 'subscription.update.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Client purchase sync / tier refresh'),
)


_CONTRACTS_BY_ROUTE: Dict[Tuple[str, str], ApiContractEntry] = {
    (entry.method.upper(), entry.path): entry for entry in PUBLIC_API_CONTRACTS
}


# Selected only by the explicit, non-deployed shared-app preview candidate.
# The default public registry and policy version remain the legacy contract.
_PREVIEW_CANDIDATE_CONTRACTS = (
    ApiContractEntry('POST', '/emotion/piece/save', 'emotion.piece.save.v2', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Private atomic save and same-key replay; callers can opt in to image-only quota consumption'),
    ApiContractEntry('GET', '/emotion/piece/quota', 'emotion.piece.quota.v2', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Authenticated JST-month usage; X-Piece-Image-Quota: 1 reports Plus as unlimited, 2 reports all plans as unlimited'),
    ApiContractEntry('DELETE', '/emotion/piece/{piece_id}', 'emotion.piece.delete.v2', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Isolated candidate: owner/version/key-bound atomic purge; independent delete readiness with owner-read dependency; same-key receipt replay and no quota refund'),
    ApiContractEntry('GET', '/emotion/piece/history', 'emotion.piece.history.v2', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Isolated candidate: authenticated owner saved history; independent of preview generation; no source reread or writes'),
    ApiContractEntry('GET', '/emotion/piece/{piece_id}/export', 'emotion.piece.export.v2', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Authenticated current export permission and exact saved artifact; local native export; no generation, quota consumption or writes'),
    ApiContractEntry('POST', '/emotion/piece/{piece_id}/export-receipt', 'emotion.piece.export_receipt.v1', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Authenticated, body-free evidence for a locally rendered PNG; no OS delivery outcome or asset storage'),
    ApiContractEntry('POST', '/emotion/piece/{piece_id}/image-use', 'emotion.piece.image_use.v2', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Authenticated owner and saved-version confirmation; one quota receipt per Piece'),
    ApiContractEntry('PATCH', '/emotion/piece/{piece_id}/visibility', 'emotion.piece.visibility.v2', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Authenticated owner/version-bound publication or withdrawal of a saved Piece; followers can read the published body in the opt-in Nexus feed'),
    ApiContractEntry('GET', '/emotion/piece/{piece_id}', 'emotion.piece.detail.v2', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Isolated candidate: exact owner saved artifact and renderer; no regeneration, current-tier gate or writes'),
    ApiContractEntry('DELETE', '/emotion/piece/preview/{preview_id}', 'emotion.piece.preview.cancel.v2', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Isolated candidate: owner/revision-bound terminal cancellation; explicit same-ID/revision replay, no quota or generation'),
    ApiContractEntry('POST', '/emotion/piece/preview', 'emotion.piece.preview.v2', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Isolated candidate: piece.api.v2 saved-source request and Idempotency-Key; no raw-input compatibility'),
    ApiContractEntry('PATCH', '/emotion/piece/preview/{preview_id}', 'emotion.piece.preview.visual.v2', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Isolated candidate: existing visual-only revision update; no Idempotency-Key or body regeneration; original POST/key recovers current revision'),
    ApiContractEntry('GET', '/emotion/piece/source-ref/{saved_input_id}', 'emotion.piece.source_ref.v2', OWNER_PUBLIC_API, REQUEST_POLICY_ADDITIVE_ONLY, RESPONSE_POLICY_ADDITIVE_ONLY, notes='Isolated candidate: exact seven saved-source references; optional exact supplemental_answer_identity query selects an eligible additive answer; authenticated explicit read; no generation'),
)
_PREVIEW_CANDIDATE_REPLACED_KEYS = {
    ('POST', '/emotion/piece/preview'), ('POST', '/emotion/reflection/preview'),
    ('GET', '/emotion/piece/quota'), ('GET', '/emotion/reflection/quota'),
    # Legacy draft writes are absent, not aliases into the v2 lifecycle.
    ('POST', '/emotion/piece/publish'), ('POST', '/emotion/piece/cancel'),
    ('POST', '/emotion/reflection/publish'), ('POST', '/emotion/reflection/cancel'),
}
_PREVIEW_CANDIDATE_REGISTRY = tuple(
    entry for entry in PUBLIC_API_CONTRACTS
    if (entry.method, entry.path) not in _PREVIEW_CANDIDATE_REPLACED_KEYS
) + _PREVIEW_CANDIDATE_CONTRACTS
_PREVIEW_CANDIDATE_BY_ROUTE = {
    (entry.method, entry.path): entry for entry in _PREVIEW_CANDIDATE_REGISTRY
}


def iter_public_api_contracts(*, piece_preview: bool = False) -> Tuple[ApiContractEntry, ...]:
    return _PREVIEW_CANDIDATE_REGISTRY if piece_preview is True else PUBLIC_API_CONTRACTS


def get_contract_entry(*, method: str, path: str,
                       piece_preview: bool = False) -> Optional[ApiContractEntry]:
    registry = _PREVIEW_CANDIDATE_BY_ROUTE if piece_preview is True else _CONTRACTS_BY_ROUTE
    return registry.get((str(method or "").upper(), str(path or "")))


def _request_route_path(request: Request) -> Optional[str]:
    route = request.scope.get("route")
    if route is None:
        return None
    for attr in ("path", "path_format"):
        value = getattr(route, attr, None)
        if isinstance(value, str) and value:
            return value
    return None


def find_contract_entry_for_request(request: Request, *,
                                    piece_preview: bool = False) -> Optional[ApiContractEntry]:
    return get_contract_entry(method=request.method, path=_request_route_path(request) or "",
                              piece_preview=piece_preview)


def contract_route_keys() -> Tuple[Tuple[str, str], ...]:
    return tuple(_CONTRACTS_BY_ROUTE.keys())


def contract_ids() -> Tuple[str, ...]:
    return tuple(entry.contract_id for entry in PUBLIC_API_CONTRACTS)
