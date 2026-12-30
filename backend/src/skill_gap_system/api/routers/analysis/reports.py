"""Read-only report endpoints: the L&D report and the role JD proxy."""
from __future__ import annotations

from fastapi import Depends, HTTPException
from fastapi.responses import Response as FastAPIResponse

from skill_gap_system.api.dependencies import (
    get_current_user_id,
    get_required_supabase_client,
    get_skill_graph,
)
from skill_gap_system.api.demo_mode import effective_user_type
from skill_gap_system.api.routers.analysis.common import router
from skill_gap_system.skill_analysis.lnd_analytics import compute_lnd_report
from skill_gap_system.skill_analysis.skill_graph import SkillGraphContext
from skill_gap_system.supabase_store import (
    download_document_bytes,
    load_active_role_views,
    load_effective_snapshots,
)



@router.get("/lnd")
def lnd_endpoint(
    graph: SkillGraphContext = Depends(get_skill_graph),
    user_id: str = Depends(get_current_user_id),
    supabase=Depends(get_required_supabase_client),
):
    """Workforce-wide aggregate analytics, computed entirely server-side.

    Only L&D and admin accounts may call it; employees get 403. No
    individual employee records are returned, aggregate metrics only.
    """
    if effective_user_type(supabase, user_id) not in ("lnd", "admin"):
        raise HTTPException(
            status_code=403,
            detail="L&D analytics are only available to L&D accounts",
        )

    employees = load_effective_snapshots(supabase, graph)
    roles = load_active_role_views(supabase)
    report = compute_lnd_report(graph, employees, roles)
    return report.to_dict(graph)


@router.get("/roles/{role_id}/document")
def role_document_endpoint(
    role_id: str,
    graph: SkillGraphContext = Depends(get_skill_graph),
    supabase=Depends(get_required_supabase_client),
    _user: str = Depends(get_current_user_id),
):
    """Stream a role's job-description document to any authenticated user.

    The documents bucket is private (per-user folder RLS), so employees
    cannot read admin-uploaded JDs directly from storage; the trusted
    backend fetches the object with its service client and proxies the
    bytes inline so the browser can display the PDF.
    """
    role_rows = (
        supabase.table("roles")
        .select("source_document_id")
        .eq("id", role_id)
        .limit(1)
        .execute()
        .data
        or []
    )
    doc_id = role_rows[0].get("source_document_id") if role_rows else None
    if not doc_id:
        raise HTTPException(status_code=404, detail="This role has no JD document")
    doc_rows = (
        supabase.table("documents")
        .select("file_name,mime_type,storage_path")
        .eq("id", doc_id)
        .limit(1)
        .execute()
        .data
        or []
    )
    if not doc_rows:
        raise HTTPException(status_code=404, detail="JD document record missing")
    doc = doc_rows[0]
    blob = download_document_bytes(supabase, doc["storage_path"])
    if not blob:
        raise HTTPException(status_code=404, detail="JD file missing from storage")
    safe_name = doc["file_name"].replace('"', "")
    return FastAPIResponse(
        content=blob,
        media_type=doc.get("mime_type") or "application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="{safe_name}"',
            "Cache-Control": "private, max-age=86400",
        },
    )
