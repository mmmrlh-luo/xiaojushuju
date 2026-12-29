#!/usr/bin/env python3
"""
电士多日报看板更新脚本（支持日报 + 月报混排）
功能：
  1. 从日报产出目录复制「运营日报_YYYY-MM-DD.html」到看板 reports/ 目录
  2. 从月报产出目录复制「运营月报_YYYY-MM.html」到看板 reports/ 目录
  3. 重新扫描生成 data.json 索引（月报按"月末位置"插入日报列表之间）
  4. 输出更新摘要

用法：
  python update_dashboard.py [--source 日报目录] [--monthly-source 月报目录] [--target 看板目录]

  默认：
    日报来源 = daily_report_system/outputs/
    月报来源 = D:/workbuddy/小桔周报/outputs/monthly/
    看板目录 = 当前脚本所在 dashboard 目录

月报排序规则：
  10月月报排在 10月最后一天(10-31)之后、11-01 之前
  实现方式：月报 sort_date = 该月最后一天 + ".5"
"""

import os
import sys
import json
import re
import shutil
import calendar
from datetime import datetime
from pathlib import Path

# ===== 配置 =====
SCRIPT_DIR = Path(__file__).resolve().parent
DASHBOARD_DIR = SCRIPT_DIR
REPORTS_DIR = DASHBOARD_DIR / "reports"
DATA_JSON = DASHBOARD_DIR / "data.json"

# 日报产出目录（默认）
# Windows 旧路径保留；Mac 迁移后（2026-12-29 固化）自动指向电士多日报包 outputs/
if sys.platform == 'win32':
    DEFAULT_SOURCE = Path("C:/Users/TXair/WorkBuddy/2026-06-16-22-56-28/daily_report_system/outputs")
else:
    DEFAULT_SOURCE = Path(__file__).resolve().parents[1] / "02_dianshiduo_report_Mac" / "outputs"
# 月报产出目录（默认，Mac 上不存在时扫描自动跳过）
DEFAULT_MONTHLY_SOURCE = Path("D:/workbuddy/小桔周报/outputs/monthly")

WEEKDAY_MAP = ['一', '二', '三', '四', '五', '六', '日']


def parse_args():
    """解析命令行参数"""
    source = DEFAULT_SOURCE
    monthly_source = DEFAULT_MONTHLY_SOURCE
    target = str(DASHBOARD_DIR)

    args = sys.argv[1:]
    i = 0
    while i < len(args):
        if args[i] == '--source' and i + 1 < len(args):
            source = Path(args[i + 1])
            i += 2
        elif args[i] == '--monthly-source' and i + 1 < len(args):
            monthly_source = Path(args[i + 1])
            i += 2
        elif args[i] == '--target' and i + 1 < len(args):
            target = Path(args[i + 1])
            i += 2
        else:
            i += 1

    return source, monthly_source, target


def month_last_day(ym):
    """'2026-10' -> '2026-10-31'（该月最后一天）"""
    y, m = map(int, ym.split('-'))
    return '{:04d}-{:02d}-{:02d}'.format(y, m, calendar.monthrange(y, m)[1])


def scan_reports_dir(directory):
    """
    扫描目录中的日报 + 月报 HTML，返回 {key: (type, date_str, label, filename)}
    key 用于去重：日报用 'd:YYYY-MM-DD'，月报用 'm:YYYY-MM'
    """
    reports = {}
    daily_pattern = re.compile(r'运营日报_(\d{4}-\d{2}-\d{2})\.html$')
    # 月报：文件名含"月报"，提取 4位年 + 1-2位月，兼容多种命名
    #   如 运营月报_2026-11.html / 小桔运营月报-2026年11月.html
    ym_pattern = re.compile(r'(\d{4})[年\-_/](\d{1,2})')

    if not directory.exists():
        return reports

    for f in directory.iterdir():
        if not f.is_file():
            continue
        m = daily_pattern.match(f.name)
        if m:
            d = m.group(1)
            reports['d:' + d] = ('daily', d, d, f.name)
            continue
        # 月报识别
        if '月报' in f.name:
            m = ym_pattern.search(f.name)
            if m:
                y = int(m.group(1))
                mm = int(m.group(2))
                if 1 <= mm <= 12:
                    ym = '{:04d}-{:02d}'.format(y, mm)
                    label = '{}月'.format(mm)
                    reports['m:' + ym] = ('monthly', ym, label, f.name)

    return reports


def generate_data_json():
    """扫描 reports/ 目录，生成 data.json（日报+月报混排，按 sort_date 降序）"""
    if not REPORTS_DIR.exists():
        REPORTS_DIR.mkdir(parents=True)

    existing = scan_reports_dir(REPORTS_DIR)

    report_list = []
    for key, (rtype, date_str, label, filename) in existing.items():
        if rtype == 'daily':
            try:
                dt = datetime.strptime(date_str, '%Y-%m-%d')
                weekday = WEEKDAY_MAP[dt.weekday()]
            except ValueError:
                continue
            report_list.append({
                'date': date_str,
                'file': filename,
                'type': 'daily',
                'weekday': weekday,
                'sort_date': date_str,
            })
        else:  # monthly
            report_list.append({
                'date': date_str,
                'file': filename,
                'type': 'monthly',
                'label': label,
                'sort_date': month_last_day(date_str) + '.5',
            })

    # 按 sort_date 降序（最新在前），月报排在该月末之后、下月初之前
    report_list.sort(key=lambda r: r['sort_date'], reverse=True)

    daily_count = sum(1 for r in report_list if r['type'] == 'daily')
    monthly_count = sum(1 for r in report_list if r['type'] == 'monthly')

    data = {
        'reports': report_list,
        'last_updated': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        'total': len(report_list),
        'daily_count': daily_count,
        'monthly_count': monthly_count,
    }

    with open(DATA_JSON, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

    return len(report_list), daily_count, monthly_count


def update_dashboard(source_dir, monthly_source_dir):
    """核心逻辑：从 source 复制新日报、从 monthly_source 复制新月报到 reports/"""

    if not REPORTS_DIR.exists():
        REPORTS_DIR.mkdir(parents=True)

    # 扫描来源目录（日报 + 月报）
    source_reports = scan_reports_dir(source_dir)
    monthly_reports = scan_reports_dir(monthly_source_dir)

    # 合并来源（月报来源优先级高于日报来源，实际不冲突）
    all_source = dict(source_reports)
    for k, v in monthly_reports.items():
        all_source[k] = v

    # 扫描目标目录（已有）
    existing_reports = scan_reports_dir(REPORTS_DIR)

    # 找出需要新增的
    new_count = 0
    new_items = []

    for key, (rtype, date_str, label, filename) in sorted(all_source.items()):
        if key not in existing_reports:
            src_path = (monthly_source_dir if rtype == 'monthly' else source_dir) / filename
            if not src_path.exists():
                continue
            dst_path = REPORTS_DIR / filename
            shutil.copy2(src_path, dst_path)
            new_count += 1
            tag = label if rtype == 'monthly' else date_str
            new_items.append(tag)
            print(f"[COPY] {filename}")

    # 重新生成索引
    total, daily_count, monthly_count = generate_data_json()

    # 输出摘要
    print(f"\n{'='*50}")
    print(f"看板更新完成")
    print(f"  日报来源: {source_dir}")
    print(f"  月报来源: {monthly_source_dir}")
    print(f"  目标目录: {REPORTS_DIR}")
    print(f"  新增: {new_count} 份")
    print(f"  总计: {total} 份（日报 {daily_count} + 月报 {monthly_count}）")

    if new_items:
        print(f"  新增内容: {', '.join(new_items)}")

    print(f"  data.json 已更新: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"{'='*50}")

    return new_count


def main():
    source_dir, monthly_source_dir, target_dir = parse_args()

    # 如果指定了 --target，更新路径
    global DASHBOARD_DIR, REPORTS_DIR, DATA_JSON
    if target_dir != str(DASHBOARD_DIR):
        DASHBOARD_DIR = Path(target_dir)
        REPORTS_DIR = DASHBOARD_DIR / "reports"
        DATA_JSON = DASHBOARD_DIR / "data.json"

    print(f"电士多日报看板更新（日报 + 月报）")
    print(f"  日报来源: {source_dir}")
    print(f"  月报来源: {monthly_source_dir}")
    print(f"  看板目录: {DASHBOARD_DIR}")
    print()

    new_count = update_dashboard(source_dir, monthly_source_dir)

    return 0 if new_count >= 0 else 1


if __name__ == '__main__':
    sys.exit(main())
