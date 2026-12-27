create table products(id bigint primary key,name text,price numeric);
create table orders(id bigint primary key,items jsonb,total numeric);
alter table orders enable row level security;
