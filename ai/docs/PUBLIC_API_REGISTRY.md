# Cocolon Public API Registry

Policy version: `2026-04-20.myprofile-lookup.v1`

This registry is generated from `api_contract_registry.py` and is the canonical public-route reference.
Deprecated rows remain listed until their compatibility window is closed.

| Method | Path | Contract ID | Deprecated | Replacement | Notes |
|---|---|---|---|---|---|
| GET | `/emlis/threads/by-input/{emotion_id}` | `emlis.thread.read.v1` | `false` |  | Q4 mode-gated reader; authenticated owner, persisted snapshots, no generation; additive can_write |
| POST | `/emlis/threads/{thread_id}/answers` | `emlis.thread.answer.v1` | `false` |  | Q4 admitted writes only; one answer per issued question, meaning before body |
| POST | `/emlis/threads/{thread_id}/actions` | `emlis.thread.action.v1` | `false` |  | Q4 admitted writes only; skip/stop or confirmed transient failure retry; Q3 explicit continuation within server budget |
| POST | `/emlis/threads/{thread_id}/frames` | `emlis.thread.frame_feedback.v1` | `false` |  | Q4 admitted writes only; owned tentative frame confirmation, rejection or correction; no question budget |
| POST | `/emlis/threads/{thread_id}/corrections` | `emlis.thread.interpretation_correction.v1` | `false` |  | Plus/Premium only. An exact displayed excerpt and the owner's explanation. With `eius: true` the private reread is independent of Piece and ordinary question limits |
| GET | `/emlis/map-updates` | `emlis.map_updates.list.v1` | `false` |  | Owner's eligible notes on map paragraphs, items and links, including paused notes. Optional cursor |
| POST | `/emlis/map-updates/{entry_id}` | `emlis.map_updates.change.v1` | `false` |  | Edit, delete, pause or resume one map note at the expected revision |
| GET | `/emlis/interpretation-updates` | `emlis.interpretation_updates.list.v1` | `false` |  | Paginated private rereads. Optional thread_id and cursor |
| POST | `/emlis/interpretation-updates/{entry_id}` | `emlis.interpretation_updates.change.v1` | `false` |  | Edit, delete, pause or resume at the expected revision |
| GET | `/app/bootstrap` | `app.bootstrap.v1` | `false` |  | Runtime guardrail / maintenance switch |
| GET | `/app/startup` | `app.startup.v1` | `false` |  | Auth-required startup bundle for unread / popup / lightweight prefetch only; Home hydration moved to /home/state |
| GET | `/home/state` | `home.state.v1` | `false` |  | Auth-required Home hydration bundle. DeepInsight state is read through its own route. |
| POST | `/ops/client-events` | `ops.client_events.write.v1` | `false` |  | Best-effort RN client observability event ingest; no product state mutation |
| POST | `/emotion/submit` | `emotion.submit.v1` | `false` |  | Legacy payloads remain accepted. Optional receive_emlis_questions is a strict boolean, default true; captured with this input and used for new Q3 question delivery only, independent of notifications/history access. Existing thread choices remain fixed. input_feedback.comment_text and public response keys stay stable; the private saved choice is not a response/source field. |
| GET | `/emotion/reflection/quota` | `emotion.reflection.quota.v1` | `true` | /emotion/piece/quota | Current-month publish quota / capability probe for Home reflection flow |
| POST | `/emotion/reflection/preview` | `emotion.reflection.preview.v1` | `true` | /emotion/piece/preview | Preview-only reflection generation; does not canonical-save Home input |
| POST | `/emotion/reflection/publish` | `emotion.reflection.publish.v1` | `true` | /emotion/piece/publish | Publishes a preview draft and reuses Home write fan-out / cache invalidation |
| POST | `/emotion/reflection/cancel` | `emotion.reflection.cancel.v1` | `true` | /emotion/piece/cancel | Cancels a preview draft without mutating canonical Home input state |
| GET | `/input/summary` | `input.summary.v1` | `false` |  |  |
| GET | `/account/profile/me` | `account.profile.me.read.v1` | `false` |  |  |
| GET | `/account/display-name/availability` | `account.display_name.availability.v1` | `false` |  | Self-edit display name preflight availability check |
| PATCH | `/account/profile/me` | `account.profile.me.patch.v1` | `false` |  |  |
| POST | `/account/delete` | `account.delete.v1` | `false` |  | Delete lifecycle is server-owned |
| GET | `/account/profile` | `account.profile.read.v1` | `false` |  |  |
| GET | `/account/id-search` | `account.id_search.read.v1` | `false` |  | Signed-in exact Share ID lookup returning account ID and display name |
| POST | `/moderation/reports` | `moderation.reports.create.v1` | `false` |  |  |
| GET | `/moderation/blocks` | `moderation.blocks.list.v1` | `false` |  |  |
| PUT | `/moderation/blocks/{user_id}` | `moderation.blocks.put.v1` | `false` |  |  |
| DELETE | `/moderation/blocks/{user_id}` | `moderation.blocks.delete.v1` | `false` |  |  |
| GET | `/account/visibility/me` | `account.visibility.me.read.v1` | `false` |  |  |
| PATCH | `/account/visibility/me` | `account.visibility.me.patch.v1` | `false` |  |  |
| GET | `/account/status` | `account.status.read.v1` | `false` |  |  |
| GET | `/account/profile-create` | `account.profile_create.read.v1` | `true` |  | Retired compatibility route (HTTP 410). |
| GET | `/friends/feed` | `friends.feed.read.v1` | `true` | /emotion-log/feed |  |
| GET | `/friends/manage` | `friends.manage.read.v1` | `true` |  | Retired compatibility route |
| GET | `/friends/unread-status` | `friends.unread.status.v1` | `true` | /emotion-log/unread-status |  |
| POST | `/friends/unread/read-feed` | `friends.unread.read_feed.v1` | `true` | /emotion-log/unread/read-feed |  |
| POST | `/friends/unread/read-requests` | `friends.unread.read_requests.v1` | `true` | /follow/requests/read |  |
| GET | `/emotion-log/feed` | `emotion_log.feed.read.v1` | `false` |  | Current EmotionLog feed replacement for legacy /friends/feed |
| GET | `/emotion-log/unread-status` | `emotion_log.unread.status.v1` | `false` |  | Current feed and follow request heads with their unread flags and read cursors |
| POST | `/emotion-log/unread/read-feed` | `emotion_log.unread.read_feed.v1` | `false` |  | Advances the read cursor to a displayed timestamp no later than the newest currently visible notification |
| GET | `/report-reads/status` | `report_reads.status.v1` | `false` |  |  |
| POST | `/report-reads/mark` | `report_reads.mark.v1` | `false` |  |  |
| GET | `/report-reads/myweb-unread-status` | `report_reads.myweb_unread.v1` | `true` | /report-reads/analysis-unread-status | Unread badge tracks publish-governed MyWeb artifacts only |
| GET | `/myweb/home-summary` | `myweb.home_summary.v1` | `true` | /analysis/home-summary |  |
| GET | `/myweb/reports/{report_id}/weekly-days` | `myweb.report.weekly_days.v1` | `true` | /analysis/reports/{report_id}/weekly-days | Detail is readable only for publish-governed weekly reports |
| GET | `/myprofile/reports/history` | `myprofile.reports.history.v1` | `true` | /self-structure/reports/history | History excludes non-publishable self-structure rows |
| GET | `/myprofile/latest/status` | `myprofile.latest.status.v1` | `true` | /self-structure/latest/status | Lightweight latest self-structure version probe for in-app banner polling |
| GET | `/myprofile/reports/{report_id}` | `myprofile.reports.detail.v1` | `true` | /self-structure/reports/{report_id} | Detail is readable only for publishable self-structure rows |
| DELETE | `/emotion/history/{emotion_id}` | `emotion.history.delete.v1` | `false` |  |  |
| GET | `/myprofile/follow-list` | `myprofile.follow_list.v1` | `true` | /follow/list |  |
| GET | `/myprofile/lookup` | `myprofile.lookup.v1` | `true` | /connect/lookup | Exact-match Connect ID lookup for in-app search/follow only; no display_name or Share ID fallback |
| GET | `/mymodel/qna/detail` | `mymodel.qna.detail.v1` | `true` | /piece/detail |  |
| GET | `/mymodel/qna/echoes/history` | `mymodel.qna.echoes.history.v1` | `true` | /piece/resonances/history |  |
| GET | `/mymodel/qna/discoveries/history` | `mymodel.qna.discoveries.history.v1` | `true` |  | Retired compatibility route |
| POST | `/activity/login` | `activity.login.v1` | `false` |  | Client login heartbeat / streak touch |
| GET | `/deep-insight` | `deep_insight.state.v1` | `false` |  | Owner-only pending questions, recent history, next theme availability and theme reminder preference |
| PATCH | `/deep-insight/theme-notification` | `deep_insight.theme_notification.update.v1` | `false` |  | Opt in or out of the owner’s theme availability reminder |
| POST | `/deep-insight/questions` | `deep_insight.questions.issue.v1` | `false` |  | Grounded issuance within the owner’s rolling theme allowance or separate JST records allowance |
| GET | `/deep-insight/questions/{question_id}` | `deep_insight.questions.read.v1` | `false` |  | Read one issued question by ID for its authenticated owner, including outside recent history |
| POST | `/deep-insight/answers` | `deep_insight.answers.submit.v1` | `false` |  | Owner-only answer to an issued question. Supply expected_answer_revision to revise a saved answer and reserve a current map refresh |
| GET | `/notices/current` | `notice.current.v1` | `false` |  |  |
| GET | `/notices/history` | `notice.history.list.v1` | `false` |  |  |
| POST | `/notices/read` | `notice.read.mark.v1` | `false` |  |  |
| POST | `/notices/popup-seen` | `notice.popup_seen.mark.v1` | `false` |  |  |
| GET | `/report-distribution/settings` | `report_distribution.settings.read.v1` | `false` |  | Bundled MyWeb/MyProfile distribution push settings |
| PATCH | `/report-distribution/settings` | `report_distribution.settings.patch.v1` | `false` |  | Bundled MyWeb/MyProfile distribution push settings |
| GET | `/emotion/history/search` | `emotion.history.search.read.v1` | `false` |  |  |
| POST | `/emotion/history/search` | `emotion.history.search.query.v1` | `false` |  |  |
| POST | `/emotion/secret` | `emotion.secret.update.v1` | `true` |  | Retired compatibility route (HTTP 410). |
| POST | `/friends/request` | `friends.request.v1` | `true` | /follow/request |  |
| POST | `/friends/requests/{request_id}/accept` | `friends.requests.accept.v1` | `true` | /follow/requests/{request_id}/accept |  |
| POST | `/friends/requests/{request_id}/reject` | `friends.requests.reject.v1` | `true` | /follow/requests/{request_id}/reject |  |
| POST | `/friends/requests/{request_id}/cancel` | `friends.requests.cancel.v1` | `true` | /follow/requests/{request_id}/cancel |  |
| POST | `/friends/remove` | `friends.remove.v1` | `true` | /follow/remove |  |
| GET | `/friends/notification-settings` | `friends.notification_settings.read.v1` | `true` | /emotion-notifications/settings |  |
| POST | `/friends/notification-settings/{friend_user_id}` | `friends.notification_settings.update.v1` | `true` | /emotion-notifications/settings/{friend_user_id} |  |
| GET | `/emotion-notifications/settings` | `emotion_notifications.settings.read.v1` | `false` |  | Current EmotionNotification settings read surface |
| POST | `/emotion-notifications/settings/{friend_user_id}` | `emotion_notifications.settings.update.v1` | `false` |  | Current EmotionNotification settings update surface |
| GET | `/global_summary` | `global_summary.read.v1` | `false` |  | Daily app-wide aggregate counters; current JST day prefers synchronous refresh, historical days prefer READY artifacts, legacy table/RPC fallback retained |
| GET | `/profile-create/questions` | `profile.create.questions.v1` | `true` |  | Retired compatibility route (HTTP 410). |
| POST | `/profile-create/answers` | `profile.create.answers.v1` | `true` |  | Retired compatibility route (HTTP 410). |
| POST | `/mymodel/infer` | `mymodel.infer.v1` | `false` |  |  |
| GET | `/mymodel/qna/discoveries/reflections` | `mymodel.qna.discoveries.reflections.v1` | `true` |  | Retired compatibility route |
| GET | `/mymodel/qna/echoes/reflections` | `mymodel.qna.echoes.reflections.v1` | `true` | /piece/resonances/pieces | Legacy Piece compat route |
| GET | `/mymodel/qna/list` | `mymodel.qna.list.v1` | `true` | /piece/library | Legacy Piece compat route |
| GET | `/mymodel/qna/unread` | `mymodel.qna.unread.v1` | `true` | /piece/unread | Legacy Piece compat route |
| GET | `/mymodel/qna/unread-status` | `mymodel.qna.unread_status.v1` | `true` | /piece/unread-status | MyModel Home reflections unread aggregated across self + followed owners |
| POST | `/mymodel/qna/view` | `mymodel.qna.view.v1` | `true` | /piece/view | Legacy Piece compat route |
| POST | `/mymodel/qna/resonance` | `mymodel.qna.resonance.v1` | `true` | /piece/resonance | Legacy Piece compat route |
| POST | `/mymodel/qna/echoes/submit` | `mymodel.qna.echoes.submit.v1` | `true` | /piece/resonances/submit | Legacy Piece compat route |
| POST | `/mymodel/qna/echoes/delete` | `mymodel.qna.echoes.delete.v1` | `true` | /piece/resonances/delete | Legacy Piece compat route |
| POST | `/mymodel/qna/discoveries/submit` | `mymodel.qna.discoveries.submit.v1` | `true` |  | Retired compatibility route |
| POST | `/mymodel/qna/discoveries/delete` | `mymodel.qna.discoveries.delete.v1` | `true` |  | Retired compatibility route |
| GET | `/mymodel/recommend/users` | `mymodel.recommend.users.v1` | `true` | /nexus/recommend/users |  |
| POST | `/myprofile/follow` | `myprofile.follow.v1` | `true` | /follow/create |  |
| GET | `/myprofile/follow-requests/incoming` | `myprofile.follow_requests.incoming.v1` | `true` | /follow/requests/incoming |  |
| GET | `/myprofile/follow-requests/outgoing` | `myprofile.follow_requests.outgoing.v1` | `true` | /follow/requests/outgoing |  |
| POST | `/myprofile/follow-request/cancel` | `myprofile.follow_request.cancel.v1` | `true` | /follow/request/cancel |  |
| POST | `/myprofile/follow-requests/approve` | `myprofile.follow_requests.approve.v1` | `true` | /follow/requests/approve |  |
| POST | `/myprofile/follow-requests/reject` | `myprofile.follow_requests.reject.v1` | `true` | /follow/requests/reject |  |
| GET | `/myprofile/follow-stats` | `myprofile.follow_stats.v1` | `true` | /follow/stats |  |
| POST | `/myprofile/unfollow` | `myprofile.unfollow.v1` | `true` | /follow/delete |  |
| POST | `/myprofile/remove-follower` | `myprofile.remove_follower.v1` | `true` | /follow/remove-follower |  |
| POST | `/myprofile/monthly/ensure` | `myprofile.monthly.ensure.v1` | `true` | /self-structure/monthly/ensure | On-demand self-structure generation trigger |
| GET | `/myweb/reports/ready` | `myweb.reports.ready.v1` | `true` | /analysis/reports/ready | Shared publish governance + tier retention window |
| POST | `/myweb/reports/ensure` | `myweb.reports.ensure.v1` | `true` | /analysis/reports/ensure | On-demand MyWeb report generation trigger |
| GET | `/ranking/emotions` | `ranking.emotions.v1` | `false` |  |  |
| GET | `/ranking/emotions/self` | `ranking.emotions.self.v1` | `false` |  |  |
| GET | `/ranking/input_count` | `ranking.input_count.v1` | `true` |  | Retired compatibility route |
| GET | `/ranking/input_length` | `ranking.input_length.v1` | `true` |  | Retired compatibility route |
| GET | `/ranking/login_streak` | `ranking.login_streak.v1` | `true` |  | Retired compatibility route |
| GET | `/ranking/mymodel_used` | `ranking.mymodel_used.v1` | `true` |  | Retired compatibility route |
| GET | `/ranking/mymodel_questions` | `ranking.mymodel_questions.v1` | `true` |  | Retired compatibility route |
| GET | `/ranking/mymodel_resonances` | `ranking.mymodel_resonances.v1` | `true` |  | Retired compatibility route |
| GET | `/ranking/mymodel_discoveries` | `ranking.mymodel_discoveries.v1` | `true` |  | Retired compatibility route |
| GET | `/subscription/bootstrap` | `subscription.bootstrap.v1` | `false` |  | Runtime subscription sales / plan config; plans may include additive emlis_ai metadata and marketing lines |
| POST | `/analysis/if-route/scenario-sets` | `analysis.if_route.scenario_sets.create.v1` | `false` |  | Authenticated Premium owner; immutable IF or explicit Saved intent; no generated observation facts |
| GET | `/analysis/if-route/scenario-sets` | `analysis.if_route.scenario_sets.list.v1` | `false` |  | Authenticated Premium owner; immutable IF or explicit Saved intent; no generated observation facts |
| GET | `/analysis/if-route/scenario-sets/{artifact_id}` | `analysis.if_route.scenario_sets.read.v1` | `false` |  | Authenticated Premium owner; immutable IF or explicit Saved intent; no generated observation facts |
| DELETE | `/analysis/if-route/scenario-sets/{artifact_id}` | `analysis.if_route.scenario_sets.delete.v1` | `false` |  | Authenticated Premium owner; immutable IF or explicit Saved intent; no generated observation facts |
| POST | `/analysis/saved-route-intents` | `analysis.saved_route_intents.create.v1` | `false` |  | Authenticated Premium owner; immutable IF or explicit Saved intent; no generated observation facts |
| GET | `/analysis/saved-route-intents` | `analysis.saved_route_intents.list.v1` | `false` |  | Authenticated Premium owner; immutable IF or explicit Saved intent; no generated observation facts |
| GET | `/analysis/saved-route-intents/{artifact_id}` | `analysis.saved_route_intents.read.v1` | `false` |  | Authenticated Premium owner; immutable IF or explicit Saved intent; no generated observation facts |
| DELETE | `/analysis/saved-route-intents/{artifact_id}` | `analysis.saved_route_intents.delete.v1` | `false` |  | Authenticated Premium owner; immutable IF or explicit Saved intent; no generated observation facts |
| POST | `/self-structure/map-corrections` | `self_structure.map_corrections.create.v1` | `false` |  | Authenticated owner exact map target and separate person explanation; immutable source, next current-map refresh |
| GET | `/self-structure/map-corrections` | `self_structure.map_corrections.read.v1` | `false` |  | Authenticated owner exact map target and separate person explanation; immutable source, next current-map refresh |
| GET | `/analysis/home-summary` | `analysis.home_summary.v1` | `false` |  |  |
| GET | `/analysis/kokoro-weather` | `analysis.kokoro_weather.live.v1` | `false` |  | Owner-only input aggregation; JST today/week/month, existing history retention, no generated report. Optional revisions_only returns current period digests for unread badges. |
| POST | `/analysis/reports/ensure` | `analysis.reports.ensure.v1` | `false` |  | Analysis core reportValidity meta is additive under content_json.reportValidity; no diagnosis or overclaim output |
| GET | `/analysis/reports/ready` | `analysis.reports.ready.v1` | `false` |  | Read-side contract may include additive content_json.reportValidity meta |
| GET | `/analysis/reports/{report_id}` | `analysis.reports.detail.v1` | `false` |  | Detail may include additive content_json.reportValidity meta |
| GET | `/analysis/reports/{report_id}/weekly-days` | `analysis.report.weekly_days.v1` | `false` |  |  |
| GET | `/report-reads/analysis-unread-status` | `report_reads.analysis_unread.v1` | `false` |  |  |
| GET | `/self-structure/latest/status` | `self_structure.latest.status.v1` | `false` |  |  |
| GET | `/self-structure/latest` | `self_structure.latest.v1` | `false` |  | Latest self-structure meta may include additive reportValidity |
| POST | `/self-structure/monthly/ensure` | `self_structure.monthly.ensure.v1` | `false` |  | Self-structure reports attach additive content_json.reportValidity meta |
| GET | `/self-structure/reports/history` | `self_structure.reports.history.v1` | `false` |  |  |
| GET | `/self-structure/reports/{report_id}` | `self_structure.reports.detail.v1` | `false` |  | Detail meta may include additive reportValidity |
| GET | `/connect/lookup` | `connect.lookup.v1` | `false` |  |  |
| POST | `/follow/request` | `follow.request.v1` | `false` |  |  |
| POST | `/follow/requests/{request_id}/accept` | `follow.requests.accept.v1` | `false` |  |  |
| POST | `/follow/requests/{request_id}/reject` | `follow.requests.reject.v1` | `false` |  |  |
| POST | `/follow/requests/{request_id}/cancel` | `follow.requests.cancel.v1` | `false` |  |  |
| POST | `/follow/remove` | `follow.remove.v1` | `false` |  |  |
| POST | `/follow/create` | `follow.create.v1` | `false` |  |  |
| POST | `/follow/delete` | `follow.delete.v1` | `false` |  |  |
| POST | `/follow/remove-follower` | `follow.remove_follower.v1` | `false` |  |  |
| GET | `/follow/stats` | `follow.stats.v1` | `false` |  |  |
| GET | `/follow/list` | `follow.list.v1` | `false` |  |  |
| GET | `/follow/followers/content-visibility` | `follow.followers.content_visibility.v1` | `false` |  | Authenticated author reads independent sharing choices for accepted followers. |
| PATCH | `/follow/followers/{follower_user_id}/content-visibility` | `follow.followers.content_visibility.patch.v1` | `false` |  | Authenticated author updates either sharing field for one accepted follower. |
| GET | `/follow/following/{owner_user_id}/content-reception` | `follow.following.content_reception.v1` | `false` |  | Authenticated viewer reads their own post and emotion notification settings for a followed account. |
| PATCH | `/follow/following/{owner_user_id}/content-reception` | `follow.following.content_reception.patch.v1` | `false` |  | Authenticated viewer updates their own post or emotion notification settings for a followed account. |
| GET | `/follow/requests/incoming` | `follow.requests.incoming.v1` | `false` |  |  |
| GET | `/follow/requests/outgoing` | `follow.requests.outgoing.v1` | `false` |  |  |
| POST | `/follow/request/cancel` | `follow.request.cancel.v1` | `false` |  |  |
| POST | `/follow/requests/approve` | `follow.requests.approve.v1` | `false` |  |  |
| POST | `/follow/requests/reject` | `follow.requests.reject.simple.v1` | `false` |  |  |
| POST | `/follow/requests/read` | `follow.requests.read.v1` | `false` |  |  |
| GET | `/public/profile/by-share-code` | `public.profile.by_share_code.v1` | `false` |  |  |
| GET | `/emotion/piece/quota` | `emotion.piece.quota.v1` | `false` |  |  |
| POST | `/emotion/piece/preview` | `emotion.piece.preview.v1` | `false` |  | Emotion input -> Piece preview; piece_text is the current display answer while reflection_text remains compat; visibility/generation/transform/safety metadata is additive |
| POST | `/emotion/piece/publish` | `emotion.piece.publish.v1` | `false` |  | Publishes an existing preview draft by status transition only; publish must not regenerate or alter piece_text |
| POST | `/emotion/piece/cancel` | `emotion.piece.cancel.v1` | `false` |  |  |
| GET | `/nexus/pieces` | `nexus.pieces.list.v1` | `false` |  |  |
| GET | `/nexus/pieces/unread-status` | `nexus.pieces.unread_status.v1` | `false` |  |  |
| PUT | `/nexus/pieces/{q_instance_id}/read` | `nexus.pieces.read.v1` | `false` |  | Marks a currently visible post read without incrementing view metrics |
| GET | `/nexus/pieces/{q_instance_id}` | `nexus.pieces.detail.v1` | `false` |  |  |
| PUT | `/nexus/pieces/{q_instance_id}/resonance` | `nexus.pieces.resonance.v1` | `false` |  | Sets the authenticated follower's desired Piece v2 resonance state (`resonated`) and returns the current count. |
| DELETE | `/nexus/pieces/{q_instance_id}` | `nexus.pieces.delete.v1` | `false` |  | Deletes only the viewer-owned Piece and related per-instance read/reaction state |
| GET | `/nexus/history/resonances` | `nexus.history.resonances.v1` | `false` |  |  |
| GET | `/nexus/recommend/users` | `nexus.recommend.users.v1` | `false` |  |  |
| GET | `/nexus/emotion-log` | `nexus.emotion_log.v1` | `false` |  | Nexus Home-side EmotionLog preview proxy |
| GET | `/nexus/emotion-ranking` | `nexus.emotion_ranking.v1` | `false` |  | Nexus Home-side emotion ranking preview proxy |
| GET | `/piece/library` | `piece.library.v1` | `false` |  |  |
| GET | `/piece/unread` | `piece.unread.v1` | `false` |  |  |
| GET | `/piece/unread-status` | `piece.unread_status.v1` | `false` |  |  |
| GET | `/piece/detail` | `piece.detail.v1` | `false` |  |  |
| POST | `/piece/view` | `piece.view.v1` | `false` |  |  |
| POST | `/piece/resonance` | `piece.resonance.v1` | `false` |  |  |
| GET | `/piece/resonances/pieces` | `piece.resonances.pieces.v1` | `false` |  |  |
| POST | `/piece/resonances/submit` | `piece.resonances.submit.v1` | `false` |  |  |
| POST | `/piece/resonances/delete` | `piece.resonances.delete.v1` | `false` |  |  |
| GET | `/piece/resonances/history` | `piece.resonances.history.v1` | `false` |  |  |
| GET | `/ranking/piece_resonances` | `ranking.piece_resonances.v1` | `true` |  | Retired compatibility route |
| GET | `/ranking/piece_views` | `ranking.piece_views.v1` | `true` |  | Retired compatibility route |
| GET | `/subscription/me` | `subscription.me.v1` | `false` |  |  |
| GET | `/subscription/test-checkout` | `subscription.test-checkout.v1` | `false` |  | Owner-bound Plus store test checkout availability |
| POST | `/subscription/downgrade-to-free` | `subscription.downgrade-to-free.v1` | `false` |  | Owner-only release of an app-managed tier to Free |
| POST | `/subscription/update` | `subscription.update.v1` | `false` |  | Client purchase sync / tier refresh |

## Follower-specific sharing

Deploy the follower-visibility SQL before the API and worker. Current approved
relationships are required for both kinds of sharing. Missing choices allow
both kinds, and explicit choices survive an unfollow. Piece and emotion reads,
queued delivery, and the withdrawal of access use stored choices even when
management is disabled. `FOLLOWER_SHARING_ENABLED=true` exposes the management
routes and bootstrap capability and retires the legacy account-visibility PATCH
with 410. The existing account setting GET preserves its stored values.

## Shared Piece v2 composition

`app.create_application(piece_preview_configuration=...)` can explicitly compose
the existing preview factory into the shared API. The dictionary is passed to
`create_piece_preview_application`; it is application-owned configuration. Enabled
preview still requires the existing requested/ready checks and valid
TTL/renderer configuration. Test values are not deployment settings.

The module-level `app` and `create_application()` retain the legacy composition
and the default registry above. The existing explicit shared composition can
activate Piece publication with both `PIECE_V2_PUBLICATION_ENABLED=true` and
`PIECE_V2_PUBLICATION_READY=true`. Verify the publication migration and access
rules before marking this pair ready. Explicit factory settings take precedence.
The three publication flags are advertised by bootstrap/startup only to clients
sending `X-Piece-Publication: 1`. The five private Piece flags are independent. Input submission, bootstrap and other shared routes/middleware remain
on the same application. In the explicit candidate, only one owner is registered
for each preview/source-ref route, and the contract middleware uses a registry
captured for that application:

| Method | Candidate path | Contract ID | Difference from the default |
| --- | --- | --- | --- |
| POST | `/emotion/piece/preview` | `emotion.piece.preview.v2` | Existing `piece.api.v2` saved-source request, Idempotency-Key and response; no raw-input fallback |
| GET | `/emotion/piece/source-ref/{saved_input_id}` | `emotion.piece.source_ref.v2` | Authenticated seven-field saved-source reference; optional exact `supplemental_answer_identity` canonical UUID query explicitly selects one eligible saved additive answer; no query retains the original-only read |
| POST | `/emotion/reflection/preview` | none | Not registered (404); its legacy DTO must not delegate to the v2 owner |
| PATCH | `/emotion/piece/{piece_id}/visibility` | `emotion.piece.visibility.v2` | Authenticated exact owner and saved row version with `X-Piece-Publication: 1`; public transitions require current non-Secret source and permission. Private transitions withdraw the post. |
| GET | `/nexus/pieces?include_piece_v2=true` | `nexus.pieces.list.v1` | Active publication read includes Piece v2 cards with the canonical body, date, author, and public Piece ID for the owner and approved followers. The legacy default feed is unchanged. |

Clients can send `include_piece_v2_resonance=true` together with
`include_piece_v2=true` on the Nexus feed to include Piece v2 resonance counts
and the viewer's current state. `GET /nexus/history/resonances?include_piece_v2=true`
includes the viewer's resonated Piece v2 posts that are still visible to them,
ordered with the existing history by resonance time. With `status_only=true`,
the route returns only the accessible rows' `q_instance_id` and `saved_at`
for the unopened tab's unread check.

The source-ref query accepts no answer text, owner, tier, stage or eligibility
flag. Duplicate and unknown query fields are rejected. Its seven-field response
does not include the private answer body or commitment; preview and save perform
their own current-source checks. Selecting a saved answer does not register or
activate this transport in another application.

2026-11-09 private Piece model integration: `PIECE_MODEL_SOURCE=shared_4b.v1`
selects the existing `EMLIS_NATURAL_REPLY_*` connection with a dedicated Piece
body-only prompt. Default/off retains the current finite author. Enabled
first creation acquires one unadopted receipt, then CMEE verifies complete
source/body preservation before B8, Safety and the existing preview write.
The initial model format is `short_essay` only; provider failure or an
unassessed body has no finite-author fallback. No public fields, schema
versions or DB columns are added. Stored preview/read, visual mutation and
save replay do not acquire or author text again. In-process overlapping
same-key calls share only the same request/source/runtime receipt until
issuance exits; SQL remains the persistence authority. Provider acquisition
is bounded at 240 seconds and the RN preview POST at 250 seconds; other
transports retain their deadlines and caller cancellation. Code integration
does not imply that this selector or deployment has been activated live.

The v2 contract ID identifies the candidate even while its feature flag is OFF;
changing runtime flags cannot relabel the owner as v1. The public policy version
and default registry remain unchanged. Other legacy Piece/Q&A routes remain in
this preparation, so this is **not PCE-6/PCE-7 M5 retirement or a production
cutover**. Admitting the deployment/runtime values, completing the legacy-route
transition, and real Auth/RN/device/image-save/share acceptance remain separate.

`test_b12_shared_preview_composition.py` verifies the shared submit → source-ref
→ explicit preview seam, per-application contracts, default preservation and
closed OFF/error behavior with synthetic IO. `test_b12_shared_preview_native.py`
reuses the guarded disposable PostgreSQL fixture for real CMEE/review/persistence
and replay. Neither test uses live credentials or user data; neither verifies
real Auth, server lifespan or a running environment.
