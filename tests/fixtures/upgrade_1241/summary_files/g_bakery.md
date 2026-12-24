---
condensed: false
scope_id: g_bakery
updated_at: '2026-11-10T04:03:58+00:00'
version: 22
---

# Scope: g_bakery

## Directives

### [c_0000000000000062] Flour is stored in sealed bins.
- subject: storage
- source: scope=g_bakery · at=2026-11-03 14:00:50

> Flour is stored in sealed bins.

### [c_000000000000007c] Trays are washed after every batch.
- subject: 
- source: scope=g_bakery · at=2026-11-03 20:01:10

> Trays are washed after every batch.

### [c_00000000000000bf] The night shift bakes stollen.
- subject: 
- source: scope=g_bakery · at=2026-11-04 08:02:02
- ends: until=2026-12-05 · set_by=c_00000000000000bf

> The night shift bakes stollen.

### [c_00000000000000cc] Invoices carry a paper copy.
- subject: 
- source: scope=g_bakery · at=2026-11-04 11:02:13
- ends: until=2999-12-31 · set_by=c_00000000000000cc

> Invoices carry a paper copy.

### [c_00000000000000e6] Orders are written on paper.
- subject: 
- source: scope=g_bakery · at=2026-11-04 17:02:34
- ends: when="the ordering tablet is installed" · set_by=c_00000000000000e6

> Orders are written on paper.

### [c_00000000000000b2] Aprons are changed at lunch.
- subject: 
- source: scope=g_bakery · at=2026-11-04 05:01:51

> Aprons are changed at lunch.

### [c_0000000000000134] Dough rests in the cold room.
- subject: 
- source: scope=g_bakery · at=2026-11-05 00:03:19

> Dough rests in the cold room.

## Context

The flour supplier delivers on Wednesdays.
The west oven runs twenty degrees too hot.
The van holds forty crates.
