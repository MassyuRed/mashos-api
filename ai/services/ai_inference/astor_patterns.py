# -*- coding: utf-8 -*-
"""
astor_patterns.py

ASTOR 用の「構造語パターン集約ストア」。

目的:
- EmotionIngest で正規化 & 構造マッチ済みの emotion_record を受け取り、
  user_id × structure_key ごとの「パターン状態」に集約していく。

Cloud Run 候補版では Supabase のみを使用する。
取得失敗時に空の集計を上書きせず、ファイルに切り替えない。
"""

from __future__ import annotations

from dataclasses import dataclass, asdict
from typing import Any, Dict, List, Optional
import datetime as _dt
import logging
import os

import httpx


# The HTTP client's informational log includes the user filter in its URL.
logging.getLogger("httpx").setLevel(logging.WARNING)
SUPABASE_URL = str(os.getenv("SUPABASE_URL") or "").strip()
SUPABASE_SERVICE_ROLE_KEY = str(os.getenv("SUPABASE_SERVICE_ROLE_KEY") or "").strip()

# テーブル名は変更可能（必要なら env で差し替え）
PATTERNS_TABLE = str(os.getenv("ASTOR_STRUCTURE_PATTERNS_TABLE") or "mymodel_structure_patterns").strip()

BACKEND_PREF = str(os.getenv("ASTOR_STRUCTURE_PATTERNS_BACKEND") or "").strip().lower()


@dataclass
class StructureTrigger:
    ts: str
    emotion: Optional[str]
    intensity: Optional[float]
    score: float
    is_secret: bool
    memo_excerpt: str


@dataclass
class StructureStats:
    count: int = 0
    avg_score: float = 0.0
    avg_intensity: float = 0.0


class StructurePatternsStore:
    """
    構造語パターン集約ストア（user_id × structure_key）。

    もともとは JSON ファイル保存のみの実装だったが、Render などの複数インスタンス環境で
    「入力は保存されているのにレポートに反映されない（インスタンスごとに状態がズレる）」を避けるため、
    Supabase テーブルへ永続化できるようにしている。

    JSON スキーマ例（ユーザー単位の保持構造）:
        {
          "structures": {
            "執着": {
              "structure_key": "執着",
              "triggers": [ ... StructureTrigger ... ],
              "stats": { "count": 12, "avg_score": 0.73, "avg_intensity": 2.4 },
              "last_updated": "2025-12-03T12:34:56Z"
            }
          }
        }
    """

    @staticmethod
    def _require_store():
        if (BACKEND_PREF not in {"", "supabase"} or not SUPABASE_URL
                or not SUPABASE_SERVICE_ROLE_KEY or not PATTERNS_TABLE):
            raise RuntimeError("astor_store_unconfigured")

    # ---------- パブリック API ----------

    def update_with_emotion_record(self, record: Dict[str, Any]) -> None:
        """
        astor_core._build_emotion_record() ＋ matcher.match() 済みの record を受け取り、
        user_id × structure_key のパターンに反映する。
        """
        uid = str(record.get("uid") or "").strip()
        if not uid:
            return

        structures = record.get("structures") or []
        if not structures:
            return

        emotion = record.get("emotion")
        intensity = record.get("intensity")
        ts = record.get("ts")
        if not ts:
            # 念のため現在時刻を補う
            ts = _dt.datetime.utcnow().replace(microsecond=0).isoformat() + "Z"

        memo = record.get("memo") or ""
        is_secret = bool(record.get("is_secret", False))

        struct_map = self.get_user_patterns(uid)["structures"]

        for s in structures:
            key = str(s.get("key") or "").strip()
            if not key:
                continue
            try:
                score = float(s.get("score") or 0.0)
            except (TypeError, ValueError):
                score = 0.0

            # 0 以下は無視
            if score <= 0.0:
                continue

            struct_entry = struct_map.setdefault(
                key,
                {
                    "structure_key": key,
                    "triggers": [],
                    "stats": {
                        "count": 0,
                        "avg_score": 0.0,
                        "avg_intensity": 0.0,
                    },
                    "last_updated": ts,
                },
            )

            # トリガー履歴を更新（末尾に追加）
            trigger = StructureTrigger(
                ts=ts,
                emotion=emotion,
                intensity=float(intensity) if intensity is not None else None,
                score=score,
                is_secret=is_secret,
                memo_excerpt=memo[:80],
            )
            triggers: List[Dict[str, Any]] = struct_entry.setdefault("triggers", [])
            triggers.append(asdict(trigger))

            # 上限件数（古いものから間引く）
            max_triggers = 50
            if len(triggers) > max_triggers:
                del triggers[0 : len(triggers) - max_triggers]

            # 統計値を更新
            stats: Dict[str, Any] = struct_entry.setdefault("stats", {})
            prev_count = int(stats.get("count", 0))
            prev_avg_score = float(stats.get("avg_score", 0.0))
            prev_avg_intensity = float(stats.get("avg_intensity", 0.0))

            new_count = prev_count + 1
            new_avg_score = (prev_avg_score * prev_count + score) / new_count
            if intensity is not None:
                try:
                    f_int = float(intensity)
                    new_avg_intensity = (prev_avg_intensity * prev_count + f_int) / new_count
                except (TypeError, ValueError):
                    new_avg_intensity = prev_avg_intensity
            else:
                new_avg_intensity = prev_avg_intensity

            stats["count"] = new_count
            stats["avg_score"] = new_avg_score
            stats["avg_intensity"] = new_avg_intensity

            struct_entry["stats"] = stats
            struct_entry["last_updated"] = ts

        self._write(uid, struct_map)

    def update_triggers_secret_by_ts(self, user_id: str, ts: str, is_secret: bool) -> int:
        """指定ユーザーの trigger 群のうち、ts が一致するものの is_secret を更新する。

        目的:
        - MyWeb 履歴画面などで「後から secret を切り替えた」場合に、
          既に蓄積されている triggers 側も整合させる。

        仕様:
        - 1つの感情ログが複数の構造語にヒットしている場合、複数 trigger が同じ ts を持つ。
          そのため、ts 一致の trigger をまとめて更新する。
        - 更新が発生した場合のみ保存する。
        """

        uid = str(user_id or "").strip()
        ts_s = str(ts or "").strip()
        if not uid or not ts_s:
            return 0

        target = bool(is_secret)

        user_entry = self.get_user_patterns(uid)
        struct_map: Dict[str, Any] = user_entry.get("structures") or {}
        if not isinstance(struct_map, dict) or not struct_map:
            return 0

        updated = 0
        for entry in struct_map.values():
            triggers = entry.get("triggers") or []
            for t in triggers:
                if not isinstance(t, dict):
                    continue
                if str(t.get("ts") or "") != ts_s:
                    continue
                if bool(t.get("is_secret", False)) == target:
                    continue
                t["is_secret"] = target
                updated += 1

        if updated > 0:
            self._write(uid, struct_map)
        return updated

    def get_user_patterns(self, user_id: str) -> Dict[str, Any]:
        uid = str(user_id or "").strip()
        if not uid:
            return {"structures": {}}
        self._require_store()
        try:
            return {"structures": self._sb_get_user_structures(uid)}
        except Exception:
            raise RuntimeError("astor_store_read_failed") from None

    def _write(self, uid: str, structures: Dict[str, Any]) -> None:
        self._require_store()
        try:
            self._sb_upsert_user_patterns(uid, structures)
        except Exception:
            raise RuntimeError("astor_store_write_failed") from None

    @staticmethod
    def _sb_headers(prefer: Optional[str] = None) -> Dict[str, str]:
        headers = {
            "Authorization": f"Bearer {SUPABASE_SERVICE_ROLE_KEY}",
            "apikey": SUPABASE_SERVICE_ROLE_KEY,
            "Content-Type": "application/json",
        }
        if prefer:
            headers["Prefer"] = prefer
        return headers

    def _sb_get_user_structures(self, user_id: str) -> Dict[str, Any]:
        """Supabase から user_id の structures を取得する。無ければ空dict。"""
        url = (
            f"{SUPABASE_URL}/rest/v1/{PATTERNS_TABLE}"
            f"?user_id=eq.{user_id}&select=structures&limit=1"
        )
        with httpx.Client(timeout=5.0) as client:
            resp = client.get(url, headers=self._sb_headers())

        if resp.status_code != 200:
            raise RuntimeError("astor_store_http_error")
        data = resp.json()
        if data == []:
            return {}
        if (not isinstance(data, list) or len(data) != 1 or not isinstance(data[0], dict)
                or not isinstance(data[0].get("structures"), dict)):
            raise RuntimeError("astor_store_invalid_row")
        return data[0]["structures"]

    def _sb_upsert_user_patterns(self, user_id: str, structures: Dict[str, Any]) -> None:
        """Supabase に user_id の patterns（structures）を upsert する。"""
        now = _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat()

        payload = {
            "user_id": user_id,
            "structures": structures or {},
            "updated_at": now,
        }

        url = f"{SUPABASE_URL}/rest/v1/{PATTERNS_TABLE}?on_conflict=user_id"
        prefer = "resolution=merge-duplicates,return=minimal"
        with httpx.Client(timeout=5.0) as client:
            resp = client.post(url, headers=self._sb_headers(prefer=prefer), json=payload)

        # PostgREST: 201 created / 204 no content / 200 ok が想定
        if resp.status_code not in (200, 201, 204):
            raise RuntimeError("astor_store_http_error")
