-- Etapa 1: fragmentos de FAQ con embeddings (Gemini gemini-embedding-001, 768 dimensiones)
create extension if not exists vector with schema extensions;

create table if not exists public.faq_chunks (
  id          bigint generated always as identity primary key,
  estrategia  text   not null,            -- 'por_pregunta' | 'tamano_fijo'
  faq_ids     text[] not null,            -- IDs de FAQ que cubre el fragmento (F01...)
  contenido   text   not null,
  embedding   extensions.vector(768) not null,
  creado_en   timestamptz not null default now()
);

create index if not exists faq_chunks_embedding_idx
  on public.faq_chunks using hnsw (embedding extensions.vector_cosine_ops);
create index if not exists faq_chunks_estrategia_idx on public.faq_chunks (estrategia);

-- Solo el backend (service role) lee y escribe: RLS activo y sin políticas públicas.
alter table public.faq_chunks enable row level security;

-- Búsqueda por similitud coseno.
create or replace function public.buscar_faq(
  consulta    extensions.vector(768),
  p_estrategia text,
  cantidad    int default 3
)
returns table (id bigint, faq_ids text[], contenido text, similitud float)
language sql stable
set search_path = public, extensions
as $$
  select c.id, c.faq_ids, c.contenido, 1 - (c.embedding <=> consulta) as similitud
  from public.faq_chunks c
  where c.estrategia = p_estrategia
  order by c.embedding <=> consulta
  limit cantidad;
$$;

revoke execute on function public.buscar_faq(extensions.vector, text, int) from public, anon, authenticated;
