-- Deleting a document row by ANY route (the app's Delete, an operator SQL delete, or the cascade when a Supabase Auth
-- user is deleted) queues its stored PDF in storage_orphans. The worker's sweeper deletes queued objects when idle and
-- keeps the row until the delete succeeds, so a Storage outage only delays the cleanup. Only the deleted row's own
-- storage_path is queued: no other account's objects are touched. Additive: no existing row or column changes.
create or replace function public.queue_document_object_cleanup() returns trigger
    language plpgsql security definer set search_path = public as $$
begin
    if old.storage_path is not null then
        insert into public.storage_orphans (path, reason) values (old.storage_path, 'document row deleted')
        on conflict (path) do nothing;
    end if;
    return old;
end $$;

revoke all on function public.queue_document_object_cleanup() from public, anon, authenticated;

create trigger documents_queue_object_cleanup
    after delete on public.documents
    for each row execute function public.queue_document_object_cleanup();
