"""SQLite 连接与建表。

拆线采用软删除（rows.ripped=1），实织记录始终保留在库中；
查询进度时只统计 ripped=0 的有效行。
"""
import os
import sqlite3

from flask import current_app, g

SCHEMA = """
PRAGMA journal_mode=WAL;

CREATE TABLE IF NOT EXISTS chart (
    id          INTEGER PRIMARY KEY,
    row_no      INTEGER NOT NULL UNIQUE,
    letter      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS pieces (
    id          INTEGER PRIMARY KEY,
    name        TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS palette (
    id          INTEGER PRIMARY KEY,
    color       TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS rows (
    id          INTEGER PRIMARY KEY,
    piece_id    INTEGER NOT NULL REFERENCES pieces(id),
    row_no      INTEGER NOT NULL,
    color       TEXT NOT NULL,
    ripped      INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
-- 同一袖片同一行号只允许有一条有效（未拆）记录，拆掉的历史记录仍保留。
CREATE UNIQUE INDEX IF NOT EXISTS ux_active_row
    ON rows(piece_id, row_no) WHERE ripped = 0;

CREATE TABLE IF NOT EXISTS schemes (
    id          INTEGER PRIMARY KEY,
    kind        TEXT NOT NULL CHECK (kind IN ('trial','adopted')),
    status      TEXT NOT NULL CHECK (status IN ('active','superseded')),
    mapping     TEXT NOT NULL,          -- JSON: 字母 -> 颜色
    palette     TEXT NOT NULL,          -- JSON: 试算/采用时的可用色快照
    cost_left   INTEGER NOT NULL,
    cost_right  INTEGER NOT NULL,
    total_cost  INTEGER NOT NULL,
    created_at  TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS adoption_logs (
    id          INTEGER PRIMARY KEY,
    result      TEXT NOT NULL CHECK (result IN ('accepted','rejected')),
    reason      TEXT,
    mapping     TEXT NOT NULL,          -- JSON
    palette     TEXT NOT NULL,          -- JSON
    created_at  TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS rip_logs (
    id          INTEGER PRIMARY KEY,
    piece_id    INTEGER NOT NULL REFERENCES pieces(id),
    row_no      INTEGER NOT NULL,
    color       TEXT NOT NULL,
    created_at  TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

-- 字母图加长记录：每次成功凑足目标行数、重建共用字母图时留一条。
-- detail 为 JSON，保存各花带原范围/上限/实际加织遍数以及新图逐行标注，
-- 首页据此在字母图上标出“各段加了几遍”。
CREATE TABLE IF NOT EXISTS chart_extensions (
    id            INTEGER PRIMARY KEY,
    target_total  INTEGER NOT NULL,
    base_length   INTEGER NOT NULL,
    new_length    INTEGER NOT NULL,
    progress_max  INTEGER NOT NULL DEFAULT 0,
    detail        TEXT NOT NULL,          -- JSON: 方案与逐行标注
    created_at    TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
"""


def get_db():
    if "db" not in g:
        conn = sqlite3.connect(current_app.config["DATABASE"])
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        g.db = conn
    return g.db


def close_db(exc=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db(app):
    conn = sqlite3.connect(app.config["DATABASE"])
    try:
        conn.executescript(SCHEMA)
        conn.commit()
    finally:
        conn.close()
