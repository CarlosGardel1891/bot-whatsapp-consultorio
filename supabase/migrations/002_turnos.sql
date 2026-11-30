-- Etapa 2: agenda de turnos. Horario local: America/Montevideo (UTC-3).
create extension if not exists btree_gist with schema extensions;

create table if not exists public.profesionales (
  id            int primary key,
  nombre        text not null,
  especialidad  text not null,   -- clinica_medica | pediatria | cardiologia | dermatologia | nutricion
  duracion_min  int  not null
);

-- Bloques semanales de atención (dia: 1 = lunes ... 6 = sábado, como isodow).
create table if not exists public.horarios_atencion (
  profesional_id int  not null references public.profesionales(id),
  dia            int  not null check (dia between 1 and 7),
  desde          time not null,
  hasta          time not null,
  primary key (profesional_id, dia, desde)
);

create table if not exists public.turnos (
  id              bigint generated always as identity primary key,
  profesional_id  int  not null references public.profesionales(id),
  inicio          timestamptz not null,
  fin             timestamptz not null,
  paciente_nombre text not null,
  paciente_dni    text not null check (paciente_dni ~ '^[0-9]{7,8}$'),
  cobertura       text not null,  -- obra social o 'particular'
  estado          text not null default 'activo' check (estado in ('activo', 'cancelado')),
  creado_en       timestamptz not null default now(),
  -- Dos turnos activos del mismo profesional no se pueden superponer.
  constraint turnos_sin_superposicion exclude using gist (
    profesional_id with =, tstzrange(inicio, fin) with &&
  ) where (estado = 'activo')
);
create index if not exists turnos_dni_idx on public.turnos (paciente_dni) where estado = 'activo';

alter table public.profesionales     enable row level security;
alter table public.horarios_atencion enable row level security;
alter table public.turnos            enable row level security;

insert into public.profesionales values
  (1, 'Dra. Laura Méndez',     'clinica_medica', 20),
  (2, 'Dr. Pablo Ríos',        'pediatria',      20),
  (3, 'Dra. Sofía Acosta',     'cardiologia',    30),
  (4, 'Dr. Martín Ferreyra',   'dermatologia',   20),
  (5, 'Lic. Carla Benítez',    'nutricion',      30)
on conflict (id) do nothing;

insert into public.horarios_atencion values
  (1, 1, '09:00', '13:00'), (1, 3, '09:00', '13:00'), (1, 5, '09:00', '13:00'),
  (2, 2, '14:00', '19:00'), (2, 4, '14:00', '19:00'),
  (3, 1, '15:00', '19:00'), (3, 4, '15:00', '19:00'),
  (4, 3, '14:00', '18:00'), (4, 6, '09:00', '12:00'),
  (5, 2, '09:00', '13:00'), (5, 5, '09:00', '13:00')
on conflict do nothing;

-- Turnos libres de una especialidad en una fecha (hora local).
create or replace function public.ver_disponibilidad(p_especialidad text, p_fecha date)
returns table (profesional text, inicio timestamptz, hora text)
language sql stable
set search_path = public
as $$
  with bloques as (
    select p.id, p.nombre, p.duracion_min,
           (p_fecha + h.desde) at time zone 'America/Montevideo' as desde,
           (p_fecha + h.hasta) at time zone 'America/Montevideo' as hasta
    from profesionales p
    join horarios_atencion h on h.profesional_id = p.id
    where p.especialidad = p_especialidad
      and h.dia = extract(isodow from p_fecha)
      and p_fecha between current_date and current_date + 30
  ), slots as (
    select b.id, b.nombre, gs as inicio, gs + make_interval(mins => b.duracion_min) as fin
    from bloques b,
         generate_series(b.desde, b.hasta - make_interval(mins => b.duracion_min), make_interval(mins => b.duracion_min)) gs
  )
  select s.nombre, s.inicio, to_char(s.inicio at time zone 'America/Montevideo', 'HH24:MI')
  from slots s
  where s.inicio > now()
    and not exists (
      select 1 from turnos t
      where t.profesional_id = s.id and t.estado = 'activo'
        and tstzrange(t.inicio, t.fin) && tstzrange(s.inicio, s.fin))
  order by s.inicio;
$$;

-- Reserva validando que el horario sea un turno libre real. Devuelve el turno o un error legible.
create or replace function public.reservar_turno(
  p_especialidad text, p_inicio timestamptz, p_nombre text, p_dni text, p_cobertura text)
returns jsonb
language plpgsql
set search_path = public
as $$
declare
  v_prof record;
  v_id bigint;
begin
  select p.* into v_prof
  from ver_disponibilidad(p_especialidad, (p_inicio at time zone 'America/Montevideo')::date) d
  join profesionales p on p.nombre = d.profesional
  where d.inicio = p_inicio
  limit 1;
  if not found then
    return jsonb_build_object('ok', false, 'error', 'Ese horario no está disponible.');
  end if;
  if exists (select 1 from turnos where paciente_dni = p_dni and estado = 'activo'
             and profesional_id = v_prof.id and inicio > now()) then
    return jsonb_build_object('ok', false, 'error', 'Ya tenés un turno activo con ese profesional.');
  end if;
  insert into turnos (profesional_id, inicio, fin, paciente_nombre, paciente_dni, cobertura)
  values (v_prof.id, p_inicio, p_inicio + make_interval(mins => v_prof.duracion_min), p_nombre, p_dni, p_cobertura)
  returning id into v_id;
  return jsonb_build_object('ok', true, 'turno_id', v_id, 'profesional', v_prof.nombre,
    'fecha_hora', to_char(p_inicio at time zone 'America/Montevideo', 'DD/MM/YYYY HH24:MI'));
exception
  when exclusion_violation then
    return jsonb_build_object('ok', false, 'error', 'Ese horario se acaba de ocupar.');
  when check_violation then
    return jsonb_build_object('ok', false, 'error', 'El DNI tiene que tener 7 u 8 números.');
end;
$$;

create or replace function public.mis_turnos(p_dni text)
returns table (turno_id bigint, profesional text, especialidad text, fecha_hora text)
language sql stable
set search_path = public
as $$
  select t.id, p.nombre, p.especialidad, to_char(t.inicio at time zone 'America/Montevideo', 'DD/MM/YYYY HH24:MI')
  from turnos t join profesionales p on p.id = t.profesional_id
  where t.paciente_dni = p_dni and t.estado = 'activo' and t.inicio > now()
  order by t.inicio;
$$;

create or replace function public.cancelar_turno(p_dni text, p_turno_id bigint)
returns jsonb
language plpgsql
set search_path = public
as $$
begin
  update turnos set estado = 'cancelado'
  where id = p_turno_id and paciente_dni = p_dni and estado = 'activo';
  if not found then
    return jsonb_build_object('ok', false, 'error', 'No encontré un turno activo con ese número para ese DNI.');
  end if;
  return jsonb_build_object('ok', true, 'turno_id', p_turno_id);
end;
$$;

revoke execute on function public.ver_disponibilidad(text, date) from public, anon, authenticated;
revoke execute on function public.reservar_turno(text, timestamptz, text, text, text) from public, anon, authenticated;
revoke execute on function public.mis_turnos(text) from public, anon, authenticated;
revoke execute on function public.cancelar_turno(text, bigint) from public, anon, authenticated;
