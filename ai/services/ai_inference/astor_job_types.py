"""Job names shared by the worker, queue and status command. No service startup."""

WEB_PUSH_JOB_TYPE = "send_web_push_v1"
PUSH_JOB_TYPES = ("send_fcm_push_v1", WEB_PUSH_JOB_TYPE)
RETIRED_EMOTION_REPORT_JOBS = ("generate_emotion_report_v2", "inspect_emotion_report_v1")
# Old names remain claimable only so a rolling upgrade can settle outstanding
# jobs. They must never be queued, reactivated or passed to a generator.
RETIRED_BACKGROUND_JOBS = frozenset({
    *RETIRED_EMOTION_REPORT_JOBS,
    "snapshot_generate_v1",
    "analyze_emotion_structure_standard_v1", "analyze_emotion_structure_deep_v1",
    "generate_premium_reflections_v1", "inspect_reflection_v1",
    "refresh_global_summary_v1", "inspect_global_summary_v1",
})
DEEP_INSIGHT_RECORD_ASSESSMENT_JOB = "deep_insight_records_assessment_v1"


# Always include the core job types required by the current pipeline even when
# ASTOR_WORKER_JOB_TYPES is left at an older value in the deployment.
REQUIRED_JOB_TYPES = [
    "myprofile_latest_refresh_v1",
    "snapshot_generate_v1",
    "analyze_emotion_structure_standard_v1",
    "analyze_emotion_structure_deep_v1",
    "analyze_self_structure_standard_v1",
    "analyze_self_structure_deep_v1",
    "generate_premium_reflections_v1",
    "inspect_reflection_v1",
    # Claim already queued report jobs so they can be settled without report writes.
    *RETIRED_EMOTION_REPORT_JOBS,
    "refresh_account_status_v1",
    "inspect_account_status_v1",
    "refresh_friend_feed_v1",
    "inspect_friend_feed_v1",
    "refresh_global_summary_v1",
    "inspect_global_summary_v1",
    *PUSH_JOB_TYPES,
    DEEP_INSIGHT_RECORD_ASSESSMENT_JOB,
]


JOB_TYPE_PROFILES = {
    "all": list(REQUIRED_JOB_TYPES),
    "core": [
        "myprofile_latest_refresh_v1",
        "snapshot_generate_v1",
        "refresh_account_status_v1",
        "refresh_friend_feed_v1",
        "refresh_global_summary_v1",
    ],
    "analysis": [
        "analyze_emotion_structure_standard_v1",
        "analyze_emotion_structure_deep_v1",
        "analyze_self_structure_standard_v1",
        "analyze_self_structure_deep_v1",
        "generate_emotion_report_v2",
        "generate_premium_reflections_v1",
        DEEP_INSIGHT_RECORD_ASSESSMENT_JOB,
    ],
    "inspect": [
        "inspect_reflection_v1",
        "inspect_emotion_report_v1",
        "inspect_account_status_v1",
        "inspect_friend_feed_v1",
        "inspect_global_summary_v1",
    ],
    "summary": [
        "refresh_account_status_v1",
        "inspect_account_status_v1",
        "refresh_friend_feed_v1",
        "inspect_friend_feed_v1",
        "refresh_global_summary_v1",
        "inspect_global_summary_v1",
    ],
    "notification": list(PUSH_JOB_TYPES),
}
