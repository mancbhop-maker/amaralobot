import asyncio
import time
from datetime import datetime
from zoneinfo import ZoneInfo


from aiogram import F, Router, types
from aiogram.filters import Command
from aiogram.utils.keyboard import InlineKeyboardBuilder

from .parse import is_task_message, extract_id_value, extract_block_codes

MOSCOW_TZ = ZoneInfo("Europe/Moscow")
router = Router()

# tenant_id -> (expires_ts, cfg_json)
_TENANT_CFG_CACHE: dict[int, tuple[float, dict]] = {}

# === Analytics / site API ===
import os
import aiohttp

def _site_cfg() -> tuple[str, str]:
    base = (os.getenv("ADMIN_API_BASE") or "").rstrip("/")
    token = (os.getenv("BOT_API_TOKEN") or "").strip()
    return base, token

_HTTP: aiohttp.ClientSession | None = None


async def _http() -> aiohttp.ClientSession:
    global _HTTP
    if _HTTP is None or _HTTP.closed:
        timeout = aiohttp.ClientTimeout(total=5)
        _HTTP = aiohttp.ClientSession(timeout=timeout)
    return _HTTP


def _site_dt_str() -> str:
    return datetime.now(MOSCOW_TZ).strftime("%Y-%m-%d %H:%M:%S")

async def log_task_event(
    tenant_id: int,
    task_id: int,
    action: str,  # "found" | "notfound"
    acted_by_tg_id: int,
    meta: dict | None = None,
):
    admin_api_base, bot_api_token = _site_cfg()
    if not admin_api_base or not bot_api_token:
        return

    url = f"{admin_api_base}/api/bot/task/event"
    payload = {
        "tenant_id": tenant_id,
        "task_id": task_id,
        "action": action,
        "acted_by_tg_id": acted_by_tg_id,
        "acted_at": _site_dt_str(),
        "meta": meta or {},
    }

    try:
        s = await _http()
        async with s.post(
            url,
            json=payload,
            headers={"Authorization": f"Bearer {bot_api_token}"},
        ) as resp:
            await resp.read()
    except Exception:
        return


def now_date_str() -> str:
    return datetime.now(MOSCOW_TZ).strftime("%d.%m.%Y")


def now_dt_str() -> str:
    return datetime.now(MOSCOW_TZ).strftime("%d.%m.%Y %H:%M")


def build_kb(task_id: int, block_code: str) -> types.InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text="✅ Найдено", callback_data=f"f:{task_id}:{block_code}")
    b.button(text="❌ Не найдено", callback_data=f"n:{task_id}:{block_code}")
    b.adjust(2)
    return b.as_markup()


def split_long(text: str, limit: int = 3500) -> list[str]:
    if len(text) <= limit:
        return [text]
    out, cur = [], []
    cur_len = 0
    for line in text.splitlines():
        add = len(line) + 1
        if cur and cur_len + add > limit:
            out.append("\n".join(cur))
            cur = [line]
            cur_len = add
        else:
            cur.append(line)
            cur_len += add
    if cur:
        out.append("\n".join(cur))
    return out


def tenant_config_cached(api, tenant_id: int, ttl: int = 60) -> dict:
    now = time.time()
    exp, cfg = _TENANT_CFG_CACHE.get(tenant_id, (0.0, {}))
    if cfg and exp > now:
        return cfg

    r = api.tenant_config(tenant_id)
    j = r.get("json") or {}
    if r.get("status") == 200 and j.get("ok"):
        _TENANT_CFG_CACHE[tenant_id] = (now + ttl, j)
    return j


async def find_row_any_tab(gs, sheet_id: str, blocks: list[dict], col_id: int, id_value: str):
    """
    Parallel scan with limited concurrency.
    blocks: list of {block_code, sheet_tab}
    returns: (sheet_tab, row) | (None, None)
    """
    sem = asyncio.Semaphore(4)

    async def _one(tab: str):
        async with sem:
            row = await asyncio.to_thread(gs.find_row, sheet_id, tab, col_id, id_value)
            return tab, row

    tabs: list[str] = []
    for b in blocks:
        tab = b.get("sheet_tab")
        if tab:
            tabs.append(tab)

    if not tabs:
        return None, None

    results = await asyncio.gather(*[_one(t) for t in tabs], return_exceptions=True)
    for r in results:
        if isinstance(r, Exception):
            continue
        tab, row = r
        if row:
            return tab, row
    return None, None


def _render_status_text(original_text: str, fio: str, action: str) -> str:
    status_emoji = "✅" if action == "f" else "❌"
    time_str = now_dt_str()
    status_line = f"{status_emoji} {fio} {time_str}"

    if original_text.startswith(("✅", "❌")):
        lines = original_text.split("\n")
        lines[0] = status_line
        return "\n".join(lines)

    return status_line + "\n\n" + original_text


def register_handlers(dp, cfg, api, gs, superadmin_ids: set[int]):
    dp.include_router(router)

    @router.message(Command("start"))
    async def start(m: types.Message):
        tg_id = m.from_user.id
        r = await asyncio.to_thread(api.user_tenant, tg_id)
        if r.get("status") != 200 or not (r.get("json") or {}).get("ok"):
            await m.reply("❌ Доступ запрещен. Добавьте tg_id в сотрудники своего ЛО.")
            return
        await m.reply("✅ Бот активен. Отправляйте задания.")

    @router.message(Command("myid"))
    async def myid(m: types.Message):
        await m.reply(f"Ваш Telegram ID: {m.from_user.id}")

    @router.message(F.text | F.photo)
    async def handle_task(m: types.Message):
        text = m.text or m.caption or ""
        if not is_task_message(text):
            return

        tg_id = m.from_user.id

        # Быстрый ответ пользователю в ЛС, а всё тяжелое делаем после.
        ack_msg = await m.reply("✅ Принято. Отправляю по блокам…")

        async def _bg_send():
            try:
                ut = await asyncio.to_thread(api.user_tenant, tg_id)
                data = ut.get("json") or {}
                if ut.get("status") != 200 or not data.get("ok"):
                    err = data.get("error") or "access_denied"
                    if err == "not_found":
                        await ack_msg.edit_text("❌ Доступ запрещен. Ваш tg_id не добавлен в сотрудники ЛО.")
                    else:
                        await ack_msg.edit_text(f"❌ Доступ запрещен ({err}).")
                    return

                tenant = data.get("tenant") or {}
                tenant_id = tenant.get("tenant_id")
                if not tenant_id:
                    await ack_msg.edit_text("❌ В ответе сайта нет tenant_id (ожидаю tenant.tenant_id).")
                    return
                tenant_id = int(tenant_id)

                tcj = await asyncio.to_thread(tenant_config_cached, api, tenant_id)
                if not tcj.get("ok"):
                    await ack_msg.edit_text("❌ Не удалось получить конфиг ЛО.")
                    return

                tenant_obj = tcj.get("tenant") or {}
                sheet_id = (tenant_obj.get("sheet_id") or "").strip()
                if not sheet_id:
                    await ack_msg.edit_text("❌ В ЛО не задан Sheet ID.")
                    return

                blocks_list = tcj.get("blocks") or []
                blocks = {b["block_code"]: b for b in blocks_list if "block_code" in b}

                cols = tcj.get("columns") or {}
                col_id = int(cols.get("col_id", 1))

                id_value = extract_id_value(text)
                if not id_value:
                    await ack_msg.edit_text("❌ Не найден ID (строка с '/').")
                    return

                created = await asyncio.to_thread(api.task_create, tenant_id, id_value, tg_id, sheet_id)
                if created.get("status") != 200 or not (created.get("json") or {}).get("ok"):
                    await ack_msg.edit_text("❌ Не удалось создать task.")
                    return
                task_id = int(created["json"]["task_id"])

                photo = m.photo[-1] if m.photo else None
                all_codes = extract_block_codes(text)

                block_to_lines: dict[str, list[str]] = {}
                for c in all_codes:
                    bc = c.split(".")[0]
                    if bc in blocks:
                        block_to_lines.setdefault(bc, []).append(c)

                if not block_to_lines:
                    await ack_msg.edit_text("❌ Нет подходящих блоков по конфигу ЛО.")
                    return

                lines_all = text.strip().splitlines()
                header = "\n".join(lines_all[:2]) if len(lines_all) >= 2 else text.strip()

                async def send_one_block(bc: str, lines: list[str]):
                    binfo = blocks[bc]
                    chat_id = int(binfo["chat_id"])

                    base_text = header + "\n" + "\n".join(lines)
                    parts = split_long(base_text)

                    for i, part in enumerate(parts, start=1):
                        kb = build_kb(task_id, bc) if i == len(parts) else None
                        if photo and i == 1:
                            await m.bot.send_photo(
                                chat_id,
                                photo.file_id,
                                caption=part[:900],
                                reply_markup=kb,
                            )
                        else:
                            await m.bot.send_message(chat_id, part, reply_markup=kb)

                # Параллельная отправка по блокам
                await asyncio.gather(*[send_one_block(bc, lines) for bc, lines in block_to_lines.items()])

                # Не спамим вторым сообщением: просто обновим первое
                try:
                    await ack_msg.edit_text("✅ Отправлено по блокам.")
                except Exception:
                    pass

            except Exception:
                try:
                    await ack_msg.edit_text("❌ Ошибка отправки.")
                except Exception:
                    pass

        asyncio.create_task(_bg_send())

    @router.callback_query(F.data.startswith(("f:", "n:")))
    async def cb(cq: types.CallbackQuery):
        parts = (cq.data or "").split(":")
        if len(parts) < 3:
            try:
                await cq.answer("Некорректная кнопка", show_alert=True)
            except Exception:
                pass
            return

        action = parts[0]  # f / n
        task_id = int(parts[1])
        block_code = parts[2]

        # Сразу закрываем спиннер — максимально быстрый UX
        try:
            await cq.answer("")
        except Exception:
            pass

        # 1) Читаем задачу
        t = await asyncio.to_thread(api.task_get, task_id)
        tj = t.get("json") or {}
        if t.get("status") != 200 or not tj.get("ok"):
            try:
                await cq.answer("Ошибка задачи", show_alert=True)
            except Exception:
                pass
            return

        task = tj["task"]
        tenant_id = int(task["tenant_id"])

        # 2) Проверяем доступ + берём ФИО (из БД)
        ut = await asyncio.to_thread(api.user_tenant, cq.from_user.id)
        data_u = ut.get("json") or {}
        tenant_u = (data_u.get("tenant") or {})
        tenant_u_id = tenant_u.get("tenant_id")

        if ut.get("status") != 200 or not data_u.get("ok") or not tenant_u_id or int(tenant_u_id) != tenant_id:
            try:
                await cq.answer("Нет доступа", show_alert=True)
            except Exception:
                pass
            return

        fio = (data_u.get("fio") or "").strip() or (cq.from_user.first_name or "Пользователь")

        # 3) МГНОВЕННО редактируем сообщение в группе (без ожидания Sheets)
        try:
            original_text = cq.message.caption if cq.message.caption else (cq.message.text or "")
            new_text = _render_status_text(original_text, fio, action)
            kb = build_kb(task_id, block_code)

            if cq.message.photo:
                await cq.message.edit_caption(caption=new_text[:900], reply_markup=kb)
            else:
                await cq.message.edit_text(text=new_text, reply_markup=kb)
        except Exception:
            pass

        # 3.1) Логирование события в аналитику (в фоне)
        action_str = "found" if action == "f" else "notfound"
        meta = {
            "block_code": block_code,
            "chat_id": cq.message.chat.id if cq.message else None,
            "message_id": cq.message.message_id if cq.message else None,
        }
        asyncio.create_task(
            log_task_event(
                tenant_id=tenant_id,
                task_id=task_id,
                action=action_str,
                acted_by_tg_id=cq.from_user.id,
                meta=meta,
            )
        )


        # 4) Sheets обновляем в фоне
        async def _bg_commit():
            try:
                tcj = await asyncio.to_thread(tenant_config_cached, api, tenant_id)
                if not tcj.get("ok"):
                    return

                cols = tcj.get("columns") or {}
                status_map = tcj.get("status_map") or {}

                status_text = status_map.get("found") if action == "f" else status_map.get("notfound")
                if not status_text:
                    status_text = "Найдено" if action == "f" else "Не найдено"

                sheet_id = task["sheet_id"]
                id_value = task["id_value"]
                blocks_list = tcj.get("blocks") or []

                # tab по block_code
                tab = None
                for b in blocks_list:
                    if b.get("block_code") == block_code:
                        tab = b.get("sheet_tab")
                        break

                col_id = int(cols.get("col_id", 1))

                found_tab = None
                found_row = None

                # 1) сначала пробуем вкладку текущего блока
                if tab:
                    r = await asyncio.to_thread(gs.find_row, sheet_id, tab, col_id, id_value)
                    if r:
                        found_tab, found_row = tab, r

                # 2) если не нашли — ищем по всем вкладкам ЛО
                if not found_row:
                    found_tab, found_row = await find_row_any_tab(gs, sheet_id, blocks_list, col_id, id_value)

                # 3) если нигде не нашли — это ок (сообщение уже обновлено)
                if not found_row or not found_tab:
                    return

                await asyncio.to_thread(
                    gs.update_status,
                    sheet_id,
                    found_tab,
                    int(found_row),
                    int(cols.get("col_status", 7)),
                    int(cols.get("col_fio", 9)),
                    int(cols.get("col_date", 11)),
                    status_text,
                    fio,
                    now_date_str(),
                )
            except Exception:
                return

        asyncio.create_task(_bg_commit())
