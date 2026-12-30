-- Resume upload/storage policies for an existing Skill Management schema.
-- Run once in the Supabase SQL Editor. Safe to run again.

begin;

insert into storage.buckets (
    id,
    name,
    public,
    file_size_limit,
    allowed_mime_types
)
values (
    'documents',
    'documents',
    false,
    10485760,
    array[
        'application/pdf',
        'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
        'text/plain'
    ]
)
on conflict (id) do update
set
    public = excluded.public,
    file_size_limit = excluded.file_size_limit,
    allowed_mime_types = excluded.allowed_mime_types;

drop policy if exists documents_insert_own on public.documents;
create policy documents_insert_own on public.documents
for insert to authenticated
with check (
    (select auth.uid()) is not null
    and uploaded_by = (select auth.uid())
    and file_type = 'resume'
    and storage_path like (select auth.uid())::text || '/%'
);

drop policy if exists llm_parse_jobs_insert_own_resume on public.llm_parse_jobs;
create policy llm_parse_jobs_insert_own_resume on public.llm_parse_jobs
for insert to authenticated
with check (
    parse_type = 'resume'
    and status = 'pending'
    and (parsed_employee_id is null or parsed_employee_id = (select auth.uid()))
    and parsed_role_id is null
    and exists (
        select 1
        from public.documents as d
        where d.id = llm_parse_jobs.document_id
          and d.uploaded_by = (select auth.uid())
          and d.file_type = 'resume'
    )
);

drop policy if exists documents_storage_insert_own on storage.objects;
create policy documents_storage_insert_own on storage.objects
for insert to authenticated
with check (
    bucket_id = 'documents'
    and (storage.foldername(name))[1] = (select auth.uid())::text
);

drop policy if exists documents_storage_select_own on storage.objects;
create policy documents_storage_select_own on storage.objects
for select to authenticated
using (
    bucket_id = 'documents'
    and (storage.foldername(name))[1] = (select auth.uid())::text
);

drop policy if exists documents_storage_delete_own on storage.objects;
create policy documents_storage_delete_own on storage.objects
for delete to authenticated
using (
    bucket_id = 'documents'
    and (storage.foldername(name))[1] = (select auth.uid())::text
);

drop policy if exists documents_storage_admin_all on storage.objects;
create policy documents_storage_admin_all on storage.objects
for all to authenticated
using (
    bucket_id = 'documents'
    and (select public.is_admin())
)
with check (
    bucket_id = 'documents'
    and (select public.is_admin())
);

commit;
