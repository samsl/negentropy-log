from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from datetime import datetime
from typing import Any

from alembic import command as alembic_command
from alembic.config import Config as AlembicConfig
from sqlalchemy import select

from app.config import BASE_DIR, get_settings
from app.connectors import (
    APPLE_HEALTH_SOURCE,
    DOUBAN_SOURCE,
    DOUYIN_SOURCE,
    DSH_SOURCE,
    DUOLINGO_SOURCE,
    INFUSE_SOURCE,
    LEETCODE_SOURCE,
    PSN_SOURCE,
    TRAKT_SOURCE,
    XIAOHONGSHU_SOURCE,
    get_normalizer,
)
from app.connectors.base import ConnectorError
from app.connectors.trakt import authorize_device
from app.db import SessionLocal
from app.models import SourceAccount
from app.services.apple_health_import import import_apple_health
from app.services.derived import get_postprocessor
from app.services.douyin_import import import_douyin
from app.services.duolingo_report import build_duolingo_year_summary
from app.services.infuse_import import import_infuse_local
from app.services.ingestion import replay_raw_records
from app.services.obsidian_export import export_obsidian_dashboard
from app.services.sync import (
    SyncConfigError,
    SyncOptionError,
    UnsupportedSourceError,
    sync_source,
)
from app.services.xiaohongshu_import import import_xiaohongshu


def _run_migrations() -> None:
    settings = get_settings()
    config = AlembicConfig(str(BASE_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BASE_DIR / "migrations"))
    config.set_main_option(
        "sqlalchemy.url", settings.database_url.replace("%", "%%")
    )
    alembic_command.upgrade(config, "head")


def _print_json(payload: Any) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))


def _cmd_init_db(_args: argparse.Namespace) -> int:
    _run_migrations()
    print("数据库迁移完成")
    return 0


def _cmd_auth(args: argparse.Namespace) -> int:
    settings = get_settings()
    if args.source != TRAKT_SOURCE:
        print("错误：auth 目前只支持 trakt。", file=sys.stderr)
        return 2
    client_id = (settings.trakt_client_id or "").strip()
    if not client_id:
        print("配置错误：TRAKT_CLIENT_ID is not configured", file=sys.stderr)
        return 2
    try:
        authorize_device(
            client_id,
            client_secret=settings.trakt_client_secret,
            on_code=lambda data: print(
                f"打开 {data.get('verification_url')}，输入代码 {data.get('user_code')}",
                flush=True,
            ),
        )
    except ConnectorError as exc:
        print(f"授权失败：{exc}", file=sys.stderr)
        return 1
    print("Trakt 授权完成。")
    return 0


def _cmd_sync(args: argparse.Namespace) -> int:
    settings = get_settings()
    if args.all_years and args.source != LEETCODE_SOURCE:
        print(
            "错误：--all-years 目前只支持 leetcode。",
            file=sys.stderr,
        )
        return 2

    session = SessionLocal()
    try:
        outcome = sync_source(
            session,
            source=args.source,
            username=args.username,
            all_years=args.all_years,
            triggered_by="cli",
            settings=settings,
        )
    except (SyncConfigError, SyncOptionError, UnsupportedSourceError) as exc:
        print(f"配置错误：{exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001 - CLI reports all failures to the user
        print(f"同步失败：{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    finally:
        session.close()

    _print_json(
        {
            "status": outcome.status,
            "run_id": outcome.run_id,
            "account_id": outcome.account_id,
            "counts": outcome.counts,
        }
    )
    return 0


def _cmd_import(args: argparse.Namespace) -> int:
    settings = get_settings()
    session = SessionLocal()
    try:
        if args.source == DOUYIN_SOURCE:
            outcome = import_douyin(
                session,
                path=args.path,
                archive_dir=args.archive_dir,
                triggered_by="cli",
                timezone_name=settings.timezone,
                settings=settings,
            )
        elif args.source == XIAOHONGSHU_SOURCE:
            outcome = import_xiaohongshu(
                session,
                path=args.path,
                archive_dir=args.archive_dir,
                triggered_by="cli",
                timezone_name=settings.timezone,
                settings=settings,
            )
        elif args.source == INFUSE_SOURCE:
            outcome = import_infuse_local(
                session,
                path=args.path,
                archive_dir=args.archive_dir,
                triggered_by="cli",
                timezone_name=settings.timezone,
                settings=settings,
            )
        else:
            outcome = import_apple_health(
                session,
                path=args.path,
                archive_dir=args.archive_dir,
                triggered_by="cli",
                timezone_name=settings.timezone,
            )
    except FileNotFoundError as exc:
        print(f"文件错误：{exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001 - CLI reports all failures to the user
        print(f"导入失败：{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    finally:
        session.close()

    _print_json(
        {
            "status": outcome.status,
            "run_id": outcome.run_id,
            "account_id": outcome.account_id,
            "counts": outcome.counts,
        }
    )
    return 0


def _cmd_replay(args: argparse.Namespace) -> int:
    settings = get_settings()
    session = SessionLocal()
    try:
        account = session.scalar(
            select(SourceAccount)
            .where(SourceAccount.source == args.source)
            .order_by(SourceAccount.id)
            .limit(1)
        )
        if account is None:
            print(
                f"错误：没有找到 source={args.source} 的账号，请先同步一次。",
                file=sys.stderr,
            )
            return 2
        account_id = account.id
        account_source = account.source
        account_site = account.site
        normalizer = get_normalizer(account.source, account.site)
        counts = replay_raw_records(
            session,
            account_id=account_id,
            normalizer=normalizer,
            tz=settings.tzinfo,
        )
        derived = 0
        postprocessor = get_postprocessor(account_source)
        if postprocessor is not None:
            derived = postprocessor(session, account_id)
            session.commit()
    except Exception as exc:  # noqa: BLE001 - CLI reports all failures to the user
        print(f"重放失败：{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    finally:
        session.close()

    _print_json(
        {
            "account_id": account_id,
            "source": account_source,
            "site": account_site,
            "metrics_upserted": counts.metrics,
            "events_upserted": counts.events,
            "derived_metrics_upserted": derived,
        }
    )
    return 0


def _cmd_report(args: argparse.Namespace) -> int:
    settings = get_settings()
    year = args.year or datetime.now(settings.tzinfo).year
    session = SessionLocal()
    try:
        if args.source == DUOLINGO_SOURCE:
            summary = build_duolingo_year_summary(session, year=year)
        else:  # pragma: no cover - argparse restricts the choices
            print(f"错误：暂不支持 source={args.source} 的年度报告。", file=sys.stderr)
            return 2
    except Exception as exc:  # noqa: BLE001 - CLI reports all failures to the user
        print(f"统计失败：{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    finally:
        session.close()

    _print_json(asdict(summary))
    return 0


def _cmd_export(args: argparse.Namespace) -> int:
    settings = get_settings()
    now = datetime.now(settings.tzinfo)
    year = args.year or now.year
    path = args.path or settings.obsidian_dashboard_path
    if not path:
        print(
            "错误：未配置 OBSIDIAN_DASHBOARD_PATH，请用 --path 指定或先写入 .env。",
            file=sys.stderr,
        )
        return 2

    session = SessionLocal()
    try:
        summary = export_obsidian_dashboard(
            session,
            path=path,
            year=year,
            generated_at=now,
        )
    except Exception as exc:  # noqa: BLE001 - CLI reports all failures to the user
        print(f"导出失败：{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    finally:
        session.close()

    _print_json(summary)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="negentropy-log")
    subparsers = parser.add_subparsers(dest="command", required=True)

    init_db = subparsers.add_parser("init-db", help="创建 / 迁移 SQLite 数据库")
    init_db.set_defaults(func=_cmd_init_db)

    supported_sources = [LEETCODE_SOURCE, DUOLINGO_SOURCE, DSH_SOURCE, PSN_SOURCE, DOUBAN_SOURCE, TRAKT_SOURCE]
    auth = subparsers.add_parser("auth", help="授权外部数据源")
    auth.add_argument("source", choices=[TRAKT_SOURCE], help="数据源")
    auth.set_defaults(func=_cmd_auth)

    sync = subparsers.add_parser("sync", help="同步一个数据源")
    sync.add_argument("source", choices=supported_sources, help="数据源")
    sync.add_argument("--username", help="覆盖该数据源的用户名配置")
    sync.add_argument(
        "--all-years",
        action="store_true",
        help="仅对 leetcode 生效：按 activeYears 回填历年提交日历",
    )
    sync.set_defaults(func=_cmd_sync)

    replay = subparsers.add_parser("replay", help="用已保存的原始数据重放规范化")
    replay.add_argument(
        "--source",
        default=LEETCODE_SOURCE,
        choices=[
            *supported_sources,
            APPLE_HEALTH_SOURCE,
            DOUYIN_SOURCE,
            XIAOHONGSHU_SOURCE,
            INFUSE_SOURCE,
        ],
    )
    replay.set_defaults(func=_cmd_replay)

    import_parser = subparsers.add_parser("import", help="导入本地导出文件")
    import_parser.add_argument(
        "source",
        choices=[APPLE_HEALTH_SOURCE, DOUYIN_SOURCE, XIAOHONGSHU_SOURCE, INFUSE_SOURCE],
        help="数据源（Apple Health 导出文件 / 抖音作品列表 / 小红书笔记列表 xlsx / Infuse 数据库）",
    )
    import_parser.add_argument(
        "path",
        help="Apple Health export.zip / export.xml，抖音作品列表，小红书笔记列表明细表.xlsx，或 Infuse 的 com.firecore.media.meta.db",
    )
    import_parser.add_argument("--archive-dir", help="原始导出文件归档目录")
    import_parser.set_defaults(func=_cmd_import)

    report = subparsers.add_parser("report", help="打印年度统计")
    report.add_argument("source", choices=[DUOLINGO_SOURCE], help="数据源")
    report.add_argument("--year", type=int, default=None, help="年份，默认当前年")
    report.set_defaults(func=_cmd_report)

    export = subparsers.add_parser("export", help="导出数据到外部看板")
    export.add_argument("target", choices=["obsidian"], help="导出目标")
    export.add_argument("--year", type=int, default=None, help="年份，默认当前年")
    export.add_argument(
        "--path",
        help="覆盖 OBSIDIAN_DASHBOARD_PATH",
    )
    export.set_defaults(func=_cmd_export)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
