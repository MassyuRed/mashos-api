# -*- coding: utf-8 -*-
"""
ASTOR Core v0.1

Artificial Self Thinking Observer & Resonator

Cocolon 内で動作する「構造思考エンジン ASTOR」の最小スケルトン。

v0.1 の目的:
- 既存の /mymodel/infer, /emotion/submit の挙動を壊さずに、
  将来 ASTOR による構造思考を差し込める入口を用意すること。
- EmotionIngest モードを通じて、感情ログを ASTOR でも観測できるようにすること。
"""

from __future__ import annotations

from enum import Enum
from typing import Any, Dict, List, Optional

import logging
from pydantic import BaseModel, Field

from astor_structure_matcher import StructureMatcher
from astor_analysis_insight import generate_myweb_insight_payload


# ---------- モード定義 ----------


class AstorMode(str, Enum):
    EMOTION_INGEST = "EmotionIngest"
    MYMODEL_REPLY = "MyModelReply"
    MYWEB_INSIGHT = "MyWebInsight"


# ---------- ペイロード定義 ----------


class AstorEmotionPayload(BaseModel):
    """
    EmotionIngest モードで ASTOR に渡される情報。
    /emotion/submit で Supabase に保存された内容のうち、
    ASTOR が構造思考に使いたい要素のみをまとめたもの。
    """

    user_id: str = Field(..., description="感情を入力したユーザーのID")
    created_at: str = Field(..., description="感情レコードの作成時刻（ISO8601, UTC想定）")
    emotions: List[Dict[str, Any]] = Field(
        ...,
        description="emotion_details 相当（type / strength などを含む辞書の配列）",
    )
    emotion_strength_avg: float = Field(..., description="平均強度")
    memo: Optional[str] = Field(default=None, description="自由記述メモ")
    is_secret: bool = Field(default=False, description="シークレットフラグ（外部照会に使わない）")


class AstorRequest(BaseModel):
    """
    ASTOR に渡す共通リクエストモデル。
    mode に応じて、使用するフィールドが変わる。
    """

    mode: AstorMode

    # EmotionIngest 用
    emotion: Optional[AstorEmotionPayload] = None

    # MyModelReply 用（将来接続）
    user_id: Optional[str] = None
    instruction: Optional[str] = None
    input: Optional[Dict[str, Any]] = None
    target: Optional[str] = "self"

    # MyWebInsight 用（将来接続）
    period: Optional[str] = None

    options: Dict[str, Any] = {}


class AstorResponse(BaseModel):
    text: Optional[str]
    meta: Dict[str, Any] = {}


# ---------- ユーティリティ ----------


def _parse_period_days(period: Optional[str]) -> int:
    """
    "7d", "30d", "12w", "3m" などの文字列から日数をざっくり算出するユーティリティ。
    - サフィックス:
        d: 日
        w: 週 (×7日)
        m: 月 (×30日程度のラフな換算)
    - うまく解釈できなかった場合は 30 日を返す。
    """
    if not period:
        return 30
    s = str(period).strip().lower()
    if not s:
        return 30
    try:
        if s.endswith("d"):
            n = int(s[:-1] or "30")
            return max(1, n)
        if s.endswith("w"):
            n = int(s[:-1] or "1")
            return max(1, n * 7)
        if s.endswith("m"):
            n = int(s[:-1] or "1")
            return max(1, n * 30)
        # サフィックス無しは日数とみなす
        n = int(s)
        return max(1, n)
    except Exception:
        return 30


# ---------- ASTOR 本体 ----------


class AstorEngine:
    """
    ASTOR の中核クラス。

    - handle() に AstorRequest を渡すと、mode に応じて処理を切り替える。
    - v0.1 では EmotionIngest を中心に実装し、
      MyModelReply / MyWebInsight はプレースホルダのまま。
    """

    def __init__(self) -> None:
        # 構造語マッチャ（設定ファイルが無ければ空で動く）
        self._matcher = StructureMatcher()
        # 構造語パターンストア（ユーザーごとの構造状態を保持）
        from astor_patterns import StructurePatternsStore  # 局所 import で循環を避ける

        self._patterns = StructurePatternsStore()

    def handle(self, req: AstorRequest) -> AstorResponse:
        if req.mode == AstorMode.EMOTION_INGEST:
            return self._handle_emotion_ingest(req)
        elif req.mode == AstorMode.MYMODEL_REPLY:
            return self._handle_mymodel_reply(req)
        elif req.mode == AstorMode.MYWEB_INSIGHT:
            return self._handle_myweb_insight(req)
        else:
            return AstorResponse(text=None, meta={"error": "unsupported_mode", "mode": req.mode})

    # ------ EmotionIngest: 感情入力を受け取り、ASTOR側で観測するモード ------

    def _handle_emotion_ingest(self, req: AstorRequest) -> AstorResponse:
        """
        感情入力を ASTOR 側でも観測する。

        集約先は Supabase のみ。生の記録をコンテナに複製しない。
        """
        payload = req.emotion
        if payload is None:
            return AstorResponse(text=None, meta={"mode": req.mode.value, "status": "no_payload"})

        # ログ1件ぶんをASTOR用のシンプルな形式に変換
        record = self._build_emotion_record(payload)

        # 構造語マッチング（どの構造語が関係していそうかを推定）
        try:
            hits = self._matcher.match(record)
            record["structures"] = [
                {
                    "key": h.key,
                    "score": h.score,
                }
                for h in hits
            ]
        except Exception:
            record["structures"] = []
            logging.getLogger(__name__).warning("astor_structure_match_failed")

        try:
            self._patterns.update_with_emotion_record(record)
            status = "processed"
        except Exception:
            # Never log payloads, exception text, user IDs or full request URLs.
            logging.getLogger(__name__).warning("astor_patterns_unavailable")
            status = "patterns_unavailable"

        return AstorResponse(
            text=None,
            meta={
                "mode": req.mode.value,
                "status": status,
            },
        )

    def _build_emotion_record(self, payload: AstorEmotionPayload) -> Dict[str, Any]:
        """
        EmotionSubmit の詳細を ASTOR 内部で扱いやすい形に正規化する。
        - MyWeb の EmotionEntry / logs.jsonl に近い形に寄せておく。
        """
        # type を英語ラベルに寄せるための簡易マップ（暫定）
        TYPE_MAP = {
            "喜び": "Joy",
            "Joy": "Joy",
            "Sadness": "Sadness",
            "悲しみ": "Sadness",
            "不安": "Anxiety",
            "Anxiety": "Anxiety",
            "怒り": "Anger",
            "Anger": "Anger",
            "落ち着き": "Calm",
            "Calm": "Calm",
            # 感情ではなく「自己理解メモ」を意味する特別タグ（MyWeb分析からは除外する）
            "自己理解": "SelfInsight",
            "SelfInsight": "SelfInsight",
        }

        # 強度 weak / medium / strong を 1..3 にマップ（暫定）
        STRENGTH_MAP = {
            "weak": 1,
            "medium": 2,
            "strong": 3,
        }

        main_emotion = None
        if payload.emotions:
            # ひとまず最初の要素を代表とする（v0.1）
            e0 = payload.emotions[0]
            etype_raw = str(e0.get("type") or "")
            strength_raw = str(e0.get("strength") or "").lower()

            mapped_label = TYPE_MAP.get(etype_raw, etype_raw)

            # 自己理解タグは「強度なし」扱い（UIでも強度選択しない仕様）
            intensity = None if mapped_label == "SelfInsight" else STRENGTH_MAP.get(strength_raw, 2)

            main_emotion = {
                "label": mapped_label,
                "intensity": intensity,
            }

        record: Dict[str, Any] = {
            "uid": payload.user_id,
            "ts": payload.created_at,
            "emotion": (main_emotion or {}).get("label", None),
            "intensity": (main_emotion or {}).get("intensity", None),
            "strength_avg": payload.emotion_strength_avg,
            "memo": payload.memo or "",
            "is_secret": payload.is_secret,
        }
        return record

    # ------ MyModelReply: 既存人格応答をラップするモード（v0.1では未接続） ------

    def _handle_mymodel_reply(self, req: AstorRequest) -> AstorResponse:
        """
        v0.1 の時点ではまだ ASTOR 独自の思考は行わず、
        既存の compose_response() をラップする土台だけ用意する。

        実際の接続は、別ステップで /mymodel/infer を ASTOR 経由に差し替える際に行う。
        """
        return AstorResponse(
            text=None,
            meta={"mode": req.mode.value, "status": "not_implemented"},
        )

    # ------ MyWebInsight: 週報・月報など期間分析モード ------

    def _handle_myweb_insight(self, req: AstorRequest) -> AstorResponse:
        """
        MyWeb 用の期間レポート生成モード。

        v1.0 では astor_analysis_insight.generate_myweb_insight_payload() を呼び出し、
        MyWeb 用の「構文（=レポートスキーマ）」と、表示用テキストを返す。
        """
        user_id = req.user_id
        if not user_id:
            return AstorResponse(
                text=None,
                meta={
                    "mode": req.mode.value,
                    "status": "no_user_id",
                    "error": "MyWebInsight requires user_id",
                    "engine": "astor.myweb.v1",
                },
            )

        period_str = req.period or "30d"
        period_days = _parse_period_days(period_str)

        try:
            text, report = generate_myweb_insight_payload(user_id=user_id, period_days=period_days, lang="ja")
            meta: Dict[str, Any] = {
                "mode": req.mode.value,
                "engine": "astor.myweb.v1",
                "period": period_str,
                "period_days": period_days,
                "status": "ok",
                # UI 側で安定して表示するためのレポート構文
                "report": report,
            }
            return AstorResponse(text=text, meta=meta)
        except Exception as exc:
            # ここでエラーになっても MyWeb 全体は落とさない方針
            return AstorResponse(
                text=None,
                meta={
                    "mode": req.mode.value,
                    "engine": "astor.myweb.v1",
                    "period": period_str,
                    "period_days": period_days,
                    "status": "error",
                    "error": str(exc),
                },
            )
