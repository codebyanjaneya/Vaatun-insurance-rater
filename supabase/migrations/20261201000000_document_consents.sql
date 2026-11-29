-- Re-acceptance of updated processing terms for a document that already exists.
-- upload_consents stays append-only: a new acceptance is a NEW row there, linked to the document here, so the original
-- consent (and every earlier analysis) keeps its record. The effective consent of a document is its newest link, or
-- documents.consent_id when there is none. Additive: no existing row or column changes.
create table public.document_consents (
    document_id uuid not null references public.documents (id) on delete cascade,
    consent_id  uuid not null references public.upload_consents (id),
    owner_id    uuid not null references auth.users (id) on delete cascade,
    accepted_at timestamptz not null default now(),
    primary key (document_id, consent_id)
);
create index document_consents_doc on public.document_consents (document_id, accepted_at desc);

alter table public.document_consents enable row level security;
revoke all on public.document_consents from anon, authenticated;
grant select on public.document_consents to authenticated;
create policy document_consents_own on public.document_consents for select to authenticated
    using (owner_id = (select auth.uid()));
