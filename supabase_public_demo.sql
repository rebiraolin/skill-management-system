-- Visitors share the public demo accounts, so a file one person uploads could
-- be seen by the next. These rules stop uploads for those accounts. The flag
-- lives in app_metadata, which a signed-in user cannot change.

drop policy if exists public_demo_no_uploads on storage.objects;
create policy public_demo_no_uploads on storage.objects
as restrictive for insert to authenticated
with check (((select auth.jwt()) -> 'app_metadata' ->> 'public_demo') is distinct from 'true');

drop policy if exists public_demo_no_documents on public.documents;
create policy public_demo_no_documents on public.documents
as restrictive for insert to authenticated
with check (((select auth.jwt()) -> 'app_metadata' ->> 'public_demo') is distinct from 'true');
