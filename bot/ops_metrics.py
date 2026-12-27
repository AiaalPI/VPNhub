"""Report-only counters. No application imports, mutations or customer-level output."""
from __future__ import annotations

import json
from pathlib import Path

# Bot order fulfilment also inserts a payments row. Count an operation once,
# using the canonical order amount in integer kopecks, never a pending invoice.
STATS = """
WITH receipts AS (
    SELECT 'bot' AS channel, paid_at, amount_kopecks::bigint AS amount
      FROM bot_payment_orders WHERE paid_at IS NOT NULL
    UNION ALL
    SELECT 'web', paid_at, amount_kopecks
      FROM web_orders w WHERE paid_at IS NOT NULL
       AND NOT EXISTS (SELECT 1 FROM bot_payment_orders b
                       WHERE b.operation_id = w.operation_id AND b.paid_at IS NOT NULL)
    UNION ALL
    SELECT 'bot', extract(epoch from p.data AT TIME ZONE 'UTC')::numeric,
           round(p.amount::numeric * 100)::bigint
      FROM payments p
     WHERE p.status='paid' AND p.amount IS NOT NULL AND p.data IS NOT NULL
       AND NOT EXISTS (SELECT 1 FROM bot_payment_orders b
                       WHERE b.operation_id=p.id_payment AND b.paid_at IS NOT NULL)
       AND NOT EXISTS (SELECT 1 FROM web_orders w
                       WHERE w.operation_id=p.id_payment AND w.paid_at IS NOT NULL)
), active AS (
    SELECT 'tg:' || k.user_tgid::text AS owner
    FROM keys k JOIN users u ON u.tgid=k.user_tgid
    WHERE k.subscription>$3 AND NOT coalesce(u.blocked,false)
    UNION
    SELECT coalesce('tg:' || l.telegram_tgid::text, 'web:' || w.account_id)
    FROM web_subscriptions w JOIN web_accounts a ON a.id=w.account_id
    LEFT JOIN web_telegram_links l ON l.account_id=w.account_id
    LEFT JOIN users u ON u.tgid=l.telegram_tgid
    WHERE w.expires_at>$3 AND NOT a.disabled AND NOT coalesce(u.blocked,false)
)
SELECT
    (SELECT count(*) FROM users) AS tg,
    (SELECT count(*) FROM web_accounts) AS web,
    (SELECT count(*) FROM web_telegram_links) AS links,
    (SELECT count(*) FROM active) AS subscribed,
    (SELECT count(*) FROM users
      WHERE date_registered >= (to_timestamp($1::bigint) AT TIME ZONE 'UTC')
        AND date_registered < (to_timestamp($2::bigint) AT TIME ZONE 'UTC')) AS new_tg,
    (SELECT count(*) FROM web_accounts WHERE created_at >= $1 AND created_at < $2) AS new_web,
    (SELECT count(*) FROM bot_payment_orders
      WHERE paid_at IS NOT NULL AND NOT fulfilled) AS waiting,
    count(*) FILTER (WHERE paid_at >= $1 AND channel='bot') AS bot_pay,
    count(*) FILTER (WHERE paid_at >= $1 AND channel='web') AS web_pay,
    coalesce(sum(amount) FILTER (WHERE paid_at >= $1),0) AS revenue,
    count(*) AS payments_day, coalesce(sum(amount),0) AS revenue_day
FROM receipts WHERE paid_at >= $2::bigint - 86400 AND paid_at < $2
"""


def money(amount):
    rub, kopecks = divmod(abs(int(amount)), 100)
    whole = f"{rub:,}".replace(",", " ")
    return ("-" if amount < 0 else "") + f"{whole},{kopecks:02} ₽"


def business_text(row):
    return "\n".join([
        "👥 Пользователи и оплаты",
        f"Telegram {row['tg']} (+{row['new_tg']}) · сайт {row['web']} (+{row['new_web']})",
        f"Связано аккаунтов {row['links']} · с действующей подпиской {row['subscribed']}",
        f"За период {row['bot_pay'] + row['web_pay']} оплат на {money(row['revenue'])}"
        f" (бот {row['bot_pay']}, сайт {row['web_pay']})",
        f"За 24 ч до конца периода {row['payments_day']} оплат на {money(row['revenue_day'])}",
        f"Оплачено, ожидает выдачи в боте {row['waiting']}",
    ])


def read_host(now, path=Path("/sensors/health.json")):
    try:
        if path.stat().st_size > 8192:
            return {}
        data = json.loads(path.read_text())
        if not isinstance(data, dict) or not 0 <= now - int(data["at"]) <= 120:
            return {}
        return data
    except (OSError, ValueError, TypeError, KeyError, OverflowError):
        return {}


def host_results(now, data):
    if not data:
        return [("origin", False, "нет свежего замера HEL1", now),
                ("xray", False, "нет свежего замера", now),
                ("local_backup", False, "нет свежего замера", now)]
    at = int(data["at"])
    disk, mem = data.get("disk"), data.get("mem")
    resources = type(disk) is int and type(mem) is int and 0 <= disk <= 100 and 0 <= mem <= 100
    profiles, tcp = data.get("active"), data.get("connections")
    valid = type(profiles) is int and type(tcp) is int and profiles >= 0 and tcp >= 0
    age = now - data["dump"] if type(data.get("dump")) is int else -1
    listeners = data.get("listening") is True
    return [
        ("origin", resources and disk < 90 and mem < 95,
         f"занято диска {disk}%, памяти {mem}%" if resources else "нет данных", at),
        ("xray", valid and listeners,
         (f"TCP сейчас {tcp}, профилей за 5 мин {profiles}" if valid else "неполные данные XUI")
         + ("" if listeners else ", проверить порты"), at),
        ("local_backup", 0 <= age < 26*3600,
         f"возраст файла {age / 3600:.1f} ч" if age >= 0 else "файл недоступен", at),
    ]


def period_text(data, start, end):
    windows = data.get("windows")
    sample = windows.get(str(int(start))) if isinstance(windows, dict) else None
    if not isinstance(sample, dict) or not all(type(sample.get(k)) is int and sample[k] >= 0
            for k in ("peak", "new", "samples", "gaps")):
        return "📶 За период нет замеров соединений."
    partial = sample["gaps"] or sample["samples"] * 33 < end - start
    peak = sample.get("peak_profiles")
    profiles = f"Максимум активных профилей за 5 мин — {peak}.\n" if type(peak) is int else ""
    return (f"📶 За период замечено новых TCP-соединений {sample['new']}, пик {sample['peak']}.\n"
            f"{profiles}Замеров {sample['samples']}" + (" (неполный период)" if partial else "")
            + ". Короткие соединения между замерами могут не учитываться.")
