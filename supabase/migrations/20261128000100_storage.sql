-- Private bucket for uploaded policy PDFs. Objects live at {owner_id}/{document_id}.pdf.
-- Only the backend (service role) writes; reads go through 120-second signed URLs issued after an ownership check.
insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values ('policies', 'policies', false, 26214400, array ['application/pdf'])
on conflict (id) do update set public = false, file_size_limit = excluded.file_size_limit,
                               allowed_mime_types = excluded.allowed_mime_types;

-- defence in depth: a signed-in user could read only objects in their own folder; no client insert/update/delete
create policy policies_read_own on storage.objects for select to authenticated
    using (bucket_id = 'policies' and (storage.foldername(name))[1] = (select auth.uid())::text);
