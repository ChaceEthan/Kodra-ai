create table students(id bigint primary key,name text,class text,fee_status text default 'Pending');
create table users(id uuid primary key,email text unique,password_hash text,role text check(role in('admin','teacher','student')));
alter table students enable row level security;
