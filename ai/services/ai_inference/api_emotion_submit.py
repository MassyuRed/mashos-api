# -*- coding: utf-8 -*-
"""
Emotion Submit API for Cocolon
------------------------------
- POST /emotion/submit

役割:
- React Native アプリからの感情入力を受け取る
- Supabase Auth の JWT(Access Token) を検証して user_id を確定する
- Supabase の emotions テーブルに1件保存する
- （物理テーブルは legacy 名の friend_emotion_feed を維持しつつ）感情ログ通知を作成する

設計メモ:
- 認証:
    - Authorization: Bearer <access_token> を必須とする
    - access_token は Supabase Auth で発行された JWT を想定
    - 検証は Supabase Auth REST API `/auth/v1/user` を利用する
- Supabase 接続:
    - 以下の環境変数を利用する想定
        - SUPABASE_URL                例: https://xxxx.supabase.co
        - SUPABASE_SERVICE_ROLE_KEY   サービスロールキー
    - Insert 時は service_role で /rest/v1/emotions に書き込む
      （RLSをバイパスしつつ、明示的に user_id を保存する）
- 後方互換:
    - payload.user_id は旧クライアントとの互換用。保存先は認証した本人とする。
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import tempfile
import threading
from uuid import UUID
from dataclasses import asdict, dataclass
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

import httpx
from fastapi import FastAPI, Header, HTTPException, Request
from pydantic import BaseModel, Field, StrictBool
try:
    from pydantic import model_validator  # type: ignore
except ImportError:  # pragma: no cover
    model_validator = None  # type: ignore
try:
    from pydantic import root_validator  # type: ignore
except ImportError:  # pragma: no cover
    root_validator = None  # type: ignore

# NOTE:
# - Pydantic v2 では "alias" を指定したフィールドに対して、
#   リクエストJSON側がフィールド名（notify_friends）で送ってきた場合、
#   populate_by_name=True を設定しないと値が入らず default が使われる。
# - 本APIはクライアントが notify_friends / send_friend_notification の
#   どちらでも送れるよう後方互換を維持する。
try:
    from pydantic import ConfigDict  # pydantic v2
except ImportError:  # pragma: no cover
    ConfigDict = None  # type: ignore

from astor_core import AstorEngine, AstorRequest, AstorMode, AstorEmotionPayload
from astor_ranking_enqueue import enqueue_ranking_board_refresh
from astor_account_status_enqueue import enqueue_account_status_refresh
from astor_emotion_log_feed_enqueue import enqueue_emotion_log_feed_refresh_many
from astor_global_summary_enqueue import enqueue_global_summary_refresh
from astor_snapshot_enqueue import ASTOR_SELF_STRUCTURE_SNAPSHOT_DEBOUNCE_SECONDS

# Shared Supabase HTTP client (connection pooled)
from client_compat import extract_client_meta
from home_gateway.command_gateway import execute_home_command
from emlis_ai_public_feedback_meta import should_include_public_input_feedback

from supabase_client import (
    sb_auth_headers as _sb_auth_headers_shared,
    sb_get as _sb_get_shared,
    sb_post as _sb_post_shared,
    sb_post_rpc,
)
from supabase_auth_token_cache import resolve_user_id_verified_cached
from emotion_follower_visibility import permitted_emotion_recipients
from response_microcache import invalidate_prefix

logger = logging.getLogger("emotion_submit")

JST = timezone(timedelta(hours=9))

astor_engine = AstorEngine()

# ---------- 環境変数 ----------

SUPABASE_URL = os.getenv("SUPABASE_URL", "").rstrip("/")
SUPABASE_SERVICE_ROLE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "")
SELF_STRUCTURE_REPORTS_READ_TABLE = (
    os.getenv("COCOLON_SELF_STRUCTURE_REPORTS_READ_TABLE")
    or os.getenv("SELF_STRUCTURE_REPORTS_READ_TABLE")
    or os.getenv("COCOLON_MYPROFILE_REPORTS_READ_TABLE")
    or os.getenv("MYPROFILE_REPORTS_READ_TABLE")
    or "self_structure_reports"
).strip() or "self_structure_reports"
MYPROFILE_REPORTS_TABLE = (
    os.getenv("COCOLON_MYPROFILE_REPORTS_TABLE")
    or os.getenv("MYPROFILE_REPORTS_TABLE")
    or "myprofile_reports"
).strip() or "myprofile_reports"
FRIEND_EMOTION_FEED_TABLE = (
    os.getenv("COCOLON_FRIEND_EMOTION_FEED_TABLE")
    or os.getenv("FRIEND_EMOTION_FEED_TABLE")
    or "friend_emotion_feed"
).strip() or "friend_emotion_feed"
# Current bridge view is backend read-only. Emotion notification write paths stay
# on public.friend_notification_settings; this table is for SELECT-only filtering.
EMOTION_NOTIFICATION_SETTINGS_READ_TABLE = (
    os.getenv("COCOLON_EMOTION_NOTIFICATION_SETTINGS_READ_TABLE")
    or os.getenv("COCOLON_FRIEND_NOTIFICATION_SETTINGS_READ_TABLE")
    or "emotion_notification_settings"
).strip() or "emotion_notification_settings"


# ---------- Push Notifications (FCM) ----------
# Supports:
# - FCM HTTP v1 (recommended): Firebase service account JSON (Admin SDK)
# - (fallback) FCM Legacy HTTP API: Server key (FCM_SERVER_KEY)
#
# Enable/disable:
#   FCM_PUSH_ENABLED=true/false
#
# FCM HTTP v1 credentials (preferred):
#   - FCM_SERVICE_ACCOUNT_FILE=/path/to/serviceAccountKey.json
#     (or GOOGLE_APPLICATION_CREDENTIALS=/path/to/serviceAccountKey.json)
#   - or FCM_SERVICE_ACCOUNT_JSON_BASE64=<base64 of JSON>
#   - or FCM_SERVICE_ACCOUNT_JSON=<raw JSON string>
#
# Legacy fallback (may be unavailable on new Firebase projects):
#   - FCM_SERVER_KEY=AAAA... (Legacy server key)
def _env_truthy_early(name: str, default: str = "true") -> bool:
    value = os.getenv(name, default)
    return str(value).strip().lower() in ("1", "true", "yes", "y", "on")


FCM_PUSH_ENABLED = _env_truthy_early("FCM_PUSH_ENABLED", "true")
# Dedicated FCM queue:
# - true: enqueue send_fcm_push_v1 into astor_jobs and let notification workers send it.
# - false: keep direct best-effort send behavior.
# Default follows COCOLON_HIGH_LOAD_MODE so local/API-only runs keep the
# pre-queue direct-send behavior unless queue mode is explicitly enabled.
_COCOLON_HIGH_LOAD_MODE_FOR_PUSH = _env_truthy_early("COCOLON_HIGH_LOAD_MODE", "false")
FCM_PUSH_QUEUE_ENABLED = _env_truthy_early(
    "FCM_PUSH_QUEUE_ENABLED",
    "true" if _COCOLON_HIGH_LOAD_MODE_FOR_PUSH else "false",
)
FCM_PUSH_QUEUE_FALLBACK_DIRECT = _env_truthy_early("FCM_PUSH_QUEUE_FALLBACK_DIRECT", "false")

# v1 (Admin SDK) credentials
FCM_SERVICE_ACCOUNT_FILE = (os.getenv("FCM_SERVICE_ACCOUNT_FILE") or os.getenv("GOOGLE_APPLICATION_CREDENTIALS") or "").strip()
FCM_SERVICE_ACCOUNT_JSON_BASE64 = (os.getenv("FCM_SERVICE_ACCOUNT_JSON_BASE64") or "").strip()
FCM_SERVICE_ACCOUNT_JSON = (os.getenv("FCM_SERVICE_ACCOUNT_JSON") or "").strip()

# Legacy
FCM_SERVER_KEY = os.getenv("FCM_SERVER_KEY", "").strip()
FCM_API_URL = (
    (os.getenv("FCM_API_URL", "https://fcm.googleapis.com/fcm/send") or "").strip()
    or "https://fcm.googleapis.com/fcm/send"
)
try:
    FCM_TIMEOUT_SEC = float(os.getenv("FCM_TIMEOUT_SEC", "5.0"))
except ValueError:
    FCM_TIMEOUT_SEC = 5.0

# Firebase Admin init state (for v1)
_FCM_APP_INITIALIZED = False
_FCM_APP_INIT_LOCK = threading.Lock()
_FCM_SERVICE_ACCOUNT_TMPFILE: Optional[str] = None
_FCM_V1_APP_NAME = os.getenv("FCM_V1_APP_NAME", "cocolon_fcm_v1").strip() or "cocolon_fcm_v1"
_FCM_V1_APP: Optional[Any] = None  # firebase_admin.App



def _has_fcm_v1_credentials() -> bool:
    """FCM HTTP v1 の資格情報が設定されているかをざっくり判定する。"""
    if FCM_SERVICE_ACCOUNT_FILE and os.path.isfile(FCM_SERVICE_ACCOUNT_FILE):
        return True
    if FCM_SERVICE_ACCOUNT_JSON_BASE64:
        return True
    if FCM_SERVICE_ACCOUNT_JSON:
        return True
    return False


def _ensure_fcm_service_account_file() -> str:
    """サービスアカウントJSONをファイルパスとして確保する。

    優先順位:
      1) FCM_SERVICE_ACCOUNT_FILE / GOOGLE_APPLICATION_CREDENTIALS の実ファイル
      2) FCM_SERVICE_ACCOUNT_JSON_BASE64 / FCM_SERVICE_ACCOUNT_JSON を /tmp に書き出して利用
    """
    global _FCM_SERVICE_ACCOUNT_TMPFILE

    if FCM_SERVICE_ACCOUNT_FILE and os.path.isfile(FCM_SERVICE_ACCOUNT_FILE):
        return FCM_SERVICE_ACCOUNT_FILE

    if _FCM_SERVICE_ACCOUNT_TMPFILE and os.path.isfile(_FCM_SERVICE_ACCOUNT_TMPFILE):
        return _FCM_SERVICE_ACCOUNT_TMPFILE

    raw_json: Optional[str] = None
    if FCM_SERVICE_ACCOUNT_JSON_BASE64:
        try:
            raw_json = base64.b64decode(FCM_SERVICE_ACCOUNT_JSON_BASE64).decode("utf-8")
        except Exception as exc:
            logger.error("Failed to decode FCM_SERVICE_ACCOUNT_JSON_BASE64: %s", exc)
            raw_json = None
    elif FCM_SERVICE_ACCOUNT_JSON:
        raw_json = FCM_SERVICE_ACCOUNT_JSON

    if not raw_json:
        return ""

    try:
        info = json.loads(raw_json)
    except Exception as exc:
        logger.error("Invalid FCM service account JSON: %s", exc)
        return ""

    # NOTE: firebase_admin.credentials.Certificate() はファイルパスを最も確実に扱えるため、
    #       env に JSON 文字列で渡された場合は /tmp に書き出して利用する。
    try:
        fd, path = tempfile.mkstemp(prefix="firebase_service_account_", suffix=".json")
        os.close(fd)
        with open(path, "w", encoding="utf-8") as f:
            f.write(json.dumps(info))
        try:
            os.chmod(path, 0o600)
        except Exception:
            pass

        _FCM_SERVICE_ACCOUNT_TMPFILE = path
        return path
    except Exception as exc:
        logger.error("Failed to write service account JSON to tmp file: %s", exc)
        return ""


def _ensure_firebase_admin_initialized() -> bool:
    """Firebase Admin SDK を初期化する（FCM HTTP v1 用）。

    重要:
    - 既に default app がどこかで初期化されていても、それを信用しない。
      Render 環境では ADC(デフォルト認証) が使えず 401 になりやすいため、
      必ず service account credential で named app を用意して送信時にそれを使う。
    """
    global _FCM_APP_INITIALIZED, _FCM_V1_APP

    if _FCM_APP_INITIALIZED and _FCM_V1_APP is not None:
        return True

    with _FCM_APP_INIT_LOCK:
        if _FCM_APP_INITIALIZED and _FCM_V1_APP is not None:
            return True

        try:
            import firebase_admin
            from firebase_admin import credentials
        except Exception as exc:
            logger.error("firebase-admin is not available: %s", exc)
            return False

        # 既に named app があればそれを使う
        try:
            _FCM_V1_APP = firebase_admin.get_app(_FCM_V1_APP_NAME)
            _FCM_APP_INITIALIZED = True
            logger.info(
                "Firebase Admin SDK initialized for FCM push (v1) [patch_v4 name=%s existing].",
                _FCM_V1_APP_NAME,
            )
            return True
        except Exception:
            _FCM_V1_APP = None

        # credential を service account から必ず用意
        cred_path = _ensure_fcm_service_account_file()
        if not cred_path:
            # Render Secret Files の標準パスも念のため見る
            default_path = "/etc/secrets/firebase_service_account.json"
            if os.path.isfile(default_path):
                cred_path = default_path
            else:
                return False

        try:
            cred = credentials.Certificate(cred_path)
            _FCM_V1_APP = firebase_admin.initialize_app(cred, name=_FCM_V1_APP_NAME)
            _FCM_APP_INITIALIZED = True
            logger.info(
                "Firebase Admin SDK initialized for FCM push (v1) [patch_v4 name=%s].",
                _FCM_V1_APP_NAME,
            )
            return True
        except Exception as exc:
            logger.error("Failed to initialize Firebase Admin SDK: %s", exc)
            _FCM_V1_APP = None
            return False


# 強度ラベル（RN側の表示と合わせる）
STRENGTH_LABEL_JA: Dict[str, str] = {"weak": "弱", "medium": "中", "strong": "強"}
# 強度スコア（structure_engine/extract.py と同じ定義）
STRENGTH_SCORE: Dict[str, float] = {"weak": 1.0, "medium": 2.0, "strong": 3.0}

# InputScreen category options (memo入力時の領域分類)
EMOTION_INPUT_CATEGORY_OPTIONS: Tuple[str, ...] = (
    "生活",
    "仕事",
    "趣味",
    "人間関係",
    "恋愛",
    "健康",
    "学習",
    "価値観",
    "人生",
)

# 「自己理解」はプライベート用途：感情通知/感情ログ（legacy table: friend_emotion_feed）対象外
SELF_INSIGHT_EMOTION_TYPE = "自己理解"

def _ensure_supabase_config() -> None:
    """Supabase 接続情報が無い場合は 500 を返す。"""
    if not SUPABASE_URL or not SUPABASE_SERVICE_ROLE_KEY:
        logger.error("Supabase configuration missing: SUPABASE_URL or SUPABASE_SERVICE_ROLE_KEY is not set")
        raise HTTPException(status_code=500, detail="Supabase configuration is missing")


def _extract_bearer_token(authorization: Optional[str]) -> Optional[str]:
    """Authorization ヘッダから Bearer トークンを取り出す。"""
    if not authorization:
        return None
    parts = authorization.split()
    if len(parts) == 2 and parts[0].lower() == "bearer" and parts[1]:
        return parts[1]
    return None


async def _resolve_user_id_from_token(access_token: str) -> str:
    """
    Supabase Auth の `/auth/v1/user` を利用して JWT を検証しつつ user_id を取得する。
    - まず短TTLの verified token cache を確認し、ヒット時は Auth API を再度叩かない。
    - キャッシュ未ヒット時のみ `/auth/v1/user` へフォールバックする。
    """
    _ensure_supabase_config()

    try:
        cached_user_id = await resolve_user_id_verified_cached(access_token)
    except Exception:
        cached_user_id = None
    if cached_user_id:
        return str(cached_user_id)

    resp = await _sb_get_shared(
        "/auth/v1/user",
        headers=_sb_auth_headers_shared(access_token),
        timeout=5.0,
    )

    if resp.status_code != 200:
        logger.warning(
            "Supabase /auth/v1/user failed: status=%s body=%s",
            resp.status_code,
            resp.text[:2000],
        )
        raise HTTPException(status_code=401, detail="Invalid or expired access token")

    data = resp.json()
    user_id = data.get("id")
    if not user_id:
        logger.error("Supabase /auth/v1/user returned no id field")
        raise HTTPException(status_code=401, detail="Failed to resolve user from token")

    return str(user_id)


@dataclass
class NormalizedEmotion:
    type: str
    strength: str  # "weak" | "medium" | "strong"


def _normalize_emotions(
    raw: Sequence[Union["EmotionItem", str]],
) -> Tuple[List[str], List[Dict[str, Any]], Optional[float]]:
    """
    emotions 配列を正規化する。
    - 入力は EmotionItem または str の混在を許容する（後方互換用）。
    - 出力:
        - emotions_tags: ["喜び", "不安", ...] といった文字列配列
        - emotion_details: [{type, strength}, ...] の配列（JSONBに保存）
        - avg_strength: 強度スコア(1..3)の平均（None もあり得る）
    """
    normalized: List[NormalizedEmotion] = []

    for item in raw:
        if isinstance(item, EmotionItem):
            t = (item.type or "").strip()
            s = (item.strength or "medium").lower()
        else:
            # 旧: string[] の場合は "medium" とみなす
            t = str(item).strip()
            s = "medium"

        if not t:
            # 空文字はスキップ
            continue

        # SelfInsight has no selected strength. Its saved alias uses medium.
        if t == SELF_INSIGHT_EMOTION_TYPE or s not in STRENGTH_SCORE:
            s = "medium"

        normalized.append(NormalizedEmotion(type=t, strength=s))

    if not normalized:
        return [], [], None

    tags = [n.type for n in normalized]
    if SELF_INSIGHT_EMOTION_TYPE in tags and len(tags) != 1:
        raise HTTPException(status_code=400, detail="Self-insight must be selected alone")
    details = [asdict(n) for n in normalized]
    scores = [STRENGTH_SCORE.get(n.strength, 2.0) for n in normalized]
    avg_strength = sum(scores) / len(scores) if scores else None
    return tags, details, avg_strength


def _normalize_categories(raw: Optional[Sequence[str]]) -> List[str]:
    """カテゴリ配列を正規化する。

    - 空文字は除外
    - 順序を維持して重複除去
    - 未知のカテゴリが混ざる場合は 400 を返す
    """
    if raw is None:
        return []
    if not isinstance(raw, (list, tuple)):
        raise HTTPException(status_code=400, detail="category must be a list of strings")

    normalized: List[str] = []
    invalid: List[str] = []
    seen = set()

    for item in raw:
        value = str(item or "").strip()
        if not value:
            continue
        if value not in EMOTION_INPUT_CATEGORY_OPTIONS:
            invalid.append(value)
            continue
        if value in seen:
            continue
        seen.add(value)
        normalized.append(value)

    if invalid:
        sample = ", ".join(invalid[:3])
        raise HTTPException(status_code=400, detail=f"Invalid category: {sample}")

    return normalized


def _build_input_feedback_comment(
    *,
    emotion_details: Sequence[Dict[str, Any]],
    memo: Optional[str],
    memo_action: Optional[str],
    category: Optional[Sequence[str]] = None,
    selection_seed: Optional[str] = None,
) -> str:
    # Legacy fallback hook kept for import compatibility only.
    # New EmlisAI is fail-closed and does not return fixed observation text.
    return ""


async def _insert_emotion_row(
    *,
    user_id: str,
    emotions: List[str],
    emotion_details: List[Dict[str, Any]],
    emotion_strength_avg: Optional[float],
    memo: Optional[str],
    memo_action: Optional[str],
    category: Optional[List[str]],
    created_at: str,
    is_secret: bool,
    receive_emlis_questions: bool = True,
) -> Dict[str, Any]:
    """
    Supabase の emotions テーブルに1件INSERTする。
    - Prefer: return=representation で挿入された行をそのまま返す。
    """
    _ensure_supabase_config()

    payload: Dict[str, Any] = {
        "user_id": user_id,
        "emotions": emotions,
        "memo": memo,
        "created_at": created_at,
        "is_secret": bool(is_secret),
        "receive_emlis_questions": receive_emlis_questions,
    }
    if memo_action is not None:
        payload["memo_action"] = memo_action
    if category:
        payload["category"] = category
    if emotion_details:
        payload["emotion_details"] = emotion_details
    if emotion_strength_avg is not None:
        payload["emotion_strength_avg"] = emotion_strength_avg

    resp = await _sb_post_shared(
        "/rest/v1/emotions",
        json=payload,
        prefer="return=representation",
        timeout=5.0,
    )

    if resp.status_code not in (200, 201):
        logger.error(
            "Supabase insert into emotions failed: status=%s body=%s",
            resp.status_code,
            resp.text[:2000],
        )
        raise HTTPException(status_code=502, detail="Failed to save emotion log")

    try:
        data = resp.json()
    except ValueError:
        logger.warning("Supabase response is not JSON; returning minimal info")
        return {"id": None, "created_at": created_at}

    if isinstance(data, list) and data:
        return data[0]
    if isinstance(data, dict):
        return data
    return {"id": None, "created_at": created_at}



# ---------- MyProfile Latest Report (auto-refresh) ----------
# 目的:
# - ユーザーが感情入力した直後に、MyProfile の「最新版プレビュー」を更新しておく。
# - 既存UI（Supabase の myprofile_reports を読むだけ）でも最新が反映されるようにする。
#
# 注意:
# - 失敗しても emotion/submit 自体は成功として扱う（入力保存を優先）。
#
# Env (optional):
# - MYPROFILE_LATEST_AUTO_REFRESH_ENABLED=true/false
# - MYPROFILE_LATEST_REFRESH_MIN_INTERVAL_SECONDS=90
# - MYPROFILE_LATEST_PERIOD=28d  (例: 7d / 28d / 30d)
#
# 既存アプリ実装と互換のため、latest は period_start/end を固定値にして 1 行を使い回す。
LATEST_REPORT_PERIOD_START = "1970-01-01T00:00:00.000Z"
LATEST_REPORT_PERIOD_END = "1970-01-01T00:00:00.000Z"

def _env_truthy(name: str, default: str = "true") -> bool:
    v = os.getenv(name, default)
    return str(v).strip().lower() in ("1", "true", "yes", "y", "on")

MYPROFILE_LATEST_AUTO_REFRESH_ENABLED = _env_truthy(
    "MYPROFILE_LATEST_AUTO_REFRESH_ENABLED", "true"
)

try:
    MYPROFILE_LATEST_REFRESH_MIN_INTERVAL_SECONDS = int(
        os.getenv("MYPROFILE_LATEST_REFRESH_MIN_INTERVAL_SECONDS", "90")
    )
except Exception:
    MYPROFILE_LATEST_REFRESH_MIN_INTERVAL_SECONDS = 90

MYPROFILE_LATEST_PERIOD = str(os.getenv("MYPROFILE_LATEST_PERIOD", "28d") or "28d").strip()

# --- Phase 6: ASTOR heavy processing -> worker queue ---
# When enabled, the API will enqueue heavy MyProfile report generation to Supabase table `astor_jobs`.
# The worker process will consume the job and update `myprofile_reports` (report_type='latest').
COCOLON_HIGH_LOAD_MODE = _env_truthy("COCOLON_HIGH_LOAD_MODE", "false")
ASTOR_WORKER_QUEUE_ENABLED = _env_truthy(
    "ASTOR_WORKER_QUEUE_ENABLED",
    "true" if COCOLON_HIGH_LOAD_MODE else "false",
)
ASTOR_WORKER_QUEUE_FALLBACK_LOCAL = _env_truthy(
    "ASTOR_WORKER_QUEUE_FALLBACK_LOCAL",
    "false" if COCOLON_HIGH_LOAD_MODE else "true",
)

# Phase X: Central material snapshots (debounced)
# - Enqueue snapshot_generate_v1 after inputs are saved, so worker can build internal/public snapshots.
ASTOR_SNAPSHOT_ENQUEUE_ENABLED = _env_truthy("ASTOR_SNAPSHOT_ENQUEUE_ENABLED", "true")
ASTOR_SELF_STRUCTURE_DEBOUNCE_SECONDS = max(
    1,
    int(ASTOR_SELF_STRUCTURE_SNAPSHOT_DEBOUNCE_SECONDS or 20),
)

try:
    POST_SUBMIT_BG_MAX_CONCURRENCY = int(os.getenv("POST_SUBMIT_BG_MAX_CONCURRENCY", "16") or "16")
except Exception:
    POST_SUBMIT_BG_MAX_CONCURRENCY = 16
POST_SUBMIT_BG_MAX_CONCURRENCY = max(1, min(64, POST_SUBMIT_BG_MAX_CONCURRENCY))

try:
    POST_SUBMIT_BG_MAX_PENDING = int(os.getenv("POST_SUBMIT_BG_MAX_PENDING", "500") or "500")
except Exception:
    POST_SUBMIT_BG_MAX_PENDING = 500
POST_SUBMIT_BG_MAX_PENDING = max(1, min(5000, POST_SUBMIT_BG_MAX_PENDING))

try:
    POST_SUBMIT_BG_TIMEOUT_SECONDS = float(os.getenv("POST_SUBMIT_BG_TIMEOUT_SECONDS", "30.0") or "30.0")
except Exception:
    POST_SUBMIT_BG_TIMEOUT_SECONDS = 30.0
POST_SUBMIT_BG_TIMEOUT_SECONDS = max(3.0, min(120.0, POST_SUBMIT_BG_TIMEOUT_SECONDS))

_POST_SUBMIT_BG_PENDING = 0
_POST_SUBMIT_BG_SEMAPHORES: Dict[int, asyncio.Semaphore] = {}


async def _fetch_myprofile_latest_generated_at(user_id: str) -> Optional[str]:
    """myprofile_reports(latest) の generated_at を取得する（無ければ None）。"""
    _ensure_supabase_config()

    params = {
        "select": "generated_at",
        "user_id": f"eq.{user_id}",
        "report_type": "eq.latest",
        "period_start": f"eq.{LATEST_REPORT_PERIOD_START}",
        "period_end": f"eq.{LATEST_REPORT_PERIOD_END}",
        "limit": "1",
    }

    resp = await _sb_get_shared(
        f"/rest/v1/{SELF_STRUCTURE_REPORTS_READ_TABLE}",
        params=params,
        timeout=5.0,
    )

    # 200: OK, 206: Partial Content（range）
    if resp.status_code not in (200, 206):
        logger.warning(
            "Supabase fetch myprofile_reports(latest) failed: status=%s body=%s",
            resp.status_code,
            resp.text[:800],
        )
        return None

    try:
        data = resp.json()
    except Exception:
        return None

    if isinstance(data, list) and data:
        return data[0].get("generated_at")
    if isinstance(data, dict):
        return data.get("generated_at")
    return None

async def _upsert_myprofile_latest_report_row(payload: Dict[str, Any]) -> None:
    """myprofile_reports に latest を upsert（失敗したら例外）。"""
    _ensure_supabase_config()

    params = {
        "on_conflict": "user_id,report_type,period_start,period_end",
    }

    resp = await _sb_post_shared(
        f"/rest/v1/{MYPROFILE_REPORTS_TABLE}",
        params=params,
        json=payload,
        prefer="resolution=merge-duplicates,return=minimal",
        timeout=8.0,
    )

    if resp.status_code not in (200, 201, 204):
        raise RuntimeError(
            f"Supabase upsert myprofile_reports(latest) failed: HTTP {resp.status_code} {resp.text[:800]}"
        )

async def _auto_refresh_myprofile_latest_report(user_id: str) -> None:
    """感情入力後に MyProfile 最新レポート（プレビュー）を更新する。"""
    if not MYPROFILE_LATEST_AUTO_REFRESH_ENABLED:
        return

    uid = str(user_id or "").strip()
    if not uid:
        return

    from analysis_observed_service import observed_enabled
    if observed_enabled():
        from analysis_cumulative_service import ensure_map
        await ensure_map(uid, paid_only=True)
        return

    # ---- throttle ----
    min_interval = int(MYPROFILE_LATEST_REFRESH_MIN_INTERVAL_SECONDS or 0)
    if min_interval > 0:
        try:
            last_iso = await _fetch_myprofile_latest_generated_at(uid)
            if last_iso:
                try:
                    last_dt = datetime.fromisoformat(last_iso.replace("Z", "+00:00"))
                    now_dt = datetime.now(timezone.utc)
                    if (now_dt - last_dt).total_seconds() < float(min_interval):
                        return
                except Exception:
                    # 解析できない場合は更新を続行
                    pass
        except Exception:
            # 取得できなくても更新は続行
            pass

    # ---- determine report_mode (fail-closed) ----
    # Spec v2: Plus=standard, Premium=structural, Free=not entitled (keep "light" for compatibility).
    report_mode = "light"
    try:
        from subscription_store import get_subscription_tier_for_user
        from subscription import SubscriptionTier

        tier = await get_subscription_tier_for_user(uid, default=SubscriptionTier.FREE)
        if tier == SubscriptionTier.PREMIUM:
            report_mode = "structural"
        elif tier == SubscriptionTier.PLUS:
            report_mode = "standard"
        else:
            report_mode = "light"
    except Exception:
        report_mode = "light"

    # ---- Phase10: generation lock (best-effort) ----
    lock_key = None
    lock_owner = None
    lock_acquired = True
    try:
        from generation_lock import build_lock_key, make_owner_id, release_lock, try_acquire_lock

        lock_key = build_lock_key(
            namespace="myprofile",
            user_id=uid,
            report_type="latest",
            period_start=LATEST_REPORT_PERIOD_START,
            period_end=LATEST_REPORT_PERIOD_END,
        )
        lock_owner = make_owner_id("auto_refresh_latest")
        ttl = int(os.getenv("GENERATION_LOCK_TTL_SECONDS_MYPROFILE_LATEST", "180") or "180")
        lr = await try_acquire_lock(
            lock_key=lock_key,
            ttl_seconds=ttl,
            owner_id=lock_owner,
            context={
                "namespace": "myprofile",
                "user_id": uid,
                "report_type": "latest",
                "period": MYPROFILE_LATEST_PERIOD,
                "report_mode": report_mode,
                "source": "auto_refresh_emotion_submit",
            },
        )
        lock_acquired = bool(getattr(lr, "acquired", False))
        lock_owner = getattr(lr, "owner_id", lock_owner)
    except Exception:
        lock_acquired = True

    if not lock_acquired:
        # Someone else is generating; skip silently.
        return

    # ---- generate latest text (rule-based; no LLM) ----
    try:
        from astor_self_structure_report import build_myprofile_monthly_report

        now_dt = datetime.now(timezone.utc).replace(microsecond=0)
        text, meta = build_myprofile_monthly_report(
            user_id=uid,
            period=MYPROFILE_LATEST_PERIOD or "28d",
            report_mode=report_mode,
            include_secret=True,
            now=now_dt,
            prev_report_text=None,
        )
    except Exception as exc:
        raise RuntimeError(f"latest report build failed: {exc}") from exc

    text = str(text or "").strip()
    if not text:
        return

    visibility = meta.get("visibility") if isinstance(meta, dict) else {}
    has_visible_content = bool((visibility or {}).get("has_visible_content"))
    if not has_visible_content:
        return

    # snapshot window (for debugging / UI hints)
    try:
        days = 28
        try:
            # Use the same period parser as the monthly report.
            from astor_self_structure_report import parse_period_days
            days = int(parse_period_days(MYPROFILE_LATEST_PERIOD))
        except Exception:
            pass
        end_dt = datetime.now(timezone.utc).replace(microsecond=0)
        start_dt = end_dt - timedelta(days=max(days, 1))
        snap = {
            "start": start_dt.isoformat().replace("+00:00", "Z"),
            "end": end_dt.isoformat().replace("+00:00", "Z"),
            "period": MYPROFILE_LATEST_PERIOD,
        }
    except Exception:
        snap = {"period": MYPROFILE_LATEST_PERIOD}

    generated_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")

    payload = {
        "user_id": uid,
        "report_type": "latest",
        "period_start": LATEST_REPORT_PERIOD_START,
        "period_end": LATEST_REPORT_PERIOD_END,
        "title": "自己構造レポート（最新版）",
        "content_text": text,
        "content_json": {
            **(meta or {}),
            "source": "auto_refresh_emotion_submit",
            "snapshot": snap,
            "generated_at_server": generated_at,
        },
        "generated_at": generated_at,
    }

    try:
        await _upsert_myprofile_latest_report_row(payload)
    finally:
        try:
            from generation_lock import release_lock

            if lock_key:
                await release_lock(lock_key=lock_key, owner_id=lock_owner)
        except Exception:
            pass


# ---------- Pydantic models ----------


class EmotionItem(BaseModel):
    type: str = Field(..., description="感情タグ（例: '喜び', '不安' など）")
    strength: str = Field(..., description="強度（weak / medium / strong 想定）")


class EmotionSubmitRequest(BaseModel):
    user_id: Optional[str] = Field(
        default=None,
        description="後方互換用。保存先は認証した本人です。",
    )
    emotions: List[Union[EmotionItem, str]] = Field(
        ...,
        description="感情＋強度の配列。旧形式 string[] も許容する。",
    )
    memo: Optional[str] = Field(default=None, description="メモ本文（思考内容）")
    memo_action: Optional[str] = Field(
        default=None,
        alias="memoAction",
        description="行動内容メモ（実世界の出来事・行動）",
    )
    category: Optional[List[str]] = Field(
        default=None,
        description="メモ入力時のカテゴリ（生活 / 仕事 / 趣味 / 人間関係 / 恋愛 / 健康 / 学習 / 価値観 / 人生）",
    )
    created_at: Optional[str] = Field(
        default=None,
        description="ISO8601文字列。未指定時はサーバー側で now() を採用。",
    )
    is_secret: Optional[bool] = Field(
        default=False,
        description="旧形式の判定用。true の場合は保存せず終了する。感情通知とは独立。",
    )

    receive_emlis_questions: StrictBool = Field(
        default=True,
        json_schema_extra={"deprecated": True},
        description="旧アプリ互換用。ホームの新しい会話では、現在のプランと入力内容に沿って問いを判定する。",
    )

    notify_friends: Optional[bool] = Field(
        default=True,
        alias="send_friend_notification",
        description=(
            "感情通知を送るかどうか。true のとき EmotionLog feed（物理テーブルは "
            "legacy の friend_emotion_feed）と Push 通知を作成する。後方互換のため未指定は true。"
        ),
    )

    # Pydantic v2: alias を指定したフィールドでも、
    # フィールド名（notify_friends）での入力を許可する。
    # （Config.allow_population_by_field_name は v1 用）
    if ConfigDict is not None:  # pragma: no cover
        model_config = ConfigDict(populate_by_name=True)
    else:  # pragma: no cover
        class Config:
            # payload に notify_friends / send_friend_notification のどちらが来ても受け取れるようにする
            allow_population_by_field_name = True

    if model_validator is not None:  # pragma: no cover
        @model_validator(mode="before")
        @classmethod
        def _accept_current_notification_alias_v2(cls, data: Any) -> Any:
            if isinstance(data, dict) and "send_emotion_notification" in data and "send_friend_notification" not in data and "notify_friends" not in data:
                payload = dict(data)
                payload["send_friend_notification"] = payload.get("send_emotion_notification")
                return payload
            return data

    if root_validator is not None:  # pragma: no cover
        @root_validator(pre=True)
        def _accept_current_notification_alias_v1(cls, values: Dict[str, Any]) -> Dict[str, Any]:
            if isinstance(values, dict) and "send_emotion_notification" in values and "send_friend_notification" not in values and "notify_friends" not in values:
                payload = dict(values)
                payload["send_friend_notification"] = payload.get("send_emotion_notification")
                return payload
            return values


class EmotionSubmitInputFeedback(BaseModel):
    comment_text: str = Field(..., description="入力直後に表示するEmlisAIの観測文")
    emlis_ai: Optional[Dict[str, Any]] = Field(
        default=None,
        description="EmlisAI additive metadata",
    )


class EmotionSubmitResponse(BaseModel):
    status: str = Field(..., description="'ok' 固定（現状）")
    id: Optional[Any] = Field(default=None, description="保存された emotions.id（あれば）")
    created_at: str = Field(..., description="保存時刻（ISO8601）")
    input_feedback: Optional[EmotionSubmitInputFeedback] = Field(
        default=None,
        description="入力直後のEmlisAI観測文（保存対象ではない即時フィードバック）",
    )


async def _fetch_follow_viewer_ids(user_id: str) -> List[str]:
    """myprofile_links テーブルから、指定ユーザーをフォローしている viewer を取得する。

    前提:
    - myprofile_links は (viewer_user_id -> owner_user_id) の片方向リンクで表現する。
    - 第1段階では friendships への fallback は行わず、Follow 関係のみを通知配布先として扱う。
    """
    _ensure_supabase_config()
    if not user_id:
        return []

    viewer_ids_set = set()

    try:
        resp = await _sb_get_shared(
            "/rest/v1/myprofile_links",
            params={
                "select": "viewer_user_id",
                "owner_user_id": f"eq.{user_id}",
            },
            timeout=5.0,
        )
        if resp.status_code < 300:
            rows = resp.json()
            if isinstance(rows, list):
                for row in rows:
                    viewer_id = row.get("viewer_user_id")
                    if isinstance(viewer_id, str) and viewer_id and viewer_id != user_id:
                        viewer_ids_set.add(viewer_id)
        else:
            logger.error(
                "Supabase select from myprofile_links failed: status=%s body=%s",
                resp.status_code,
                resp.text[:2000],
            )
    except Exception as exc:
        logger.error("Failed to fetch myprofile_links for user %s: %s", user_id, exc)

    return list(viewer_ids_set)



EMOTION_NOTIFICATION_GLOBAL_OWNER_ID = "__global_emotion_notifications__"
EMOTION_NOTIFICATION_GLOBAL_OWNER_IDS = (EMOTION_NOTIFICATION_GLOBAL_OWNER_ID, "__global_friend_notifications__")
FRIEND_NOTIFICATION_GLOBAL_OWNER_ID = "__global_friend_notifications__"  # backward-compatible alias


def _is_uuid_like(value: Any) -> bool:
    """Return True only when value can be safely sent to a uuid-typed PostgREST filter."""
    text = str(value or "").strip()
    if not text:
        return False
    try:
        UUID(text)
        return True
    except (TypeError, ValueError, AttributeError):
        return False


def _postgrest_in_quoted_values(values: Sequence[str]) -> str:
    """Quote already-vetted PostgREST in.(...) filter values."""
    quoted: List[str] = []
    for value in values or []:
        text = str(value or "").strip()
        if not text:
            continue
        escaped = text.replace('"', '\\"')
        quoted.append(f'"{escaped}"')
    return ",".join(quoted)


def _emotion_notification_owner_filter_ids(owner_user_id: str) -> List[str]:
    """Build owner_user_id filter values for uuid-typed notification settings views.

    Global mute sentinel values such as ``__global_emotion_notifications__`` are
    intentionally not included here. Some current Supabase read views expose
    ``owner_user_id`` as uuid, and mixing text sentinels into the same filter
    causes PostgREST to return ``invalid input syntax for type uuid``.
    """
    owner = str(owner_user_id or "").strip()
    if not _is_uuid_like(owner):
        return []
    return [owner]


async def _filter_viewer_ids_by_emotion_notification_settings(
    *,
    viewer_user_ids: List[str],
    owner_user_id: str,
    require_read: bool = False,
) -> List[str]:
    """Apply per-viewer emotion notification mute settings.

    Expected SELECT source (Supabase):
        emotion_notification_settings  # current-name read bridge view
            - viewer_user_id (who receives notifications)
            - owner_user_id  (who triggers notifications)
            - is_enabled     (bool, true=receive, false=mute)

    Rule:
        - If a row exists with is_enabled=false for (viewer, owner) or, in the
          current path, (viewer, viewer), exclude that viewer.
        - Missing row => enabled (do not exclude).
    Boundary:
        - Global text sentinels are not sent through owner_user_id filters because
          current read views may type owner_user_id as uuid. This keeps submit
          notification filtering from emitting uuid syntax warnings.
    Legacy compatibility skips unavailable tables. The author-controlled
    dispatch path requires a current read so a receiver mute is not bypassed.
    """
    _ensure_supabase_config()
    if not owner_user_id:
        return viewer_user_ids or []

    ids = [
        uid
        for uid in (viewer_user_ids or [])
        if isinstance(uid, str) and uid.strip() and uid != owner_user_id
    ]
    if not ids:
        return []

    queryable_viewer_ids = [uid for uid in ids if _is_uuid_like(uid)]
    owner_filter_ids = _emotion_notification_owner_filter_ids(owner_user_id)
    if not queryable_viewer_ids or not owner_filter_ids:
        if require_read:
            raise RuntimeError("Emotion notification preferences unavailable")
        logger.debug(
            "Skip %s filtering because ids are not uuid-filter-safe: owner_uuid_like=%s viewer_count=%s queryable_viewer_count=%s",
            EMOTION_NOTIFICATION_SETTINGS_READ_TABLE,
            bool(owner_filter_ids),
            len(ids),
            len(queryable_viewer_ids),
        )
        return ids

    quoted_viewer_ids = _postgrest_in_quoted_values(queryable_viewer_ids)
    params = {
        "select": "viewer_user_id",
        "viewer_user_id": f"in.({quoted_viewer_ids})",
        "is_enabled": "eq.false",
    }
    if require_read:
        # Match this sender or the viewer's own global choice. A mute of a
        # different sender who happens to be another viewer has no effect here.
        owner_filter = f"owner_user_id.eq.{owner_filter_ids[0]}"
        global_filters = [
            f"and(viewer_user_id.eq.{uid},owner_user_id.eq.{uid})"
            for uid in queryable_viewer_ids
        ]
        params["or"] = "(" + ",".join([owner_filter, *global_filters]) + ")"
    else:
        quoted_owner_ids = _postgrest_in_quoted_values(owner_filter_ids)
        params["owner_user_id"] = f"in.({quoted_owner_ids})"

    try:
        # Fetch only disabled rows using UUID values for the sender and viewers.
        resp = await _sb_get_shared(
            f"/rest/v1/{EMOTION_NOTIFICATION_SETTINGS_READ_TABLE}",
            params=params,
            timeout=5.0,
        )

        # Unavailable settings can only fall back in the unchanged legacy path.
        if resp.status_code >= 300:
            if require_read:
                raise RuntimeError("Emotion notification preferences unavailable")
            logger.warning(
                "Supabase select %s failed (skip emotion filtering): status=%s body=%s",
                EMOTION_NOTIFICATION_SETTINGS_READ_TABLE,
                resp.status_code,
                resp.text[:500],
            )
            return ids

        rows = resp.json()
        if require_read and (type(rows) is not list or any(
            not isinstance(row, dict) or not _is_uuid_like(row.get("viewer_user_id"))
            for row in rows
        )):
            raise RuntimeError("Emotion notification preferences unavailable")
        disabled = set()
        if isinstance(rows, list):
            for r in rows:
                if isinstance(r, dict):
                    uid = r.get("viewer_user_id")
                    if isinstance(uid, str) and uid:
                        disabled.add(uid)

        if not disabled:
            return ids
        return [uid for uid in ids if uid not in disabled]
    except Exception as exc:
        if require_read:
            raise RuntimeError("Emotion notification preferences unavailable") from None
        logger.warning("Failed to apply %s (skip emotion filtering): %s", EMOTION_NOTIFICATION_SETTINGS_READ_TABLE, exc)
        return ids


async def _filter_current_emotion_recipients(*, owner_user_id: str, viewer_user_ids: List[str]) -> List[str]:
    # A receiver preference can narrow delivery, but never grant a missing sender permission.
    approved = await permitted_emotion_recipients(owner_user_id, viewer_user_ids)
    recipients = []
    # Bound the URL length when the settings query includes viewer/owner pairs.
    for start in range(0, len(approved), 32):
        recipients.extend(await _filter_viewer_ids_by_emotion_notification_settings(
            viewer_user_ids=approved[start:start + 32],
            owner_user_id=owner_user_id,
            require_read=True,
        ))
    return recipients


async def _fetch_profile_display_name(user_id: str) -> str:
    """profiles テーブルから display_name を取得する。レコードが無い場合は「ユーザー」を返す。"""
    _ensure_supabase_config()
    if not user_id:
        return "ユーザー"

    params = {
        "select": "display_name",
        "id": f"eq.{user_id}",
        "limit": 1,
    }

    try:
        resp = await _sb_get_shared(
            "/rest/v1/profiles",
            params=params,
            timeout=5.0,
        )
        if resp.status_code >= 300:
            logger.error(
                "Supabase select from profiles failed: status=%s body=%s",
                resp.status_code,
                resp.text[:2000],
            )
            return "ユーザー"

        rows = resp.json()
        if isinstance(rows, list) and rows:
            display_name = rows[0].get("display_name")
            if isinstance(display_name, str) and display_name.strip():
                return display_name.strip()
    except Exception as exc:
        logger.error("Failed to fetch profile for user %s: %s", user_id, exc)

    return "ユーザー"



def _is_fcm_enabled() -> bool:
    """FCM Push が有効かどうか（環境変数で制御）。"""
    if not FCM_PUSH_ENABLED:
        return False
    if _has_fcm_v1_credentials():
        return True
    return bool(FCM_SERVER_KEY)



def _format_emotion_push_body(emotion_details: List[Dict[str, Any]]) -> str:
    """通知本文用に感情配列を短い文字列に整形する。"""
    parts: List[str] = []
    for it in emotion_details or []:
        if not isinstance(it, dict):
            continue
        t = str(it.get("type") or "").strip()
        s = str(it.get("strength") or "").lower().strip()
        if not t:
            continue
        label = STRENGTH_LABEL_JA.get(s, "")
        parts.append(f"『{t}{('（' + label + '）') if label else ''}』")

    if not parts:
        return ""

    # 例: 『喜び 強』  『不安 弱』
    body = "  ".join(parts)
    return body[:180]


def _global_summary_activity_date_from_created_at(created_at: Optional[str]) -> str:
    """`/global_summary` が参照する JST 日付バケットを返す。"""
    s = str(created_at or "").strip()
    if not s:
        return datetime.now(JST).date().isoformat()

    try:
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(JST).date().isoformat()
    except Exception:
        logger.warning(
            "Failed to derive global summary activity_date from created_at=%s; fallback to JST today",
            created_at,
        )
        return datetime.now(JST).date().isoformat()


async def _fetch_push_tokens_for_users(user_ids: List[str]) -> Dict[str, str]:
    """profiles から push_token を取得する（service_roleでRLSをバイパス）。

    - push_enabled=false のユーザーは除外する（列が無い場合は全員ON扱いで後方互換）。
    """
    _ensure_supabase_config()
    ids = [uid for uid in (user_ids or []) if isinstance(uid, str) and uid.strip()]
    if not ids:
        return {}

    # PostgREST: id=in.("uuid1","uuid2",...)
    quoted = ",".join([f"\"{uid}\"" for uid in ids])

    try:
        # まずは push_enabled も含めて取得（通知OFFを除外するため）
        params = {
            "select": "id,push_token,push_enabled",
            "id": f"in.({quoted})",
        }
        resp = await _sb_get_shared(
            "/rest/v1/profiles",
            params=params,
            timeout=5.0,
        )

        use_push_enabled = resp.status_code < 300
        if resp.status_code >= 300:
            # push_enabled 列が無い等でもここに来るので、後方互換で push_token のみにフォールバック
            logger.warning(
                "Supabase select id,push_token,push_enabled from profiles failed (fallback to push_token only): status=%s body=%s",
                resp.status_code,
                resp.text[:2000],
            )
            params = {
                "select": "id,push_token",
                "id": f"in.({quoted})",
            }
            resp = await _sb_get_shared(
                "/rest/v1/profiles",
                params=params,
                timeout=5.0,
            )

        if resp.status_code >= 300:
            # push_token 列が無い等でもここに来るので、warn に留める
            logger.warning(
                "Supabase select push_token from profiles failed: status=%s body=%s",
                resp.status_code,
                resp.text[:2000],
            )
            return {}

        rows = resp.json()
        out: Dict[str, str] = {}
        if isinstance(rows, list):
            for row in rows:
                if not isinstance(row, dict):
                    continue
                uid = row.get("id")
                token = row.get("push_token")

                if use_push_enabled:
                    enabled = row.get("push_enabled")
                    if enabled is False:
                        continue

                if isinstance(uid, str) and isinstance(token, str) and token.strip():
                    out[uid] = token.strip()
        return out
    except Exception as exc:
        logger.error("Failed to fetch push tokens: %s", exc)
        return {}


def _chunk_list(xs: List[str], size: int) -> List[List[str]]:
    if size <= 0:
        return [xs]
    return [xs[i : i + size] for i in range(0, len(xs), size)]



# ---- FCM HTTP v1 (Direct HTTP + OAuth2) [patch_v5] ----
# firebase_admin 経由で 401 ("missing required authentication credential") が継続するケースがあるため、
# Render Shell で成功した「service account -> OAuth access token -> HTTP v1」方式に寄せる。
_FCM_OAUTH_TOKEN: Optional[str] = None
_FCM_OAUTH_EXPIRY: Optional[datetime] = None
_FCM_OAUTH_PROJECT_ID: Optional[str] = None
_FCM_OAUTH_CLIENT_EMAIL: Optional[str] = None
_FCM_OAUTH_LOCK = threading.Lock()


def _get_fcm_oauth_access_token() -> Tuple[str, datetime, str, str]:
    """FCM HTTP v1 用の OAuth2 access token を取得/キャッシュして返す。

    戻り値: (token, expiry, project_id, client_email)
    """
    global _FCM_OAUTH_TOKEN, _FCM_OAUTH_EXPIRY, _FCM_OAUTH_PROJECT_ID, _FCM_OAUTH_CLIENT_EMAIL

    with _FCM_OAUTH_LOCK:
        now = datetime.now(timezone.utc)
        if _FCM_OAUTH_TOKEN and _FCM_OAUTH_EXPIRY and (_FCM_OAUTH_EXPIRY - now) > timedelta(seconds=60):
            return (
                _FCM_OAUTH_TOKEN,
                _FCM_OAUTH_EXPIRY,
                _FCM_OAUTH_PROJECT_ID or "",
                _FCM_OAUTH_CLIENT_EMAIL or "",
            )

        # まずは既存の設定から探す（/etc/secrets を最後の砦として見る）
        cred_path = _ensure_fcm_service_account_file()
        if not cred_path:
            default_path = "/etc/secrets/firebase_service_account.json"
            if os.path.isfile(default_path):
                cred_path = default_path
            else:
                raise RuntimeError("FCM service account file not found.")

        project_id = ""
        client_email = ""
        try:
            with open(cred_path, "r", encoding="utf-8") as f:
                info = json.load(f)
            project_id = str(info.get("project_id") or "")
            client_email = str(info.get("client_email") or "")
        except Exception:
            # JSON が読めなくても Credentials 側から拾えることがあるので続行
            project_id = ""
            client_email = ""

        try:
            from google.oauth2 import service_account
        except Exception as exc:
            raise RuntimeError(f"google-auth is not available: {exc}")

        scopes = ["https://www.googleapis.com/auth/firebase.messaging"]
        creds = service_account.Credentials.from_service_account_file(cred_path, scopes=scopes)

        # refresh (requests が無い環境もあり得るので transport をフォールバック)
        req = None
        try:
            from google.auth.transport.requests import Request as GARequest  # type: ignore
            req = GARequest()
        except Exception:
            try:
                from google.auth.transport.urllib3 import Request as GARequest  # type: ignore
                req = GARequest()
            except Exception as exc:
                raise RuntimeError(f"google-auth transport is not available: {exc}")

        creds.refresh(req)
        token = getattr(creds, "token", None)
        expiry = getattr(creds, "expiry", None)

        if not token or not expiry:
            raise RuntimeError("Failed to mint OAuth access token for FCM v1.")

        if getattr(expiry, "tzinfo", None) is None:
            expiry = expiry.replace(tzinfo=timezone.utc)

        if not project_id:
            project_id = getattr(creds, "project_id", "") or ""

        _FCM_OAUTH_TOKEN = str(token)
        _FCM_OAUTH_EXPIRY = expiry
        _FCM_OAUTH_PROJECT_ID = project_id
        _FCM_OAUTH_CLIENT_EMAIL = client_email

        logger.info(
            "FCM v1 OAuth token refreshed [patch_v5]: project_id=%s token_len=%s exp=%s sa=%s",
            project_id,
            len(_FCM_OAUTH_TOKEN),
            _FCM_OAUTH_EXPIRY.isoformat(),
            (client_email or ""),
        )

        return _FCM_OAUTH_TOKEN, _FCM_OAUTH_EXPIRY, project_id, client_email


def _is_private_deep_insight_push(data: Optional[Dict[str, Any]]) -> bool:
    return (data or {}).get("type") in ("deep_insight_theme_ready", "deep_insight_record_ready")


async def _send_fcm_push_v1(
    *,
    tokens: List[str],
    title: str,
    body: str,
    data: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """FCM HTTP v1 (Direct HTTP + OAuth2) で push を送る（best-effort）。

    - service account JSON から OAuth2 access token を作り、HTTP v1 に投げる。
    - 401 が出たらトークンを作り直して 1回だけリトライする。
    """
    if not FCM_PUSH_ENABLED:
        return {"status": "disabled", "success": 0, "failure": 0, "provider": "fcm_v1"}
    private_notice = _is_private_deep_insight_push(data)

    # credentials が設定されていなくても /etc/secrets にあれば送る
    if not (_has_fcm_v1_credentials() or os.path.isfile("/etc/secrets/firebase_service_account.json")):
        return {"status": "no_credentials", "success": 0, "failure": 0, "provider": "fcm_v1"}

    # 重複除去・空除去
    uniq: List[str] = []
    seen = set()
    for t in tokens or []:
        if not isinstance(t, str):
            continue
        tt = t.strip()
        if not tt or tt in seen:
            continue
        seen.add(tt)
        uniq.append(tt)

    if not uniq:
        return {"status": "skipped_no_token", "success": 0, "failure": 0, "provider": "fcm_v1"}

    # FCM data payload は string:string が必要
    data_str: Dict[str, str] = {}
    if data:
        for k, v in data.items():
            if k is None or v is None:
                continue
            data_str[str(k)] = str(v)

    # token / project を取得
    try:
        access_token, expiry, project_id, client_email = _get_fcm_oauth_access_token()
    except Exception as exc:
        if private_notice:
            logger.error("DeepInsight FCM v1 OAuth token unavailable")
            return {"status": "oauth_error", "success": 0, "failure": len(uniq), "provider": "fcm_v1"}
        logger.error("FCM v1 OAuth token error [patch_v5]: %s", exc)
        return {"status": "oauth_error", "success": 0, "failure": len(uniq), "provider": "fcm_v1", "error": str(exc)[:300]}

    if not project_id:
        logger.error("FCM v1 project_id is empty [patch_v5].")
        return {"status": "no_project_id", "success": 0, "failure": len(uniq), "provider": "fcm_v1"}

    url = f"https://fcm.googleapis.com/v1/projects/{project_id}/messages:send"
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json; UTF-8",
    }

    async def _post_one(tok: str, *, retry_on_401: bool = True) -> Tuple[bool, int, str]:
        message: Dict[str, Any] = {
            "token": tok,
            "notification": {"title": title, "body": body},
            "android": {"priority": "HIGH"},
            "apns": {
                "headers": {
                    "apns-push-type": "alert",
                    "apns-priority": "10",
                },
                "payload": {
                    "aps": {
                        "sound": "default",
                    }
                },
            },
        }
        if data_str:
            message["data"] = data_str

        payload: Dict[str, Any] = {"message": message}

        async with httpx.AsyncClient(timeout=FCM_TIMEOUT_SEC) as client:
            resp = await client.post(url, headers=headers, json=payload)

        if resp.status_code == 200:
            return True, resp.status_code, ""

        # 401 の場合は token を作り直して 1回だけリトライ
        if retry_on_401 and resp.status_code == 401:
            global _FCM_OAUTH_TOKEN, _FCM_OAUTH_EXPIRY
            with _FCM_OAUTH_LOCK:
                _FCM_OAUTH_TOKEN = None
                _FCM_OAUTH_EXPIRY = None
            try:
                new_token, _, _, _ = _get_fcm_oauth_access_token()
                headers["Authorization"] = f"Bearer {new_token}"
            except Exception as exc:
                return False, resp.status_code, f"retry token refresh failed: {exc}"

            async with httpx.AsyncClient(timeout=FCM_TIMEOUT_SEC) as client:
                resp2 = await client.post(url, headers=headers, json=payload)

            if resp2.status_code == 200:
                return True, resp2.status_code, ""
            return False, resp2.status_code, (resp2.text or "")[:600]

        return False, resp.status_code, (resp.text or "")[:600]

    success = 0
    failure = 0
    errs: List[str] = []

    for tok in uniq:
        try:
            ok, status, err = await _post_one(tok)
            if ok:
                success += 1
            else:
                failure += 1
                errs.append(f"status={status} err={err}")
        except Exception as exc:
            failure += 1
            errs.append(str(exc))

    logger.info("FCM v1 push sent [patch_v5]: success=%s failure=%s", success, failure)
    if failure and errs and not private_notice:
        logger.warning("FCM v1 push failures (sample) [patch_v5 told=%s sa=%s]: %s", project_id, (client_email or ""), errs[:3])
    return {
        "status": "sent" if success > 0 else "failed",
        "success": success,
        "failure": failure,
        "provider": "fcm_v1",
        "errors": [] if private_notice else errs[:3],
    }

async def _send_fcm_push_legacy(
    *,
    tokens: List[str],
    title: str,
    body: str,
    data: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """FCM Legacy API で push を送る（best-effort）。"""
    if not FCM_PUSH_ENABLED:
        return {"status": "disabled", "success": 0, "failure": 0, "provider": "legacy"}
    if not FCM_SERVER_KEY:
        return {"status": "no_credentials", "success": 0, "failure": 0, "provider": "legacy"}
    private_notice = _is_private_deep_insight_push(data)

    # 重複除去・空除去
    uniq: List[str] = []
    seen = set()
    for t in tokens or []:
        if not isinstance(t, str):
            continue
        tt = t.strip()
        if not tt or tt in seen:
            continue
        seen.add(tt)
        uniq.append(tt)

    if not uniq:
        return {"status": "skipped_no_token", "success": 0, "failure": 0, "provider": "legacy"}

    headers = {
        "Authorization": f"key={FCM_SERVER_KEY}",
        "Content-Type": "application/json",
    }

    # Legacy API は registration_ids で最大1000件まで送れる（安全側で900に分割）
    batches = _chunk_list(uniq, 900)

    total_success = 0
    total_failure = 0
    errors: List[str] = []

    async with httpx.AsyncClient(timeout=FCM_TIMEOUT_SEC) as client:
        for batch in batches:
            payload: Dict[str, Any] = {
                "registration_ids": batch,
                "priority": "high",
                "notification": {"title": title, "body": body, "sound": "default"},
            }
            if data:
                payload["data"] = data

            resp = await client.post(FCM_API_URL, headers=headers, json=payload)
            if resp.status_code != 200:
                total_failure += len(batch)
                if private_notice:
                    logger.error("DeepInsight FCM legacy push failed: status=%s", resp.status_code)
                    continue
                err = f"status={resp.status_code} body={resp.text[:300]}"
                errors.append(err)
                logger.error(
                    "FCM legacy push send failed: status=%s body=%s",
                    resp.status_code,
                    resp.text[:2000],
                )
                continue

            try:
                js = resp.json()
            except Exception:
                js = None

            if isinstance(js, dict):
                success = int(js.get("success") or 0)
                failure = int(js.get("failure") or 0)
                total_success += success
                total_failure += failure
                logger.info("FCM legacy push sent: success=%s failure=%s", success, failure)

                if failure and not private_notice:
                    results = js.get("results")
                    if isinstance(results, list):
                        errs = [r.get("error") for r in results if isinstance(r, dict) and r.get("error")]
                        if errs:
                            errors.extend(str(e) for e in errs[:5])
                            logger.warning("FCM legacy push failures (sample): %s", errs[:5])
            else:
                total_success += len(batch)

    return {
        "status": "sent" if total_success > 0 else "failed",
        "success": total_success,
        "failure": total_failure,
        "provider": "legacy",
        "errors": errors[:5],
    }


async def _send_fcm_push(
    *,
    tokens: List[str],
    title: str,
    body: str,
    data: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """FCM Push を送る（best-effort）。

    優先順位:
      1) FCM HTTP v1 (service account) が設定されていれば v1 で送る
      2) それ以外は Legacy (FCM_SERVER_KEY) があれば送る
    """
    if not _is_fcm_enabled():
        return {"status": "disabled", "success": 0, "failure": 0, "provider": "none"}

    if _has_fcm_v1_credentials() or os.path.isfile("/etc/secrets/firebase_service_account.json"):
        return await _send_fcm_push_v1(tokens=tokens, title=title, body=body, data=data)

    return await _send_fcm_push_legacy(tokens=tokens, title=title, body=body, data=data)


async def _resolve_emotion_log_push_targets(recipients: Sequence[str]) -> Dict[str, str]:
    from follow_content_visibility import canonical_user_id

    targets: Dict[str, str] = {}
    try:
        ids = list(dict.fromkeys(canonical_user_id(uid) for uid in recipients))
        for batch in _chunk_list(ids, 200):
            response = await sb_post_rpc("emotion_notification_unique_tokens", {"p_recipient_ids": batch}, timeout=5.0)
            rows = response.json()
            if response.status_code != 200 or not isinstance(rows, list):
                raise ValueError
            for row in rows:
                uid = row["user_id"]
                token = row["token"]
                if uid not in batch or not isinstance(token, str) or not token.strip() or token in targets:
                    raise ValueError
                targets[token] = uid
    except (httpx.HTTPError, RuntimeError, ValueError, KeyError, TypeError):
        raise RuntimeError("Emotion notification token ownership unavailable") from None
    return targets


async def _send_emotion_log_push(*, targets: Dict[str, str], title: str, body: str, send) -> Dict[str, Any]:
    delivered = 0
    for token, owner in targets.items():
        try:
            result = await send(tokens=[token], title=title, body=body,
                                data={"type": "emotion_log", "target": "emotion_log", "user_id": owner})
            delivered += int(result.get("status") == "sent")
        except Exception:
            logger.warning("Emotion notification delivery unavailable for a recipient")
    return {"status": "sent" if delivered else "failed", "success": delivered, "failure": len(targets) - delivered}


async def _push_notify_followers_about_emotion(
    *,
    viewer_user_ids: List[str],
    owner_user_id: str,
    owner_name: str,
    emotion_details: List[Dict[str, Any]],
    created_at: str,
) -> None:
    """フォロー基盤の viewer 向けに Push 通知を送る（FCM）。

    高負荷時は FCM 外部通信をこの関数内で直接実行せず、
    `send_fcm_push_v1` job として astor_jobs に積む。
    notification worker が push_token 解決と FCM送信を担当する。
    """
    # FCM_PUSH_ENABLED is the feature switch. In queue mode, the API service
    # should not require Firebase credentials because the notification worker
    # owns token resolution and the external FCM call.
    if not FCM_PUSH_ENABLED:
        return

    viewer_ids = [
        uid
        for uid in (viewer_user_ids or [])
        if isinstance(uid, str) and uid.strip() and uid != owner_user_id
    ]
    if not viewer_ids:
        return

    # 仕様: 通知で飛ばす内容は「誰が + 感情選択内容」。
    emotion_body = _format_emotion_push_body(emotion_details)
    if not emotion_body:
        return

    owner_label = (owner_name or "").strip() or "ユーザー"
    if owner_label == "Friend":
        owner_label = "ユーザー"
    body = f"{owner_label}さんが{emotion_body}を入力しました"

    if FCM_PUSH_QUEUE_ENABLED:
        try:
            from fcm_push_queue import enqueue_user_push_notification_jobs

            queued = await enqueue_user_push_notification_jobs(
                recipient_user_ids=viewer_ids,
                title="Emlis",
                body=body,
                data={"type": "emotion_log", "target": "emotion_log"},
                actor_user_id=owner_user_id,
                exclude_user_ids=[owner_user_id],
                event_type="emotion_log",
                job_key_prefix=f"emotion_log:{owner_user_id}:{created_at}",
                priority=5,
            )
            logger.info(
                "Emotion notification FCM queued: owner_user_id=%s recipients=%s jobs=%s",
                owner_user_id,
                len(viewer_ids),
                queued,
            )
            return
        except Exception as exc:
            logger.error("Failed to enqueue emotion FCM push notification: %s", exc)
            if not FCM_PUSH_QUEUE_FALLBACK_DIRECT:
                return

    # Small/local fallback only.  This path resolves tokens and sends FCM in-place.
    if not _is_fcm_enabled():
        return

    # Recheck current follower grants and resolve device ownership just before push.
    current = await _filter_current_emotion_recipients(
        viewer_user_ids=viewer_ids, owner_user_id=owner_user_id,
    )
    targets = await _resolve_emotion_log_push_targets(current)
    if targets:
        await _send_emotion_log_push(targets=targets, title="Emlis", body=body, send=_send_fcm_push)

async def _insert_emotion_log_feed_rows(
    *,
    viewer_user_ids: List[str],
    owner_user_id: str,
    owner_name: str,
    items: List[Dict[str, Any]],
    created_at: str,
) -> bool:
    """legacy table の friend_emotion_feed に感情ログ通知レコードを複数件 INSERT する。"""
    _ensure_supabase_config()
    if not viewer_user_ids:
        return False
    if not items:
        # items が空配列の場合は通知をスキップ
        return False

    payload = [
        {
            "viewer_user_id": vid,
            "owner_user_id": owner_user_id,
            "owner_name": owner_name,
            "items": items,
            "created_at": created_at,
        }
        for vid in viewer_user_ids
        if vid and vid != owner_user_id
    ]
    if not payload:
        return False

    try:
        resp = await _sb_post_shared(
            f"/rest/v1/{FRIEND_EMOTION_FEED_TABLE}",
            json=payload,
            prefer="return=minimal",
            timeout=5.0,
        )
        if resp.status_code not in (200, 201, 204):
            logger.error(
                "Supabase insert into friend_emotion_feed failed (emotion log rows): status=%s body=%s",
                resp.status_code,
                resp.text[:2000],
            )
            return False
        return True
    except Exception as exc:
        logger.error("Failed to insert friend_emotion_feed rows (emotion log): %s", exc)
        return False


async def _invalidate_emotion_log_receiver_caches(viewer_user_ids: List[str]) -> None:
    """Invalidate EmotionLog unread/startup caches for receivers (best-effort)."""
    seen = set()
    for raw_uid in viewer_user_ids or []:
        uid = str(raw_uid or "").strip()
        if not uid or uid in seen:
            continue
        seen.add(uid)
        for prefix in (
            f"friends:unread:{uid}",      # legacy cache key
            f"emotion_log:unread:{uid}",  # canonical cache key for future callers
            f"startup_snapshot:{uid}",
        ):
            try:
                await invalidate_prefix(prefix)
            except Exception:
                logger.debug("EmotionLog receiver cache invalidation skipped: prefix=%s", prefix, exc_info=True)


async def _notify_follow_viewers_about_emotion(
    *,
    owner_user_id: str,
    emotion_details: List[Dict[str, Any]],
    created_at: str,
) -> None:
    """感情ログ登録後に、フォロー基盤の viewer 向け通知レコードを friend_emotion_feed に作成する。"""
    if not owner_user_id:
        return

    # --- Privacy rule ---
    # 「自己理解」は感情通知で飛ばさず、感情ログにも表示しない。
    # ただし他の感情が一緒に入力されている場合は、それらだけ通知/ログ対象にする。
    filtered_details: List[Dict[str, Any]] = []
    for it in emotion_details or []:
        if not isinstance(it, dict):
            continue
        t = str(it.get("type") or "").strip()
        if not t:
            continue
        if t == SELF_INSIGHT_EMOTION_TYPE:
            continue
        filtered_details.append(it)

    # 通知対象が 0 件なら何もしない
    if not filtered_details:
        return

    viewer_user_ids = await _fetch_follow_viewer_ids(owner_user_id)
    if not viewer_user_ids:
        # フォロー viewer がいない場合は何もしない
        return

    viewer_user_ids = await _filter_current_emotion_recipients(
        viewer_user_ids=viewer_user_ids,
        owner_user_id=owner_user_id,
    )
    if not viewer_user_ids:
        return

    owner_name = await _fetch_profile_display_name(owner_user_id)
    feed_rows_inserted = await _insert_emotion_log_feed_rows(
        viewer_user_ids=viewer_user_ids,
        owner_user_id=owner_user_id,
        owner_name=owner_name,
        items=filtered_details,
        created_at=created_at,
    )

    if feed_rows_inserted:
        await _invalidate_emotion_log_receiver_caches(viewer_user_ids)
        try:
            await enqueue_emotion_log_feed_refresh_many(
                viewer_user_ids=viewer_user_ids,
                trigger="emotion_submit",
                requested_at=created_at,
                owner_user_id=owner_user_id,
                debounce=True,
                debounce_seconds=10,
            )
        except Exception as exc:
            logger.error("Emotion log feed enqueue failed (bg): %s", exc)

    # Push notification (FCM). 失敗しても感情ログ本体は成功させたいので best-effort。
    try:
        await _push_notify_followers_about_emotion(
            viewer_user_ids=viewer_user_ids,
            owner_user_id=owner_user_id,
            owner_name=owner_name,
            emotion_details=filtered_details,
            created_at=created_at,
        )
    except Exception as exc:
        logger.error("Failed to send FCM push notification: %s", exc)


# Backward-compatible aliases for legacy private helper names.
_fetch_friend_viewer_ids = _fetch_follow_viewer_ids
_filter_viewer_ids_by_friend_notification_settings = (
    _filter_viewer_ids_by_emotion_notification_settings
)
_push_notify_friends_about_emotion = _push_notify_followers_about_emotion
_insert_friend_emotion_feed_rows = _insert_emotion_log_feed_rows
_notify_friends_about_emotion = _notify_follow_viewers_about_emotion


# ---------- Post-submit background processing ----------
# 目的:
# - ユーザー体感の入力処理を短縮するため、感情保存(insert)後の重い処理をバックグラウンドで実行する。
# - 具体的には、感情通知 / ASTOR ingest / MyProfile latest auto-refresh をレスポンス後に回す。
#
# NOTE:
# - Render 環境での安定性を優先し、別スレッドで asyncio.run() を使って完結させる。
# - 失敗しても emotion/submit 自体は成功として扱う（入力保存を優先）。

async def _post_submit_background_async(
    *,
    user_id: str,
    emotion_details: List[Dict[str, Any]],
    created_at: str,
    avg_strength: Optional[float],
    memo: Optional[str],
    is_secret: bool,
    notify_friends: bool,
) -> None:
    # Reserve the cumulative map before unrelated notification/ingest work.
    # Only the durable worker generates it; the input response never waits for
    # the model, and the 30s side-effect timeout cannot cancel its generation.
    cumulative_refresh_handled = False
    cumulative_refresh_checked = False
    if ASTOR_WORKER_QUEUE_ENABLED and MYPROFILE_LATEST_AUTO_REFRESH_ENABLED:
        from analysis_observed_service import observed_enabled
        if observed_enabled():
            cumulative_refresh_handled = True
            try:
                from analysis_cumulative_service import request_map_refresh
                await request_map_refresh(user_id, trigger="emotion_submit",
                    requested_at=created_at,
                    debounce_seconds=ASTOR_SELF_STRUCTURE_DEBOUNCE_SECONDS)
                cumulative_refresh_checked = True
            except Exception:
                # The saved input remains valid. The background map read can
                # reserve the same job again if this best-effort enqueue failed.
                logger.warning("Cumulative map refresh enqueue failed after input save")

    # 1) 感情通知（EmotionLog 用タイムライン + Push）
    if notify_friends:
        try:
            await _notify_follow_viewers_about_emotion(
                owner_user_id=user_id,
                emotion_details=emotion_details,
                created_at=created_at,
            )
        except Exception as exc:
            logger.error("Failed to notify follow viewers about emotion (bg): %s", exc)

    # 2) ASTOR への感情インジェスト（失敗しても致命的ではない）
    try:
        astor_payload = AstorEmotionPayload(
            user_id=user_id,
            created_at=created_at,
            emotions=emotion_details,
            emotion_strength_avg=avg_strength if avg_strength is not None else 0.0,
            memo=memo,
            is_secret=bool(is_secret),
        )
        astor_req = AstorRequest(
            mode=AstorMode.EMOTION_INGEST,
            emotion=astor_payload,
        )
        try:
            # AstorEngine.handle() performs synchronous file/Supabase I/O.
            # Keep it out of the FastAPI event loop so burst submissions do not
            # block unrelated requests while the ingest side-effect completes.
            await asyncio.to_thread(astor_engine.handle, astor_req)
        except Exception as exc:
            logger.error("ASTOR EmotionIngest failed (bg): %s", exc)

        # 3) MyProfile 最新レポート（プレビュー）は重いので「別ワーカー」に委譲（Phase 6）
        #    - Supabase のジョブキュー( astor_jobs )へ enqueue
        #    - Worker 側が myprofile_reports(latest) を生成/更新する
        try:
            if ASTOR_WORKER_QUEUE_ENABLED:
                from astor_job_queue import enqueue_job as _enqueue_job

                if not cumulative_refresh_handled:
                    await _enqueue_job(
                        job_key=f"myprofile_latest_refresh:{user_id}",
                        job_type="myprofile_latest_refresh_v1",
                        user_id=user_id,
                        payload={
                            "trigger": "emotion_submit",
                            "requested_at": created_at,
                        },
                        priority=50,
                    )
                # 4) Central material snapshots (internal/public) are generated in worker (debounced)
                try:
                    if ASTOR_SNAPSHOT_ENQUEUE_ENABLED:
                        now_dt = datetime.now(timezone.utc).replace(microsecond=0)
                        delay = ASTOR_SELF_STRUCTURE_DEBOUNCE_SECONDS
                        run_after_iso = (now_dt + timedelta(seconds=delay)).isoformat().replace("+00:00", "Z")
                        await _enqueue_job(
                            job_key=f"snapshot:{user_id}:global:internal",
                            job_type="snapshot_generate_v1",
                            user_id=user_id,
                            payload={
                                "trigger": "emotion_submit",
                                "requested_at": created_at,
                                "scope": "global",
                                "debounce_seconds": delay,
                                **({"cumulative_refresh_checked": True} if cumulative_refresh_checked else {}),
                            },
                            priority=20,
                            run_after_iso=run_after_iso,
                        )
                except Exception as exc:
                    logger.error("Snapshot enqueue failed (bg): %s", exc)

                try:
                    await enqueue_ranking_board_refresh(
                        metric_key="emotions",
                        user_id=user_id,
                        trigger="emotion_submit",
                        requested_at=created_at,
                        debounce=True,
                    )
                except Exception as exc:
                    logger.error("Emotion aggregate enqueue failed (bg): %s", exc)

                try:
                    await enqueue_account_status_refresh(
                        target_user_id=user_id,
                        trigger="emotion_submit",
                        requested_at=created_at,
                        debounce=True,
                    )
                except Exception as exc:
                    logger.error("Account status enqueue failed (bg): %s", exc)

                try:
                    await enqueue_global_summary_refresh(
                        trigger="emotion_submit",
                        requested_at=created_at,
                        actor_user_id=user_id,
                        debounce=True,
                    )
                except Exception as exc:
                    logger.error("Global summary enqueue failed (bg): %s", exc)

            else:
                # Fallback: 旧方式（同一プロセス内）で実行
                await _auto_refresh_myprofile_latest_report(user_id)
        except Exception as exc:
            logger.error("MyProfile latest refresh failed/enqueue failed (bg): %s", exc)
            # enqueue に失敗しても、環境次第では旧方式で回収できるようにする
            if ASTOR_WORKER_QUEUE_FALLBACK_LOCAL:
                try:
                    await _auto_refresh_myprofile_latest_report(user_id)
                except Exception as _exc2:
                    logger.error("MyProfile latest auto-refresh fallback failed (bg): %s", _exc2)
    except Exception as exc:
        logger.error("ASTOR background pipeline failed (bg): %s", exc)


def _post_submit_background_thread_entry(
    *,
    user_id: str,
    emotion_details: List[Dict[str, Any]],
    created_at: str,
    avg_strength: Optional[float],
    memo: Optional[str],
    is_secret: bool,
    notify_friends: bool,
) -> None:
    try:
        asyncio.run(
            _post_submit_background_async(
                user_id=user_id,
                emotion_details=emotion_details,
                created_at=created_at,
                avg_strength=avg_strength,
                memo=memo,
                is_secret=is_secret,
                notify_friends=notify_friends,
            )
        )
    except Exception as exc:
        logger.error("post-submit background thread failed: %s", exc)


def _post_submit_bg_semaphore_for_current_loop() -> asyncio.Semaphore:
    loop_id = id(asyncio.get_running_loop())
    sem = _POST_SUBMIT_BG_SEMAPHORES.get(loop_id)
    if sem is None:
        sem = asyncio.Semaphore(POST_SUBMIT_BG_MAX_CONCURRENCY)
        _POST_SUBMIT_BG_SEMAPHORES[loop_id] = sem
    return sem


async def _post_submit_background_limited_async(
    *,
    user_id: str,
    emotion_details: List[Dict[str, Any]],
    created_at: str,
    avg_strength: Optional[float],
    memo: Optional[str],
    is_secret: bool,
    notify_friends: bool,
) -> None:
    sem = _post_submit_bg_semaphore_for_current_loop()
    async with sem:
        await asyncio.wait_for(
            _post_submit_background_async(
                user_id=user_id,
                emotion_details=emotion_details,
                created_at=created_at,
                avg_strength=avg_strength,
                memo=memo,
                is_secret=is_secret,
                notify_friends=notify_friends,
            ),
            timeout=POST_SUBMIT_BG_TIMEOUT_SECONDS,
        )


def _start_post_submit_background_tasks(
    *,
    user_id: str,
    emotion_details: List[Dict[str, Any]],
    created_at: str,
    avg_strength: Optional[float],
    memo: Optional[str],
    is_secret: bool,
    notify_friends: bool,
) -> None:
    """Post-submit tasks runner (best-effort).

    重要:
    - 以前は別スレッド + asyncio.run() で実行していたが、
      それだと「別イベントループ」になり、共有モジュール内の asyncio primitives
      （例: asyncio.Event / asyncio.Lock など）が別ループに束縛されている場合に
      `... is bound to a different event loop` が発生する。
    - FastAPI の request handler と同じイベントループ上で create_task し、
      enqueue / lock / httpx 等の async 処理を安全に流す。
    """
    try:
        global _POST_SUBMIT_BG_PENDING
        if _POST_SUBMIT_BG_PENDING >= POST_SUBMIT_BG_MAX_PENDING:
            logger.warning(
                "post-submit background queue is saturated; skip best-effort side effects. user_id=%s pending=%s limit=%s",
                user_id,
                _POST_SUBMIT_BG_PENDING,
                POST_SUBMIT_BG_MAX_PENDING,
            )
            return

        _POST_SUBMIT_BG_PENDING += 1
        loop = asyncio.get_running_loop()
        task = loop.create_task(
            _post_submit_background_limited_async(
                user_id=user_id,
                emotion_details=emotion_details,
                created_at=created_at,
                avg_strength=avg_strength,
                memo=memo,
                is_secret=is_secret,
                notify_friends=notify_friends,
            )
        )

        def _done(t) -> None:
            global _POST_SUBMIT_BG_PENDING
            _POST_SUBMIT_BG_PENDING = max(0, _POST_SUBMIT_BG_PENDING - 1)
            try:
                exc = t.exception()
                if exc:
                    logger.error("post-submit background task failed: %s", exc)
            except Exception:
                # cancelled / already logged / etc.
                pass

        task.add_done_callback(_done)
    except RuntimeError as exc:
        # No running loop (should not happen under FastAPI request handling)
        logger.error("Failed to start post-submit background tasks (no running event loop): %s", exc)
    except Exception as exc:
        logger.error("Failed to start post-submit background tasks: %s", exc)


# ---------- Route registration ----------


def register_emotion_submit_routes(app: FastAPI) -> None:
    """
    与えられた FastAPI インスタンスに /emotion/submit エンドポイントを登録する。
    - app.py 側から `register_emotion_submit_routes(app)` を呼び出して利用する想定。
    """

    @app.post("/emotion/submit", response_model=EmotionSubmitResponse)
    async def emotion_submit(
        request: Request,
        payload: EmotionSubmitRequest,
        authorization: Optional[str] = Header(default=None, alias="Authorization"),
    ) -> EmotionSubmitResponse:
        # 1) ユーザーIDを確定
        access_token = _extract_bearer_token(authorization)

        if not access_token:
            raise HTTPException(status_code=401, detail="Authorization header with Bearer token is required")
        user_id = await _resolve_user_id_from_token(access_token)

        client_meta = extract_client_meta(request.headers)
        # Do not silently turn a legacy private submission into a regular entry.
        if payload.is_secret:
            raise HTTPException(status_code=410, detail="シークレット設定の入力は終了しました。記録は保存されていません。")
        has_memo_input = bool(str(payload.memo or "").strip() or str(payload.memo_action or "").strip())
        if has_memo_input and not payload.category:
            logger.info(
                "emotion_submit accepted without category for compatibility: user_id=%s version=%s build=%s platform=%s",
                user_id,
                client_meta.get("app_version"),
                client_meta.get("app_build"),
                client_meta.get("platform"),
            )

        notify_friends = True if payload.notify_friends is None else bool(payload.notify_friends)
        execution = await execute_home_command(
            "emotion.submit",
            payload={
                "emotions": payload.emotions,
                "memo": payload.memo,
                "memo_action": payload.memo_action,
                "category": payload.category,
                "created_at": payload.created_at,
                "is_secret": bool(payload.is_secret),
                "notify_friends": notify_friends,
                "receive_emlis_questions": payload.receive_emlis_questions,
            },
            user_id=user_id,
            requested_at=payload.created_at,
            source="emotion.submit.route",
        )
        persisted = execution.result.data

        input_feedback_comment = str(persisted.get("input_feedback_comment") or "").strip()
        input_feedback_meta = persisted.get("input_feedback_meta") if isinstance(persisted.get("input_feedback_meta"), dict) else None

        input_feedback = None
        if should_include_public_input_feedback(input_feedback_comment, input_feedback_meta):
            input_feedback = EmotionSubmitInputFeedback(
                comment_text=input_feedback_comment,
                emlis_ai=input_feedback_meta,
            )

        # A saved input can precede async thread creation. Return only the
        # existing pending marker; it never makes an unavailable body visible.
        elif (isinstance(persisted.get("inserted"), dict)
              and persisted["inserted"].get("id") and not input_feedback_comment
              and isinstance(input_feedback_meta, dict)
              and input_feedback_meta.get("observation_status") == "unavailable"
              and "thread_reply_pending" in (input_feedback_meta.get("rejection_reasons") or [])):
            input_feedback = EmotionSubmitInputFeedback(comment_text="", emlis_ai={
                "schema_version": "emlis.public_input_feedback_meta.v1",
                "observation_status": "unavailable",
                "rejection_reasons": ["thread_reply_pending"],
            })

        return EmotionSubmitResponse(
            status="ok",
            id=(persisted.get("inserted") or {}).get("id") if isinstance(persisted.get("inserted"), dict) else None,
            created_at=str(persisted.get("created_at") or payload.created_at or datetime.now(timezone.utc).isoformat()),
            input_feedback=input_feedback,
        )

