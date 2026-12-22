import postgres from "postgres";

// One pool per process; reused across dev hot reloads.
const g = globalThis as unknown as { __sql?: postgres.Sql };

export const sql =
  g.__sql ??
  postgres(process.env.DATABASE_URL ?? "postgres://tree:tree_local_only@127.0.0.1:5434/tree", {
    max: 10,
    // Return DATE columns as "YYYY-MM-DD" strings so no timezone shifts creep in.
    types: { date: { to: 1082, from: [1082], serialize: (x: string) => x, parse: (x: string) => x } },
  });

if (process.env.NODE_ENV !== "production") g.__sql = sql;
