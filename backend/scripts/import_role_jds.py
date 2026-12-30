"""One-shot JD import: upload data/JDs PDFs to storage, create documents
rows (file_type='job_description'), and link each role's source_document_id.

Matching: filename <-> role-name similarity, disambiguated by how many of
the role's required-skill labels appear in the PDF text. 1:1 assignment
(greedy best-score); leftover PDFs are reported, NOT imported. Idempotent:
skips PDFs whose file_name already exists as a JD document.

Writes: storage objects, documents rows, roles.source_document_id.
Run: cd backend && PYTHONPATH=src python3 scripts/import_role_jds.py
"""
import os
import re
import sys
from collections import Counter

sys.path.insert(0, "src")

from skill_gap_system.config import Settings
from skill_gap_system.parsing.file_extract import extract_text
from skill_gap_system.supabase_store import (
    create_service_client,
    fetch_all_rows,
)

MIME = "application/pdf"


def norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.casefold()).strip()


def squash(text: str) -> str:
    """Drop non-alphanumerics EXCEPT colons: letter-spaced PDF text
    ("t i t l e : b a c k e n d") squashes to readable words while the
    title marker stays findable."""
    return re.sub(r"[^a-z0-9:]", "", text.casefold())


def internal_title(pdf_sq: str) -> str:
    """Text after the first 'title:' marker in squashed PDF text. The
    marker is followed by 'location…' in these documents; strip it."""
    m = re.search(r"title:([a-z0-9/&+.\-]{3,60})", pdf_sq)
    if not m:
        return ""
    return re.sub(r"location.*$", "", m.group(1))


def tokens(text: str) -> set:
    stop = {"jd", "job", "description", "pdf", "level", "senior", "junior",
            "mid", "lead", "staff", "general", "entry", "and", "the"}
    return {t for t in norm(text).split() if t and t not in stop}


def name_similarity(a: str, b: str) -> float:
    ta, tb = tokens(a), tokens(b)
    if not ta or not tb:
        return 0.0
    jaccard = len(ta & tb) / len(ta | tb)
    # Strong boost when one side's tokens are a subset (e.g. "Backend
    # Developer (Microsoft)" vs "Backend Developer_JD.pdf").
    subset_bonus = 0.35 if (ta <= tb or tb <= ta) and len(ta & tb) >= 2 else 0.0
    return min(1.0, jaccard + subset_bonus)


def main() -> None:
    settings = Settings()
    client = create_service_client(
        settings.supabase_url, settings.supabase_service_role_key
    )

    folder = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          "..", "..", "data", "JDs")
    folder = os.path.normpath(folder)
    files = sorted(f for f in os.listdir(folder) if f.lower().endswith(".pdf"))
    print(f"PDFs found: {len(files)}")

    roles = fetch_all_rows(client, "roles", "id,name,source_document_id,is_active")
    docs = fetch_all_rows(client, "documents", "id,file_name,file_type")

    # Role skill vocabulary for evidence scoring (labels + keys of required skills).
    reqs = fetch_all_rows(client, "role_requirements", "role_id,skill_id")
    skills = fetch_all_rows(client, "skills", "id,skill_key,label")
    label_by_id = {s["id"]: f"{s['label']} {s['skill_key'].replace('-', ' ')}"
                   for s in skills}
    role_skills = {}
    for r in reqs:
        role_skills.setdefault(r["role_id"], []).append(
            label_by_id.get(r["skill_id"], ""))

    # Idempotency: skip PDFs already imported as JD documents.
    existing_names = {norm(d["file_name"]) for d in docs
                      if d["file_type"] == "job_description"}
    already_linked = {r["source_document_id"] for r in roles
                      if r.get("source_document_id")}
    doc_id_by_name = {norm(d["file_name"]): d["id"] for d in docs
                      if d["file_type"] == "job_description"}

    admin_id_rows = fetch_all_rows(client, "employees", "id,user_type")
    admin_id = next((e["id"] for e in admin_id_rows
                     if e.get("user_type") == "admin"), None)

    # Score every PDF against every unlinked role (name score + skill evidence).
    pairs = []
    for fname in files:
        if norm(fname) in existing_names:
            print(f"SKIP (already imported): {fname}")
            continue
        path = os.path.join(folder, fname)
        try:
            text = extract_text(path)
        except Exception as exc:  # noqa: BLE001
            print(f"WARN: cannot read {fname}: {exc}")
            continue
        text_sq = squash(text)
        pdf_title = internal_title(text_sq)
        for role in roles:
            if role["source_document_id"] in already_linked:
                continue
            uniq = set(role_skills.get(role["id"], []))
            hits = sum(1 for label in uniq
                       if label and squash(label) in text_sq)
            total = len(uniq) or 1
            evidence = hits / total
            # The PDF's own title naming the role is decisive (many files
            # carry letter-spaced titles and near-identical filenames).
            role_sq = squash(role["name"])
            title_hit = bool(pdf_title) and (
                role_sq in pdf_title or pdf_title in role_sq)
            score = (2.0 if title_hit else 0.0) \
                + name_similarity(fname, role["name"]) + 0.5 * evidence
            pairs.append((score, fname, role))

    # Greedy 1:1 assignment on best score.
    pairs.sort(key=lambda t: -t[0])
    used_files, used_roles = set(), set()
    assignments = []
    for score, fname, role in pairs:
        if fname in used_files or role["id"] in used_roles:
            continue
        if score < 1.0:
            continue
        assignments.append((score, fname, role))
        used_files.add(fname)
        used_roles.add(role["id"])

    print(f"\nAssignments ({len(assignments)}):")
    for score, fname, role in sorted(assignments, key=lambda t: t[1]):
        print(f"  {fname:<48} -> {role['name']:<38} score={score:.2f}")
    leftovers = [f for f in files if f not in used_files
                 and norm(f) not in existing_names]
    if leftovers:
        print(f"\nLeftover PDFs (not imported, ambiguous): {leftovers}")

    if "--apply" not in sys.argv:
        print("\nDRY RUN — re-run with --apply to write.")
        return

    print("\nApplying…")
    for score, fname, role in assignments:
        path = os.path.join(folder, fname)
        size = os.path.getsize(path)
        safe = re.sub(r"[^A-Za-z0-9._-]+", "-", fname)
        storage_path = f"jd-library/{safe}"
        doc_id = doc_id_by_name.get(norm(fname))
        try:
            if not doc_id:
                with open(path, "rb") as fh:
                    up = client.storage.from_("documents").upload(
                        storage_path, fh.read(),
                        {"content-type": MIME, "upsert": "true"})
                if isinstance(up, dict) and up.get("error"):
                    raise RuntimeError(up["error"])
                ins = (client.table("documents")
                       .insert({"uploaded_by": admin_id, "file_name": fname,
                                "file_type": "job_description",
                                "storage_path": storage_path,
                                "mime_type": MIME, "file_size": size})
                       .execute())
                doc_id = ((ins.data or [{}])[0].get("id"))
                if not doc_id:
                    q = (client.table("documents").select("id")
                         .eq("storage_path", storage_path)
                         .limit(1).execute())
                    doc_id = (q.data or [{}])[0].get("id")
                if not doc_id:
                    raise RuntimeError("documents row insert returned no id")
                doc_id_by_name[norm(fname)] = doc_id
            client.table("roles").update(
                {"source_document_id": doc_id}).eq("id", role["id"]).execute()
            print(f"  linked {fname} -> {role['name']}")
        except Exception as exc:  # noqa: BLE001
            print(f"  FAILED {fname} -> {role['name']}: {exc}")


if __name__ == "__main__":
    main()
