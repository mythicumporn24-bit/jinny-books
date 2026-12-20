"""Command line tools:  python -m app.cli <command>

  init-db                 create tables
  create-owner NAME       create the owner account and print the link code
  run-weekly              send the Monday reports now
  run-daily               run the daily jobs now (recurring, overdue, 50 ทวิ, deadlines)
  backup                  zip the SQLite database + files into data/backups/
  discord-register        register Discord slash commands
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import zipfile
from pathlib import Path

from .config import BASE_DIR, settings


def _session():
    from .db import SessionLocal, init_db
    init_db()
    return SessionLocal()


def cmd_init_db(args) -> int:
    from .db import init_db
    init_db()
    print("database ready")
    return 0


def cmd_create_owner(args) -> int:
    from . import models as m
    from . import services as svc
    db = _session()
    try:
        svc.get_company(db)
        u = svc.add_user(db, None, args.name, m.OWNER, lang=args.lang)
        db.commit()
        print(f"Owner '{u.display_name}' created. Link code: {u.link_code}")
        print(f"Send 'link {u.link_code}' to the bot in a private chat.")
        return 0
    finally:
        db.close()


def _run(fn_name: str) -> int:
    from . import scheduler
    db = _session()
    try:
        out = getattr(scheduler, fn_name)(db, scheduler.today_bkk())
        db.commit()
        print(json.dumps(out, default=str))
        return 0
    finally:
        db.close()


def cmd_backup(args) -> int:
    out_dir = Path(args.out) if args.out else BASE_DIR / "data" / "backups"
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / f"noonbooks-{dt.datetime.now():%Y%m%d-%H%M%S}.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        url = settings.database_url
        if url.startswith("sqlite:///"):
            dbp = Path(url.replace("sqlite:///", ""))
            if dbp.exists():
                import sqlite3
                tmp = out_dir / ".snapshot.db"
                src, dst = sqlite3.connect(dbp), sqlite3.connect(tmp)
                with dst:
                    src.backup(dst)  # consistent copy even while the app runs
                src.close()
                dst.close()
                z.write(tmp, "books.db")
                tmp.unlink()
        else:
            print("Not SQLite: back up the database with pg_dump; only files are zipped.", file=sys.stderr)
        fdir = settings.files_dir
        if fdir.exists():
            for p in fdir.rglob("*"):
                if p.is_file():
                    z.write(p, Path("files") / p.relative_to(fdir))
    print(target)
    return 0


def cmd_discord_register(args) -> int:
    try:
        from .channels import discord
    except ImportError:
        print("Discord channel not available", file=sys.stderr)
        return 1
    if not hasattr(discord, "register_commands"):
        print("Discord channel has no register_commands()", file=sys.stderr)
        return 1
    print(json.dumps(discord.register_commands(), default=str, ensure_ascii=False))
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m app.cli", description="NoonBooks admin tools")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init-db").set_defaults(fn=cmd_init_db)
    co = sub.add_parser("create-owner")
    co.add_argument("name")
    co.add_argument("--lang", default="th", choices=["th", "en"])
    co.set_defaults(fn=cmd_create_owner)
    sub.add_parser("run-weekly").set_defaults(fn=lambda a: _run("run_weekly_reports"))
    sub.add_parser("run-daily").set_defaults(fn=lambda a: _run("run_daily"))
    b = sub.add_parser("backup")
    b.add_argument("--out", default="")
    b.set_defaults(fn=cmd_backup)
    sub.add_parser("discord-register").set_defaults(fn=cmd_discord_register)
    args = p.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
