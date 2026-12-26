"""Current Piece totals. Only the database can enforce source and viewer visibility atomically."""
from __future__ import annotations

from uuid import UUID

from supabase_client import sb_post_rpc


async def get_piece_account_counts(*, viewer_user_id: str, owner_user_id: str) -> tuple[int, int]:
    response = await sb_post_rpc(
        "emlis_piece_account_counts",
        {"p_viewer_user_id": str(UUID(viewer_user_id)), "p_owner_user_id": str(UUID(owner_user_id))},
        timeout=8.0,
    )
    if response.status_code != 200:
        raise RuntimeError("Piece account totals unavailable")
    rows = response.json()
    if not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict):
        raise ValueError("Unexpected Piece totals response")
    row = rows[0]
    generated, resonances = row.get("piece_generated_total"), row.get("piece_resonances_total")
    if type(generated) is not int or generated < 0 or type(resonances) is not int or resonances < 0:
        raise ValueError("Invalid Piece totals")
    return generated, resonances
