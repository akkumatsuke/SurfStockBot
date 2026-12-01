from __future__ import annotations

from html import escape
import re
from difflib import SequenceMatcher

from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import Message, ReplyKeyboardRemove

from db import Database
from keyboards import (
    BTN_ADD_PRODUCT, BTN_ADD_STOP, BTN_ADD_SUPPLIER, BTN_ADMIN_SPOTS, BTN_ADMIN_MANAGER_PANEL, BTN_APPROVE_MANAGER,
    BTN_BLOCK_MANAGER, BTN_UNBLOCK_MANAGER, BTN_REVOKE_MANAGER, BTN_REVOKE_EMPLOYEE, BTN_MANAGE_SPOTS, BTN_DELETE_SPOT,
    BTN_GRANT_MANAGER, BTN_GRANT_EMPLOYEE, BTN_ENTER_TELEGRAM_ID, BTN_SEARCH, BTN_BACK_SEARCH, BTN_BACK_HISTORY, BTN_BACK_HISTORY_SPOTS,
    BTN_ASSIGN_SELF, BTN_BACK_ADMIN, BTN_BACK_CATALOG, BTN_BACK_EMPLOYEES, BTN_BACK_MENU,
    BTN_BACK_SPOT_DATA, BTN_BACK_SUPPLIERS, BTN_CANCEL_DELETE, BTN_CATALOG, BTN_CONFIRM_DELETE,
    BTN_DELETE_PRODUCT, BTN_DELETE_SUPPLIER, BTN_EMPLOYEE_APPROVE, BTN_EMPLOYEE_BLOCK,
    BTN_EMPLOYEE_REJECT, BTN_EMPLOYEE_UNBLOCK, BTN_EMPLOYEES, BTN_ENTER_ADMIN,
    BTN_ENTER_EMPLOYEE, BTN_ENTER_MANAGER, BTN_HISTORY, BTN_LIST, BTN_MANAGE_CATALOG,
    BTN_MANAGE_PRODUCTS, BTN_MANAGE_SUPPLIERS, BTN_MANAGER_REQUESTS, BTN_REJECT_MANAGER,
    BTN_REMOVE_STOP, BTN_REQUEST_EMPLOYEE, BTN_REQUEST_MANAGER, BTN_SKIP_ASSIGN,
    BTN_SPOT_MANAGER, BTN_SPOT_OVERVIEW, BTN_SPOT_PRODUCTS, BTN_SPOT_STAFF,
    BTN_SPOT_STOPLIST, BTN_SPOT_DATA, BTN_ADD_SPOT, BTN_SWITCH_SPOT, admin_menu,
    choice_keyboard, main_menu,
)

router = Router(name="surf-stock-handlers")


class BotStates(StatesGroup):
    waiting_supplier_name = State()
    choosing_product_supplier = State()
    waiting_product_name = State()
    choosing_stop_supplier = State()
    choosing_stop_product = State()
    choosing_catalog_supplier = State()
    choosing_delete_product_supplier = State()
    choosing_delete_product = State()
    confirming_delete_product = State()
    choosing_delete_supplier = State()
    confirming_delete_supplier = State()
    choosing_employee = State()
    choosing_manager_employee_candidate = State()
    choosing_employee_action = State()
    choosing_manager_spot = State()
    choosing_employee_spot = State()
    choosing_manager_request_spot = State()
    waiting_spot_name = State()
    choosing_spot_assign_self = State()
    choosing_manager_request = State()
    choosing_manager_request_action = State()
    choosing_history_spot = State()
    choosing_history_action = State()
    choosing_current_stop_item = State()
    choosing_admin_spot = State()
    waiting_search_query = State()
    choosing_spot_to_delete = State()
    confirming_delete_spot = State()
    choosing_admin_employee = State()
    choosing_admin_employee_candidate = State()
    choosing_admin_employee_action = State()
    waiting_employee_telegram_id = State()
    choosing_admin_manager = State()
    choosing_admin_manager_candidate = State()
    choosing_admin_manager_action = State()
    waiting_admin_manager_telegram_id = State()
    choosing_catalog_product = State()
    choosing_admin_product = State()


def display_name(user) -> str:
    return " ".join(part for part in [user.first_name, user.last_name] if part) or str(user.id)


def make_choice_map(items: list[dict], label_builder, *, id_field: str | None = None) -> dict[str, int]:
    result: dict[str, int] = {}
    for item in items:
        raw = " ".join(str(label_builder(item)).split())
        if id_field is not None:
            raw_id = item.get(id_field)
        else:
            raw_id = item.get("id", item.get("spot_id", item.get("telegram_id")))
        if raw_id is None:
            raise ValueError(f"Не найден ID для элемента выбора (поле: {id_field or 'id/spot_id/telegram_id'})")
        item_id = int(raw_id)
        label = raw if len(raw) <= 64 else f"{raw[:54]}…#{item_id}"
        if label in result:
            suffix = f" #{item_id}"
            label = f"{raw[:64-len(suffix)]}{suffix}"
        result[label] = item_id
    return result


def _normalize_search(value: str) -> str:
    value = str(value or "").casefold().replace("ё", "е")
    value = re.sub(r"[^a-zа-я0-9]+", " ", value)
    return " ".join(value.split())


def _search_score(query: str, candidate: str) -> float:
    q = _normalize_search(query)
    c = _normalize_search(candidate)
    if not q or not c:
        return 0.0
    if q == c:
        return 1.0
    if q in c:
        return 0.96 if c.startswith(q) else 0.91
    q_tokens = set(q.split())
    c_tokens = set(c.split())
    token_score = len(q_tokens & c_tokens) / max(1, len(q_tokens))
    ratio = SequenceMatcher(None, q, c).ratio()
    # Compare against individual words too, so a short typo in a long name
    # can still surface as a useful suggestion.
    word_ratio = max((SequenceMatcher(None, q, word).ratio() for word in c.split()), default=0.0)
    return max(ratio, token_score * 0.82, word_ratio * 0.88)


def make_search_items(items: list[dict], label_builder, *, id_field: str | None = None, search_builder=None) -> tuple[dict[str, int], list[dict]]:
    mapping = make_choice_map(items, label_builder, id_field=id_field)
    search_items: list[dict] = []
    used: set[str] = set()
    for item in items:
        raw = " ".join(str(label_builder(item)).split())
        raw_id = item.get(id_field) if id_field is not None else item.get("id", item.get("spot_id", item.get("telegram_id")))
        if raw_id is None:
            continue
        item_id = int(raw_id)
        label = raw if len(raw) <= 64 else f"{raw[:54]}…#{item_id}"
        if label in used:
            suffix = f" #{item_id}"
            label = f"{raw[:64-len(suffix)]}{suffix}"
        used.add(label)
        search_value = search_builder(item) if search_builder else raw
        search_items.append({"label": label, "id": item_id, "search_text": str(search_value)})
    return mapping, search_items


async def send_searchable_choices(
    message: Message,
    state: FSMContext,
    items: list[dict],
    label_builder,
    *,
    target_state: State,
    mapping_key: str,
    prompt: str,
    id_field: str | None = None,
    search_builder=None,
    back_text: str | None = BTN_BACK_MENU,
    extra_texts: list[str] | None = None,
    placeholder: str = "Выбери вариант",
    empty_text: str | None = None,
) -> None:
    if not items:
        await state.clear()
        await message.answer(empty_text or "Подходящих записей пока нет.")
        return
    mapping, search_items = make_search_items(items, label_builder, id_field=id_field, search_builder=search_builder)
    await state.update_data(
        **{
            mapping_key: mapping,
            "_search_items": search_items,
            "_search_target_state": target_state.state,
            "_search_mapping_key": mapping_key,
            "_search_back_text": back_text,
            "_search_extra_texts": list(extra_texts or []),
            "_search_prompt": prompt,
            "_search_placeholder": placeholder,
        }
    )
    await state.set_state(target_state)
    visible_labels = list(mapping)[:40]
    visible_prompt = prompt
    if len(mapping) > len(visible_labels):
        visible_prompt += f"\nПоказаны первые {len(visible_labels)} из {len(mapping)} записей. Остальные можно найти через поиск."
    await message.answer(
        visible_prompt,
        reply_markup=choice_keyboard([BTN_SEARCH] + visible_labels, back_text=back_text,
                                     extra_texts=extra_texts, placeholder=placeholder),
        parse_mode="HTML",
    )


def split_catalog_input(raw_text: str) -> list[str]:
    entries: list[str] = []
    for raw_line in str(raw_text or "").splitlines():
        line = " ".join(raw_line.split()).strip()
        line = re.sub(r"^(?:[-•*]\s*|\d+[.)]\s+)", "", line).strip()
        if line:
            entries.append(line)
    return entries


def format_batch_result(*, heading: str, supplier_name: str, created: list[str], restored: list[str],
                        duplicates: list[str], invalid: list[str], supplier_status: str | None = None,
                        extra_note: str | None = None) -> str:
    lines = [f"✅ <b>{escape(heading)}</b>", f"Поставщик: <b>{escape(supplier_name)}</b>"]
    if supplier_status:
        lines.append(escape(supplier_status))
    lines.extend([
        f"Добавлено: <b>{len(created)}</b>",
        f"Восстановлено: <b>{len(restored)}</b>",
        f"Уже было в каталоге: <b>{len(duplicates)}</b>",
    ])
    if invalid:
        lines.append(f"Не добавлено (пустое или длиннее 120 символов): <b>{len(invalid)}</b>")
    if duplicates:
        lines.append("\n<b>Пропущенные дубликаты:</b>")
        lines.extend(f"• {escape(name)}" for name in duplicates[:12])
        if len(duplicates) > 12:
            lines.append(f"• и ещё {len(duplicates) - 12}")
    if invalid:
        lines.append("\n<b>Проверь названия:</b>")
        lines.extend(f"• {escape(name[:120])}" for name in invalid[:8])
        if len(invalid) > 8:
            lines.append(f"• и ещё {len(invalid) - 8}")
    if extra_note:
        lines.append(f"\n{escape(extra_note)}")
    return "\n".join(lines)


async def get_access(db: Database, user_id: int) -> tuple[bool, bool]:
    context = await db.get_context(user_id)
    if not context or context.get("mode") not in {"manager", "employee"} or not context.get("spot_id"):
        return False, False
    role = context["mode"]
    memberships = await db.user_memberships(user_id, role=role, approved_only=True)
    valid = any(int(m["spot_id"]) == int(context["spot_id"]) for m in memberships)
    return valid, role == "manager" if valid else False


async def current_spot_id(db: Database, user_id: int) -> int | None:
    context = await db.get_context(user_id)
    if not context or context.get("mode") not in {"manager", "employee"}:
        return None
    if not context.get("spot_id"):
        return None
    return int(context["spot_id"])


async def show_entry_menu(message: Message, db: Database) -> None:
    user_id = message.from_user.id
    if user_id == db.admin_id:
        choices = [BTN_ENTER_ADMIN, BTN_ENTER_MANAGER]
        if await db.user_memberships(user_id, role="employee", approved_only=True):
            choices.append(BTN_ENTER_EMPLOYEE)
        choices.extend([BTN_REQUEST_MANAGER, BTN_REQUEST_EMPLOYEE])
        await message.answer(
            "<b>SURF STOCK</b>\n\nВыбери режим входа:",
            reply_markup=choice_keyboard(choices, back_text=None, placeholder="Выбери режим"),
            parse_mode="HTML",
        )
        return

    managers = await db.user_memberships(user_id, role="manager", approved_only=True)
    employees = await db.user_memberships(user_id, role="employee", approved_only=True)
    employee_all = await db.user_memberships(user_id, role="employee")
    if len(managers) == 1 and not employees:
        await db.set_context(user_id, "manager", int(managers[0]["spot_id"]))
        await show_menu(message, db, f"Ты вошёл как управляющий спота <b>{escape(managers[0]['spot_name'])}</b>.")
        return
    if len(employees) == 1 and not managers:
        await db.set_context(user_id, "employee", int(employees[0]["spot_id"]))
        await show_menu(message, db, f"Ты вошёл как сотрудник спота <b>{escape(employees[0]['spot_name'])}</b>.")
        return
    choices: list[str] = []
    if managers:
        choices.append(BTN_ENTER_MANAGER)
    if employees:
        choices.append(BTN_ENTER_EMPLOYEE)
    choices.extend([BTN_REQUEST_EMPLOYEE, BTN_REQUEST_MANAGER])
    pending = any(m["status"] == "pending" for m in employee_all)
    intro = "<b>SURF STOCK</b>\n\nВыбери режим или отправь заявку на доступ."
    if pending:
        intro += "\n\nТвоя заявка сотрудника ожидает подтверждения управляющим."
    elif any(m["status"] == "blocked" for m in employee_all) and not employees:
        intro += "\n\nДоступ сотрудника заблокирован."
    await message.answer(intro, reply_markup=choice_keyboard(choices, back_text=None, placeholder="Выбери действие"), parse_mode="HTML")


async def show_menu(message: Message, db: Database, intro: str | None = None) -> None:
    user_id = message.from_user.id
    context = await db.get_context(user_id)
    if context and context.get("mode") == "admin" and user_id == db.admin_id:
        await message.answer(intro or "<b>Панель администратора Surf Stock</b>", reply_markup=admin_menu(), parse_mode="HTML")
        return
    allowed, is_manager = await get_access(db, user_id)
    if not allowed:
        await show_entry_menu(message, db)
        return
    is_admin = user_id == db.admin_id
    spot = await db.get_spot(int(context["spot_id"]))
    label = f"\nСпот: <b>{escape(spot['name'])}</b>" if spot else ""
    text = intro or "<b>SURF STOCK</b>\n\nВыбери нужное действие на клавиатуре внизу экрана."
    if not intro:
        text += label
    await message.answer(text, reply_markup=main_menu(is_manager, is_admin=is_admin), parse_mode="HTML")


async def manager_message_access(message: Message, db: Database) -> bool:
    allowed, is_manager = await get_access(db, message.from_user.id)
    if not allowed:
        await message.answer("Сначала войди в подтверждённый спот через /start.")
        return False
    if not is_manager:
        await message.answer("Эта функция доступна только управляющему выбранного спота.")
        return False
    return True


async def admin_message_access(message: Message, db: Database) -> bool:
    context = await db.get_context(message.from_user.id)
    if message.from_user.id != db.admin_id or not context or context.get("mode") != "admin":
        await message.answer("Эта функция доступна только в режиме администратора.")
        return False
    return True


async def show_catalog_management_menu(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer("⚙️ <b>Управление каталогом</b>\n\nВыбери, что нужно изменить:",
        reply_markup=choice_keyboard([BTN_MANAGE_PRODUCTS, BTN_MANAGE_SUPPLIERS], back_text=BTN_BACK_MENU), parse_mode="HTML")


async def show_product_management_menu(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer("📦 <b>Управление продукцией</b>\n\nВыбери действие:",
        reply_markup=choice_keyboard([BTN_ADD_PRODUCT, BTN_DELETE_PRODUCT], back_text=BTN_BACK_CATALOG), parse_mode="HTML")


async def show_supplier_management_menu(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer("🏭 <b>Управление поставщиками</b>\n\nВыбери действие:",
        reply_markup=choice_keyboard([BTN_ADD_SUPPLIER, BTN_DELETE_SUPPLIER], back_text=BTN_BACK_CATALOG), parse_mode="HTML")


async def send_stop_supplier_choices(message: Message, db: Database, state: FSMContext, action: str) -> None:
    spot_id = await current_spot_id(db, message.from_user.id)
    if not spot_id:
        await show_entry_menu(message, db)
        return
    suppliers = await db.suppliers(spot_id, only_with_stopped=(action == "remove"))
    if not suppliers:
        await state.clear()
        text = "В стоп-листе пока нет товаров." if action == "remove" else "Сначала управляющий должен добавить поставщика и продукцию."
        await message.answer(text, reply_markup=main_menu((await get_access(db, message.from_user.id))[1], message.from_user.id == db.admin_id))
        return
    await state.update_data(stop_action=action)
    prompt = "Выбери поставщика, продукцию которого нужно добавить в стоп:" if action == "add" else "Выбери поставщика, продукцию которого нужно убрать из стопа:"
    await send_searchable_choices(
        message, state, suppliers, lambda item: item["name"],
        target_state=BotStates.choosing_stop_supplier, mapping_key="stop_supplier_choices",
        prompt=prompt, search_builder=lambda item: f"{item['name']} {item['id']}",
        placeholder="Выбери поставщика",
    )


async def notify_manager_of_request(bot: Bot, db: Database, spot_id: int, text: str) -> None:
    managers = await db.spot_members(spot_id, role="manager", statuses=["approved"])
    for manager in managers:
        try:
            await bot.send_message(int(manager["telegram_id"]), text, parse_mode="HTML")
        except Exception:
            pass


@router.message(F.text == BTN_SEARCH)
async def begin_search_handler(message: Message, state: FSMContext):
    current_state = await state.get_state()
    data = await state.get_data()
    if not data.get("_search_items") or current_state != data.get("_search_target_state"):
        await message.answer("Поиск здесь недоступен. Сначала открой нужный список.")
        return
    await state.update_data(_search_return_state=current_state)
    await state.set_state(BotStates.waiting_search_query)
    await message.answer(
        "Введи название, часть названия, имя или Telegram ID. Я покажу точные и похожие совпадения.",
        reply_markup=choice_keyboard([BTN_BACK_SEARCH], back_text=None, placeholder="Что ищем?"),
    )


@router.message(BotStates.waiting_search_query, F.text)
async def search_query_received(message: Message, state: FSMContext):
    data = await state.get_data()
    return_state = data.get("_search_return_state")
    items = data.get("_search_items") or []
    back_text = data.get("_search_back_text")
    if message.text == BTN_BACK_SEARCH or (back_text and message.text == back_text):
        mapping_key = data.get("_search_mapping_key")
        mapping = {item["label"]: int(item["id"]) for item in items}
        if mapping_key:
            await state.update_data(**{mapping_key: mapping})
        await state.set_state(return_state)
        visible_labels = list(mapping)[:40]
        prompt = data.get("_search_prompt") or "Выбери вариант:"
        if len(mapping) > len(visible_labels):
            prompt += f"\nПоказаны первые {len(visible_labels)} из {len(mapping)} записей. Уточни через поиск."
        await message.answer(
            prompt,
            reply_markup=choice_keyboard([BTN_SEARCH] + visible_labels, back_text=back_text,
                                         extra_texts=data.get("_search_extra_texts"),
                                         placeholder=data.get("_search_placeholder") or "Выбери вариант"),
            parse_mode="HTML",
        )
        return
    query = message.text.strip()
    if len(query) < 1:
        await message.answer("Введи хотя бы один символ для поиска.")
        return
    ranked = []
    for item in items:
        score = _search_score(query, item.get("search_text", item.get("label", "")))
        if score >= (0.43 if len(_normalize_search(query)) >= 3 else 0.60):
            ranked.append((score, item))
    ranked.sort(key=lambda pair: (-pair[0], pair[1]["label"].casefold()))
    matches = [item for _, item in ranked[:15]]
    if not matches:
        await message.answer(
            "Ничего похожего не нашёл. Попробуй другое написание или более короткий запрос.",
            reply_markup=choice_keyboard([BTN_BACK_SEARCH], back_text=None),
        )
        return
    mapping = {item["label"]: int(item["id"]) for item in matches}
    mapping_key = data.get("_search_mapping_key")
    if mapping_key:
        await state.update_data(**{mapping_key: mapping})
    await state.set_state(return_state)
    await message.answer(
        f"Нашёл совпадения: {len(matches)}. Выбери подходящий вариант или повтори поиск.",
        reply_markup=choice_keyboard([BTN_SEARCH] + list(mapping), back_text=back_text,
                                     extra_texts=data.get("_search_extra_texts"),
                                     placeholder=data.get("_search_placeholder") or "Выбери вариант"),
    )


# ---------------------------------------------------------------------------
# Entry, roles and global administration
# ---------------------------------------------------------------------------


@router.message(CommandStart())
async def start_handler(message: Message, db: Database, state: FSMContext):
    await state.clear()
    await db.ensure_user(message.from_user.id, display_name(message.from_user), message.from_user.username)
    await show_entry_menu(message, db)


@router.message(Command("whoami"))
async def whoami_handler(message: Message):
    await message.answer(f"Твой Telegram ID: <code>{message.from_user.id}</code>", parse_mode="HTML")


@router.message(Command("chatid"))
async def chatid_handler(message: Message):
    await message.answer(f"ID этого чата: <code>{message.chat.id}</code>", parse_mode="HTML")


@router.message(F.text == BTN_ENTER_ADMIN)
async def enter_admin_handler(message: Message, db: Database, state: FSMContext):
    await state.clear()
    if message.from_user.id != db.admin_id:
        await message.answer("Нет прав администратора.")
        return
    await db.set_context(message.from_user.id, "admin")
    await show_menu(message, db, "👑 <b>Режим администратора</b>\nДоступны все споты и глобальные настройки.")


@router.message(F.text == BTN_BACK_ADMIN)
async def back_admin_handler(message: Message, db: Database, state: FSMContext):
    if message.from_user.id != db.admin_id:
        return
    await state.clear()
    await db.set_context(message.from_user.id, "admin")
    await show_menu(message, db)


@router.message(F.text.in_({BTN_ENTER_MANAGER, BTN_ADMIN_MANAGER_PANEL}))
async def enter_manager_handler(message: Message, db: Database, state: FSMContext):
    await state.clear()
    memberships = await db.user_memberships(message.from_user.id, role="manager", approved_only=True)
    if not memberships:
        await message.answer("У тебя пока нет подтверждённых назначений управляющего. Запроси права на нужный спот.",
                             reply_markup=choice_keyboard([BTN_REQUEST_MANAGER], back_text=None))
        return
    if len(memberships) == 1:
        await db.set_context(message.from_user.id, "manager", int(memberships[0]["spot_id"]))
        await show_menu(message, db, f"☕ Режим управляющего · <b>{escape(memberships[0]['spot_name'])}</b>")
        return
    await send_searchable_choices(
        message, state, memberships, lambda m: m["spot_name"],
        target_state=BotStates.choosing_manager_spot, mapping_key="manager_spot_choices",
        prompt="Выбери спот, которым будешь управлять:",
        id_field="spot_id", search_builder=lambda m: f"{m['spot_name']} {m['spot_id']}", back_text=None,
    )


@router.message(BotStates.choosing_manager_spot, F.text)
async def manager_spot_selected(message: Message, db: Database, state: FSMContext):
    data = await state.get_data()
    spot_id = (data.get("manager_spot_choices") or {}).get(message.text)
    if not spot_id:
        await message.answer("Выбери спот кнопкой на клавиатуре.")
        return
    await state.clear()
    if not await db.set_context(message.from_user.id, "manager", int(spot_id)):
        await message.answer("Назначение управляющего больше не активно. Обнови /start.")
        return
    spot = await db.get_spot(int(spot_id))
    await show_menu(message, db, f"☕ Режим управляющего · <b>{escape(spot['name'])}</b>")


@router.message(F.text == BTN_ENTER_EMPLOYEE)
async def enter_employee_handler(message: Message, db: Database, state: FSMContext):
    await state.clear()
    memberships = await db.user_memberships(message.from_user.id, role="employee")
    approved = [m for m in memberships if m["status"] == "approved"]
    if not approved:
        await message.answer("Нет подтверждённого доступа сотрудника. Подай заявку и выбери свой спот.")
        return
    await db.set_context(message.from_user.id, "employee", int(approved[0]["spot_id"]))
    await show_menu(message, db, f"👤 Режим сотрудника · <b>{escape(approved[0]['spot_name'])}</b>")


@router.message(F.text == BTN_REQUEST_EMPLOYEE)
async def request_employee_start(message: Message, db: Database, state: FSMContext):
    await state.clear()
    spots = []
    for spot in await db.list_spots():
        summary = await db.spot_summary(int(spot["id"]))
        if summary.get("managers_count", 0) > 0:
            spots.append(spot)
    if not spots:
        await message.answer("Пока нет спотов с назначенным управляющим.")
        return
    await send_searchable_choices(
        message, state, spots, lambda item: item["name"],
        target_state=BotStates.choosing_employee_spot, mapping_key="employee_spot_choices",
        prompt="Выбери спот, в котором работаешь:", search_builder=lambda item: f"{item['name']} {item['id']}",
        back_text=None,
    )


@router.message(BotStates.choosing_employee_spot, F.text)
async def request_employee_spot_selected(message: Message, db: Database, state: FSMContext, bot: Bot):
    data = await state.get_data()
    spot_id = (data.get("employee_spot_choices") or {}).get(message.text)
    if not spot_id:
        await message.answer("Выбери спот кнопкой на клавиатуре.")
        return
    result = await db.submit_access_request(message.from_user.id, int(spot_id), "employee")
    await state.clear()
    if result == "created":
        await message.answer("✅ Заявка отправлена управляющему выбранного спота. После подтверждения появится меню сотрудника.")
        await notify_manager_of_request(bot, db, int(spot_id),
            f"👤 <b>Новая заявка сотрудника</b>\nИмя: {escape(display_name(message.from_user))}\n"
            f"Telegram ID: <code>{message.from_user.id}</code>\nСпот: <b>{escape((await db.get_spot(int(spot_id)))['name'])}</b>\n"
            "Открой раздел «👥 Сотрудники», чтобы подтвердить или отклонить заявку.")
    elif result in {"already_assigned", "already_member"}:
        await message.answer("Сотрудник может быть привязан только к одному споту. Возможно, у тебя уже есть заявка или доступ.")
    elif result == "request_exists":
        await message.answer("Заявка на этот спот уже ожидает рассмотрения.")
    else:
        await message.answer("Не удалось отправить заявку. Проверь выбранный спот и попробуй снова.")


@router.message(F.text == BTN_REQUEST_MANAGER)
async def request_manager_start(message: Message, db: Database, state: FSMContext):
    await state.clear()
    spots = []
    for spot in await db.list_spots():
        summary = await db.spot_summary(int(spot["id"]))
        if summary.get("managers_count", 0) == 0:
            spots.append(spot)
    if not spots:
        await message.answer("Сейчас нет спотов без управляющего.")
        return
    await send_searchable_choices(
        message, state, spots, lambda item: item["name"],
        target_state=BotStates.choosing_manager_request_spot, mapping_key="manager_request_spot_choices",
        prompt="Выбери спот, на который хочешь запросить права управляющего:",
        search_builder=lambda item: f"{item['name']} {item['id']}", back_text=None,
    )


@router.message(BotStates.choosing_manager_request_spot, F.text)
async def request_manager_spot_selected(message: Message, db: Database, state: FSMContext, bot: Bot):
    data = await state.get_data()
    spot_id = (data.get("manager_request_spot_choices") or {}).get(message.text)
    if not spot_id:
        await message.answer("Выбери спот кнопкой на клавиатуре.")
        return
    result = await db.submit_access_request(message.from_user.id, int(spot_id), "manager")
    await state.clear()
    if result == "created":
        spot = await db.get_spot(int(spot_id))
        await message.answer("✅ Заявка на права управляющего отправлена администратору. Доступ появится после подтверждения.")
        if db.admin_id:
            try:
                await bot.send_message(db.admin_id,
                    f"👔 <b>Заявка на права управляющего</b>\nИмя: {escape(display_name(message.from_user))}\n"
                    f"Telegram ID: <code>{message.from_user.id}</code>\nСпот: <b>{escape(spot['name'])}</b>\n"
                    "Открой раздел «👔 Заявки управляющих» в панели администратора.", parse_mode="HTML")
            except Exception:
                pass
    elif result == "manager_exists":
        await message.answer("У этого спота уже есть управляющий.")
    elif result == "already_member":
        await message.answer("У тебя уже есть права управляющего на этом споте.")
    else:
        await message.answer("Не удалось отправить заявку. Возможно, она уже существует.")


@router.message(F.text == BTN_SWITCH_SPOT)
async def switch_spot_handler(message: Message, db: Database, state: FSMContext):
    await state.clear()
    allowed, is_manager = await get_access(db, message.from_user.id)
    if not allowed or not is_manager:
        await message.answer("Смена спота доступна только управляющему.")
        return
    memberships = await db.user_memberships(message.from_user.id, role="manager", approved_only=True)
    if len(memberships) <= 1:
        await message.answer("У тебя только один назначенный спот.")
        return
    await send_searchable_choices(
        message, state, memberships, lambda item: item["spot_name"],
        target_state=BotStates.choosing_manager_spot, mapping_key="manager_spot_choices",
        prompt="Выбери спот для переключения:", id_field="spot_id",
        search_builder=lambda item: f"{item['spot_name']} {item['spot_id']}", back_text=BTN_BACK_MENU,
    )


@router.message(F.text == BTN_MANAGE_SPOTS)
async def manage_spots_handler(message: Message, db: Database, state: FSMContext):
    if not await admin_message_access(message, db):
        return
    await state.clear()
    await message.answer(
        "⚙️ <b>Редактирование спотов</b>\n\nВыбери действие:",
        reply_markup=choice_keyboard([BTN_ADD_SPOT, BTN_DELETE_SPOT], back_text=BTN_BACK_ADMIN),
        parse_mode="HTML",
    )


@router.message(F.text == BTN_DELETE_SPOT)
async def delete_spot_start(message: Message, db: Database, state: FSMContext):
    if not await admin_message_access(message, db):
        return
    await state.clear()
    spots = await db.list_spots(active_only=True)
    if not spots:
        await message.answer("Нет активных спотов для удаления.", reply_markup=choice_keyboard([], back_text=BTN_BACK_ADMIN))
        return
    await send_searchable_choices(
        message, state, spots, lambda item: item["name"],
        target_state=BotStates.choosing_spot_to_delete,
        mapping_key="delete_spot_choices",
        prompt="Выбери спот, который нужно удалить:",
        search_builder=lambda item: f"{item['name']} {item['id']}",
        back_text=BTN_BACK_ADMIN,
    )


@router.message(BotStates.choosing_spot_to_delete, F.text)
async def delete_spot_selected(message: Message, db: Database, state: FSMContext):
    if not await admin_message_access(message, db):
        await state.clear()
        return
    if message.text == BTN_BACK_ADMIN:
        await state.clear()
        await manage_spots_handler(message, db, state)
        return
    data = await state.get_data()
    spot_id = (data.get("delete_spot_choices") or {}).get(message.text)
    if not spot_id:
        await message.answer("Выбери спот кнопкой или воспользуйся поиском.")
        return
    spot = await db.get_spot(int(spot_id))
    await state.update_data(delete_spot_id=int(spot_id), delete_spot_name=spot["name"] if spot else "")
    await state.set_state(BotStates.confirming_delete_spot)
    await message.answer(
        f"⚠️ Удалить спот <b>{escape(spot['name'])}</b>?\n\n"
        "Спот исчезнет из рабочих списков, а доступ управляющего и сотрудников будет заблокирован. "
        "Каталог, стоп-лист, пользователи и история останутся в базе.",
        reply_markup=choice_keyboard([BTN_CONFIRM_DELETE, BTN_CANCEL_DELETE], back_text=None),
        parse_mode="HTML",
    )


@router.message(BotStates.confirming_delete_spot, F.text)
async def delete_spot_confirmed(message: Message, db: Database, state: FSMContext, bot: Bot):
    if not await admin_message_access(message, db):
        await state.clear()
        return
    data = await state.get_data()
    spot_id = data.get("delete_spot_id")
    spot_name = data.get("delete_spot_name", "спот")
    if message.text == BTN_CANCEL_DELETE:
        await state.clear()
        await message.answer("Удаление отменено.", reply_markup=admin_menu())
        return
    if message.text != BTN_CONFIRM_DELETE or not spot_id:
        await message.answer("Выбери подтверждение или отмену.")
        return
    members = await db.spot_members(int(spot_id), statuses=["approved", "pending", "blocked"])
    changed = await db.archive_spot(int(spot_id), message.from_user.id)
    await state.clear()
    if not changed:
        await message.answer("Не удалось удалить спот. Возможно, он уже удалён.", reply_markup=admin_menu())
        return
    for member in members:
        try:
            await bot.send_message(
                int(member["telegram_id"]),
                f"Доступ к споту «{spot_name}» отозван: спот удалён администратором. История и данные сохранены.",
                reply_markup=ReplyKeyboardRemove(),
            )
        except Exception:
            pass
    await message.answer(
        f"🗑 Спот <b>{escape(str(spot_name))}</b> удалён из активного списка. Все данные и история сохранены.",
        reply_markup=admin_menu(), parse_mode="HTML",
    )


@router.message(F.text == BTN_ADD_SPOT)
async def add_spot_start(message: Message, db: Database, state: FSMContext):
    if not await admin_message_access(message, db):
        return
    await state.clear()
    await state.set_state(BotStates.waiting_spot_name)
    await message.answer("Отправь название нового спота (до 100 символов).")


@router.message(BotStates.waiting_spot_name, F.text)
async def add_spot_name_received(message: Message, db: Database, state: FSMContext):
    if not await admin_message_access(message, db):
        await state.clear()
        return
    name = " ".join(message.text.split())
    if not name or len(name) > 100:
        await message.answer("Название должно содержать от 1 до 100 символов. Отправь другое название.")
        return
    spot_id = await db.create_spot(name, message.from_user.id)
    if not spot_id:
        await message.answer("Спот с таким названием уже существует или название некорректно.")
        return
    existing_manager_memberships = await db.user_memberships(message.from_user.id, role="manager", approved_only=True)
    if any(int(item["spot_id"]) == int(spot_id) for item in existing_manager_memberships):
        await state.clear()
        await message.answer(
            f"✅ Спот <b>{escape(name)}</b> готов. Существующее назначение управляющего сохранено, каталог и история не потеряны.",
            reply_markup=admin_menu(), parse_mode="HTML")
        return
    await state.update_data(new_spot_id=spot_id, new_spot_name=name)
    await state.set_state(BotStates.choosing_spot_assign_self)
    await message.answer(
        f"✅ Спот <b>{escape(name)}</b> создан.\n\nНазначить тебя его управляющим? Это даст тебе доступ к каталогу, стоп-листу и сотрудникам этой точки.",
        reply_markup=choice_keyboard([BTN_ASSIGN_SELF, BTN_SKIP_ASSIGN], back_text=None), parse_mode="HTML")


@router.message(BotStates.choosing_spot_assign_self, F.text)
async def assign_self_to_new_spot(message: Message, db: Database, state: FSMContext):
    if not await admin_message_access(message, db):
        await state.clear()
        return
    data = await state.get_data()
    spot_id = data.get("new_spot_id")
    spot_name = data.get("new_spot_name", "спот")
    if message.text == BTN_ASSIGN_SELF:
        assigned = await db.assign_manager(int(spot_id), message.from_user.id, message.from_user.id)
        if assigned:
            await message.answer(f"✅ Ты назначен управляющим спота <b>{escape(spot_name)}</b>. Для входа выбери «☕ Управляющий».", parse_mode="HTML")
        else:
            await message.answer("Не удалось назначить управляющего: возможно, у спота уже есть управляющий.")
    elif message.text == BTN_SKIP_ASSIGN:
        await message.answer("Спот создан без управляющего. Пользователь сможет запросить права управляющего, а ты подтвердить заявку.")
    else:
        await message.answer("Выбери действие кнопкой.")
        return
    await state.clear()
    await show_menu(message, db)


@router.message(F.text == BTN_ADMIN_SPOTS)
async def admin_spots_handler(message: Message, db: Database, state: FSMContext):
    # Open a searchable spot picker; the selected spot can then be inspected.
    await admin_spot_data_start(message, db, state)


@router.message(F.text == BTN_MANAGER_REQUESTS)
async def manager_requests_handler(message: Message, db: Database, state: FSMContext):
    if not await admin_message_access(message, db):
        return
    await state.clear()
    requests = await db.pending_requests("manager")
    if not requests:
        await message.answer("Новых заявок управляющих нет.", reply_markup=admin_menu())
        return
    await send_searchable_choices(
        message, state, requests, lambda r: f"{r['full_name']} · {r['spot_name']} · {r['telegram_id']}",
        target_state=BotStates.choosing_manager_request, mapping_key="manager_request_choices",
        prompt=f"Ожидают подтверждения: {len(requests)}\nВыбери заявку:",
        search_builder=lambda r: f"{r['full_name']} {r['spot_name']} {r['telegram_id']} @{r.get('username') or ''}",
        back_text=BTN_BACK_ADMIN,
    )


@router.message(BotStates.choosing_manager_request, F.text)
async def manager_request_selected(message: Message, db: Database, state: FSMContext):
    if not await admin_message_access(message, db):
        await state.clear()
        return
    if message.text == BTN_BACK_ADMIN:
        await state.clear()
        await show_menu(message, db)
        return
    data = await state.get_data()
    request_id = (data.get("manager_request_choices") or {}).get(message.text)
    if not request_id:
        await message.answer("Выбери заявку кнопкой на клавиатуре.")
        return
    request = next((r for r in await db.pending_requests("manager") if int(r["id"]) == int(request_id)), None)
    if not request:
        await message.answer("Заявка уже обработана.")
        await manager_requests_handler(message, db, state)
        return
    await state.update_data(selected_manager_request_id=int(request_id), selected_manager_request_user=int(request["telegram_id"]))
    await state.set_state(BotStates.choosing_manager_request_action)
    await message.answer(
        f"<b>Заявка управляющего</b>\nИмя: {escape(request['full_name'])}\nTelegram ID: <code>{request['telegram_id']}</code>\n"
        f"Спот: <b>{escape(request['spot_name'])}</b>\n\nПодтвердить назначение?",
        reply_markup=choice_keyboard([BTN_APPROVE_MANAGER, BTN_REJECT_MANAGER], back_text=BTN_BACK_ADMIN), parse_mode="HTML")


@router.message(BotStates.choosing_manager_request_action, F.text)
async def manager_request_action(message: Message, db: Database, state: FSMContext, bot: Bot):
    if not await admin_message_access(message, db):
        await state.clear()
        return
    if message.text == BTN_BACK_ADMIN:
        await state.clear()
        await show_menu(message, db)
        return
    data = await state.get_data()
    request_id = data.get("selected_manager_request_id")
    user_id = data.get("selected_manager_request_user")
    if message.text not in {BTN_APPROVE_MANAGER, BTN_REJECT_MANAGER} or not request_id:
        await message.answer("Выбери подтверждение или отклонение.")
        return
    approved = message.text == BTN_APPROVE_MANAGER
    result = await db.decide_access_request(int(request_id), message.from_user.id, approved)
    await state.clear()
    if result == "approved":
        text = "✅ Тебя назначили управляющим спота. Напиши /start, чтобы войти."
        try:
            await bot.send_message(int(user_id), text)
        except Exception:
            pass
        await message.answer("Заявка подтверждена. Управляющий назначен.", reply_markup=admin_menu())
    elif result == "rejected":
        try:
            await bot.send_message(int(user_id), "Твоя заявка на права управляющего отклонена администратором.")
        except Exception:
            pass
        await message.answer("Заявка отклонена.", reply_markup=admin_menu())
    elif result == "manager_exists":
        await message.answer("У этого спота уже назначен управляющий. Заявка не подтверждена.", reply_markup=admin_menu())
    else:
        await message.answer("Не удалось обработать заявку. Возможно, она уже неактуальна.", reply_markup=admin_menu())


@router.message(F.text == BTN_SPOT_DATA)
async def admin_spot_data_start(message: Message, db: Database, state: FSMContext):
    if not await admin_message_access(message, db):
        return
    await state.clear()
    spots = await db.list_spots(active_only=False)
    if not spots:
        await message.answer("Спотов пока нет.")
        return
    await send_searchable_choices(
        message, state, spots, lambda item: f"{item['name']} · {'активен' if item.get('active') else 'архив'}",
        target_state=BotStates.choosing_admin_spot, mapping_key="admin_spot_choices",
        prompt="Выбери спот, данные которого нужно посмотреть:",
        search_builder=lambda item: f"{item['name']} {item['id']} {'активен' if item.get('active') else 'архив удалённый'}",
        back_text=BTN_BACK_ADMIN,
    )


@router.message(BotStates.choosing_admin_spot, F.text)
async def admin_spot_selected(message: Message, db: Database, state: FSMContext):
    if not await admin_message_access(message, db):
        await state.clear()
        return
    if message.text == BTN_BACK_ADMIN:
        await state.clear()
        await show_menu(message, db)
        return
    data = await state.get_data()
    spot_id = (data.get("admin_spot_choices") or {}).get(message.text)
    if not spot_id:
        await message.answer("Выбери спот кнопкой на клавиатуре.")
        return
    spot = await db.get_spot(int(spot_id))
    await state.update_data(admin_selected_spot_id=int(spot_id))
    await state.set_state(None)
    await message.answer(
        f"<b>Данные спота: {escape(spot['name'])}</b>\nВыбери раздел:",
        reply_markup=choice_keyboard(
            [BTN_SPOT_OVERVIEW, BTN_SPOT_PRODUCTS, BTN_SPOT_STOPLIST, BTN_SPOT_STAFF, BTN_SPOT_MANAGER],
            back_text=BTN_BACK_SPOT_DATA,
        ), parse_mode="HTML")


@router.message(F.text == BTN_BACK_SPOT_DATA)
async def back_to_spot_picker(message: Message, db: Database, state: FSMContext):
    if not await admin_message_access(message, db):
        return
    current_state = await state.get_state()
    data = await state.get_data()
    spot_id = int(data.get("_permission_admin_spot_id") or data.get("admin_selected_spot_id") or 0)
    if current_state == BotStates.choosing_admin_employee_action.state:
        await send_admin_employee_list(message, db, state, spot_id)
        return
    if current_state == BotStates.choosing_admin_manager_action.state:
        await send_admin_manager_list(message, db, state, spot_id)
        return
    if current_state == BotStates.choosing_admin_manager_candidate.state:
        await send_admin_manager_list(message, db, state, spot_id)
        return
    if current_state in {
        BotStates.choosing_admin_employee.state,
        BotStates.choosing_admin_manager.state,
        BotStates.choosing_admin_product.state,
    } and spot_id:
        await state.set_state(None)
        await show_admin_spot_sections(message, spot_id, db)
        return
    await admin_spot_data_start(message, db, state)


async def send_admin_employee_list(message: Message, db: Database, state: FSMContext, spot_id: int) -> None:
    spot = await db.get_spot(spot_id)
    members = await db.spot_members(
        spot_id, role="employee", statuses=["pending", "approved", "blocked", "rejected"]
    )
    requests = await db.pending_requests("employee", spot_id)
    request_map = {int(row["telegram_id"]): int(row["id"]) for row in requests}
    for member in members:
        member["request_id"] = request_map.get(int(member["telegram_id"]))
    counts = {
        status: sum(1 for row in members if row["status"] == status)
        for status in ("approved", "blocked", "pending", "rejected")
    }
    prompt = (
        f"<b>👥 Сотрудники спота {escape(spot['name'])}</b>\n"
        f"Активных: {counts['approved']} · Заблокировано: {counts['blocked']} · "
        f"Ожидают: {counts['pending']} · Отклонены/отозваны: {counts['rejected']}\n\n"
        "Выбери сотрудника или выдай доступ по Telegram ID:"
    )
    await state.update_data(_permission_admin_spot_id=int(spot_id))
    if not members:
        await state.set_state(BotStates.choosing_admin_employee)
        await message.answer(
            prompt,
            reply_markup=choice_keyboard([BTN_GRANT_EMPLOYEE], back_text=BTN_BACK_SPOT_DATA),
            parse_mode="HTML",
        )
        return
    await send_searchable_choices(
        message, state, members, lambda row: f"{row['full_name']} · {row['telegram_id']} · {row['status']}",
        target_state=BotStates.choosing_admin_employee, mapping_key="admin_employee_choices",
        prompt=prompt, id_field="telegram_id",
        search_builder=lambda row: f"{row['full_name']} {row['telegram_id']} @{row.get('username') or ''} {row['status']}",
        back_text=BTN_BACK_SPOT_DATA, extra_texts=[BTN_GRANT_EMPLOYEE],
    )


async def send_admin_manager_list(message: Message, db: Database, state: FSMContext, spot_id: int) -> None:
    spot = await db.get_spot(spot_id)
    managers = await db.spot_members(spot_id, role="manager", statuses=["approved", "blocked", "rejected"])
    active = [row for row in managers if row["status"] == "approved"]
    counts = {
        status: sum(1 for row in managers if row["status"] == status)
        for status in ("approved", "blocked", "rejected")
    }
    prompt = (
        f"<b>👔 Управляющий спота {escape(spot['name'])}</b>\n"
        f"Действующий: {counts['approved']} · Заблокировано: {counts['blocked']} · "
        f"Отклонены/отозваны: {counts['rejected']}\n\n"
    )
    if not active:
        prompt += "Действующий управляющий не назначен. Можно назначить нового.\n\n"
    if not managers:
        await state.update_data(_permission_admin_spot_id=int(spot_id))
        await state.set_state(BotStates.choosing_admin_manager)
        await message.answer(
            prompt,
            reply_markup=choice_keyboard([BTN_GRANT_MANAGER], back_text=BTN_BACK_SPOT_DATA),
            parse_mode="HTML",
        )
        return
    await state.update_data(_permission_admin_spot_id=int(spot_id))
    await send_searchable_choices(
        message, state, managers,
        lambda row: f"{row['full_name']} · {row['telegram_id']} · "
                    f"{'активен' if row['status'] == 'approved' else 'заблокирован' if row['status'] == 'blocked' else 'отклонён/права отозваны'}",
        target_state=BotStates.choosing_admin_manager, mapping_key="admin_manager_choices",
        prompt=prompt + "Выбери управляющего:", id_field="telegram_id",
        search_builder=lambda row: f"{row['full_name']} {row['telegram_id']} @{row.get('username') or ''} {row['status']}",
        back_text=BTN_BACK_SPOT_DATA, extra_texts=[BTN_GRANT_MANAGER] if not active else [],
    )


async def send_admin_employee_candidate_list(message: Message, db: Database, state: FSMContext, spot_id: int) -> None:
    users = await db.list_users()
    if not users:
        await message.answer("Пока никто не запускал этого бота. Сначала попроси сотрудника открыть бота через /start.")
        return
    spot = await db.get_spot(spot_id)
    await send_searchable_choices(
        message, state, users,
        lambda user: f"{user['full_name']} · {user['telegram_id']}"
                      f"{' · уже сотрудник: ' + user['employee_spot'] if user.get('employee_spot') else ''}",
        target_state=BotStates.choosing_admin_employee_candidate,
        mapping_key="admin_employee_candidate_choices",
        prompt=f"<b>Выдача доступа сотруднику · {escape(spot['name'])}</b>\nНайди пользователя по имени, username или Telegram ID:",
        id_field="telegram_id",
        search_builder=lambda user: f"{user['full_name']} {user['telegram_id']} @{user.get('username') or ''} "
                                    f"{user.get('employee_spot') or ''}",
        back_text=BTN_BACK_EMPLOYEES, extra_texts=[BTN_ENTER_TELEGRAM_ID],
        placeholder="Поиск пользователей",
    )


async def send_admin_manager_candidate_list(message: Message, db: Database, state: FSMContext, spot_id: int) -> None:
    users = await db.list_users()
    if not users:
        await message.answer("Пока никто не запускал этого бота. Сначала попроси будущего управляющего открыть бота через /start.")
        return
    spot = await db.get_spot(spot_id)
    await send_searchable_choices(
        message, state, users,
        lambda user: f"{user['full_name']} · {user['telegram_id']}"
                      f"{' · управляет: ' + user['manager_spots'] if user.get('manager_spots') else ''}",
        target_state=BotStates.choosing_admin_manager_candidate,
        mapping_key="admin_manager_candidate_choices",
        prompt=f"<b>Назначение управляющего · {escape(spot['name'])}</b>\nНайди пользователя по имени, username или Telegram ID:",
        id_field="telegram_id",
        search_builder=lambda user: f"{user['full_name']} {user['telegram_id']} @{user.get('username') or ''} "
                                    f"{user.get('manager_spots') or ''}",
        back_text=BTN_BACK_SPOT_DATA, extra_texts=[BTN_ENTER_TELEGRAM_ID],
        placeholder="Поиск пользователей",
    )


async def show_admin_spot_sections(message: Message, spot_id: int, db: Database) -> None:
    spot = await db.get_spot(spot_id)
    if not spot:
        await message.answer("Спот не найден.", reply_markup=admin_menu())
        return
    await message.answer(
        f"<b>Данные спота: {escape(spot['name'])}</b>\nВыбери раздел:",
        reply_markup=choice_keyboard(
            [BTN_SPOT_OVERVIEW, BTN_SPOT_PRODUCTS, BTN_SPOT_STOPLIST, BTN_SPOT_STAFF, BTN_SPOT_MANAGER],
            back_text=BTN_BACK_SPOT_DATA,
        ), parse_mode="HTML",
    )


@router.message(F.text.in_({BTN_SPOT_OVERVIEW, BTN_SPOT_PRODUCTS, BTN_SPOT_STOPLIST, BTN_SPOT_STAFF, BTN_SPOT_MANAGER}))
async def admin_spot_data_action(message: Message, db: Database, state: FSMContext):
    if not await admin_message_access(message, db):
        return
    data = await state.get_data()
    spot_id = data.get("admin_selected_spot_id")
    if not spot_id:
        await message.answer("Сначала выбери спот в разделе «📊 Данные спота».")
        return
    spot = await db.get_spot(int(spot_id))
    if not spot:
        await message.answer("Спот не найден.")
        return
    summary = await db.spot_summary(int(spot_id))
    if message.text == BTN_SPOT_STAFF:
        await send_admin_employee_list(message, db, state, int(spot_id))
        return
    if message.text == BTN_SPOT_MANAGER:
        await send_admin_manager_list(message, db, state, int(spot_id))
        return
    if message.text == BTN_SPOT_PRODUCTS:
        suppliers = await db.suppliers(int(spot_id))
        products = []
        for supplier in suppliers:
            for product in await db.catalog_for_supplier(int(spot_id), int(supplier["id"])):
                products.append({
                    "product_id": int(product["product_id"]), "product": product["product"],
                    "supplier": supplier["name"], "is_stopped": bool(product["is_stopped"]),
                })
        if not products:
            await message.answer(f"В каталоге спота {escape(spot['name'])} пока нет продукции.", reply_markup=choice_keyboard([], back_text=BTN_BACK_SPOT_DATA))
            return
        await state.update_data(admin_product_kind="catalog", admin_product_records={str(item["product_id"]): item for item in products})
        await send_searchable_choices(
            message, state, products,
            lambda item: f"{item['product']} · {item['supplier']}{' · ⛔' if item['is_stopped'] else ''}",
            target_state=BotStates.choosing_admin_product, mapping_key="admin_product_choices",
            prompt=f"<b>📦 Продукция спота {escape(spot['name'])}</b> · {len(products)} позиций\nВыбери товар:",
            id_field="product_id", search_builder=lambda item: f"{item['product']} {item['supplier']} {'в стопе' if item['is_stopped'] else ''}",
            back_text=BTN_BACK_SPOT_DATA, placeholder="Поиск по продукции",
        )
        return
    if message.text == BTN_SPOT_STOPLIST:
        rows = await db.stoplist_grouped(int(spot_id))
        if not rows:
            await message.answer("Стоп-лист пуст.", reply_markup=choice_keyboard([], back_text=BTN_BACK_SPOT_DATA))
            return
        stop_items = [{
            "product_id": int(row["product_id"]), "product": row["product"], "supplier": row["supplier"],
            "reason": row.get("reason"), "added_at": row.get("added_at"), "is_stopped": True,
        } for row in rows]
        await state.update_data(admin_product_kind="stoplist", admin_product_records={str(item["product_id"]): item for item in stop_items})
        await send_searchable_choices(
            message, state, stop_items, lambda item: f"{item['product']} · {item['supplier']}",
            target_state=BotStates.choosing_admin_product, mapping_key="admin_product_choices",
            prompt=f"<b>📋 Стоп-лист спота {escape(spot['name'])}</b> · {len(rows)} позиций\nВыбери товар:",
            id_field="product_id", search_builder=lambda item: f"{item['product']} {item['supplier']} {item.get('reason') or ''}",
            back_text=BTN_BACK_SPOT_DATA, placeholder="Поиск по стоп-листу",
        )
        return
    manager = summary.get("manager")
    manager_text = f"{escape(manager['full_name'])} · <code>{manager['telegram_id']}</code>" if manager else "не назначен"
    text = (
        f"<b>{escape(spot['name'])}</b>\nУправляющий: {manager_text}\n"
        f"Поставщиков: {summary.get('suppliers_count', 0)}\nПозиций продукции: {summary.get('products_count', 0)}\n"
        f"В стоп-листе: {summary.get('stopped_count', 0)}\nСотрудников: {summary.get('employees_count', 0)}"
    )
    await message.answer(text, reply_markup=choice_keyboard(
        [BTN_SPOT_OVERVIEW, BTN_SPOT_PRODUCTS, BTN_SPOT_STOPLIST, BTN_SPOT_STAFF, BTN_SPOT_MANAGER],
        back_text=BTN_BACK_SPOT_DATA), parse_mode="HTML")


@router.message(BotStates.choosing_admin_product, F.text)
async def admin_product_selected(message: Message, db: Database, state: FSMContext):
    if not await admin_message_access(message, db):
        await state.clear()
        return
    if message.text == BTN_BACK_SPOT_DATA:
        await show_admin_spot_sections(message, int((await state.get_data()).get("admin_selected_spot_id")), db)
        await state.set_state(None)
        return
    data = await state.get_data()
    product_id = (data.get("admin_product_choices") or {}).get(message.text)
    if not product_id:
        await message.answer("Выбери товар кнопкой или воспользуйся поиском.")
        return
    item = (data.get("admin_product_records") or {}).get(str(product_id))
    if not item:
        await message.answer("Запись не найдена. Открой раздел заново.")
        return
    details = (
        f"<b>{escape(item['product'])}</b>\nПоставщик: {escape(item['supplier'])}\n"
        f"Статус: {'⛔ В стоп-листе' if item['is_stopped'] else '✅ Доступен'}"
    )
    if item.get("reason"):
        details += f"\nПричина: {escape(item['reason'])}"
    if item.get("added_at"):
        details += f"\nДобавлен в стоп: <code>{escape(str(item['added_at']))}</code>"
    await message.answer(details, reply_markup=choice_keyboard([], back_text=BTN_BACK_SPOT_DATA), parse_mode="HTML")


@router.message(BotStates.choosing_admin_employee_candidate, F.text)
async def admin_employee_candidate_selected(message: Message, db: Database, state: FSMContext, bot: Bot):
    if not await admin_message_access(message, db):
        await state.clear()
        return
    data = await state.get_data()
    spot_id = int(data.get("_permission_admin_spot_id") or 0)
    if message.text == BTN_BACK_EMPLOYEES:
        await send_admin_employee_list(message, db, state, spot_id)
        return
    if message.text == BTN_ENTER_TELEGRAM_ID:
        await state.set_state(BotStates.waiting_employee_telegram_id)
        await message.answer("Отправь Telegram ID сотрудника. Пользователь должен хотя бы один раз запустить бота через /start.")
        return
    user_id = (data.get("admin_employee_candidate_choices") or {}).get(message.text)
    if not user_id:
        await message.answer("Выбери пользователя кнопкой или воспользуйся поиском.")
        return
    result = await db.assign_employee(spot_id, int(user_id), message.from_user.id)
    if result in {"created", "restored"}:
        try:
            spot = await db.get_spot(spot_id)
            await bot.send_message(int(user_id), f"✅ Тебе выдан доступ сотрудника к споту «{spot['name']}». Напиши /start, чтобы войти.")
        except Exception:
            pass
        await message.answer("✅ Доступ сотрудника выдан." if result == "created" else "✅ Доступ сотрудника восстановлен.")
    elif result == "already_assigned":
        await message.answer("Этот пользователь уже закреплён за другим спотом как сотрудник. Сначала отзови его права там.")
    elif result == "already_member_here":
        await message.answer("У пользователя уже есть активный доступ к этому споту.")
    elif result == "user_not_found":
        await message.answer("Пользователь не найден. Попроси его открыть бота через /start.")
    else:
        await message.answer("Не удалось выдать доступ. Проверь назначение управляющего и статус спота.")
    await send_admin_employee_list(message, db, state, spot_id)


@router.message(BotStates.choosing_admin_manager_candidate, F.text)
async def admin_manager_candidate_selected(message: Message, db: Database, state: FSMContext, bot: Bot):
    if not await admin_message_access(message, db):
        await state.clear()
        return
    data = await state.get_data()
    spot_id = int(data.get("_permission_admin_spot_id") or 0)
    if message.text == BTN_BACK_SPOT_DATA:
        await send_admin_manager_list(message, db, state, spot_id)
        return
    if message.text == BTN_ENTER_TELEGRAM_ID:
        await state.set_state(BotStates.waiting_admin_manager_telegram_id)
        await message.answer("Отправь Telegram ID пользователя, которого нужно назначить управляющим.")
        return
    user_id = (data.get("admin_manager_candidate_choices") or {}).get(message.text)
    if not user_id:
        await message.answer("Выбери пользователя кнопкой или воспользуйся поиском.")
        return
    assigned = await db.assign_manager(spot_id, int(user_id), message.from_user.id)
    if assigned:
        spot = await db.get_spot(spot_id)
        try:
            await bot.send_message(int(user_id), f"✅ Тебя назначили управляющим спота «{spot['name']}». Напиши /start, чтобы войти.")
        except Exception:
            pass
        await message.answer("✅ Управляющий назначен.")
    else:
        await message.answer("Не удалось назначить управляющего. Возможно, на споте уже есть действующий управляющий.")
    await send_admin_manager_list(message, db, state, spot_id)


@router.message(BotStates.choosing_admin_employee, F.text)
async def admin_employee_selected(message: Message, db: Database, state: FSMContext):
    if not await admin_message_access(message, db):
        await state.clear()
        return
    data = await state.get_data()
    spot_id = int(data.get("_permission_admin_spot_id") or data.get("admin_selected_spot_id") or 0)
    if message.text == BTN_BACK_SPOT_DATA:
        await show_admin_spot_sections(message, spot_id, db)
        await state.set_state(None)
        return
    if message.text == BTN_GRANT_EMPLOYEE:
        await state.update_data(_permission_admin_spot_id=spot_id)
        await send_admin_employee_candidate_list(message, db, state, spot_id)
        return
    user_id = (data.get("admin_employee_choices") or {}).get(message.text)
    if not user_id:
        await message.answer("Выбери сотрудника кнопкой или воспользуйся поиском.")
        return
    user = next((row for row in await db.spot_members(
        spot_id, role="employee", statuses=["pending", "approved", "blocked", "rejected"]
    ) if int(row["telegram_id"]) == int(user_id)), None)
    if not user:
        await send_admin_employee_list(message, db, state, spot_id)
        await message.answer("Сотрудник не найден или уже удалён из списка.")
        return
    request = next((row for row in await db.pending_requests("employee", spot_id) if int(row["telegram_id"]) == int(user_id)), None)
    labels = {
        "pending": "ожидает подтверждения", "approved": "доступ активен",
        "blocked": "доступ заблокирован", "rejected": "заявка отклонена / права отозваны",
    }
    actions = {
        "pending": [BTN_EMPLOYEE_APPROVE, BTN_EMPLOYEE_REJECT],
        "approved": [BTN_EMPLOYEE_BLOCK, BTN_REVOKE_EMPLOYEE],
        "blocked": [BTN_EMPLOYEE_UNBLOCK, BTN_REVOKE_EMPLOYEE],
        "rejected": [BTN_GRANT_EMPLOYEE],
    }.get(user["status"], [])
    await state.update_data(
        admin_selected_employee_id=int(user_id),
        admin_selected_employee_request_id=int(request["id"]) if request else None,
    )
    await state.set_state(BotStates.choosing_admin_employee_action)
    await message.answer(
        f"<b>{escape(user['full_name'])}</b>\nTelegram ID: <code>{user['telegram_id']}</code>\n"
        f"Username: @{escape(user['username']) if user['username'] else 'не указан'}\n"
        f"Статус: <b>{labels[user['status']]}</b>\n\nВыбери действие:",
        reply_markup=choice_keyboard(actions, back_text=BTN_BACK_SPOT_DATA), parse_mode="HTML",
    )


@router.message(BotStates.choosing_admin_employee_action, F.text)
async def admin_employee_action_selected(message: Message, db: Database, state: FSMContext, bot: Bot):
    if not await admin_message_access(message, db):
        await state.clear()
        return
    data = await state.get_data()
    spot_id = int(data.get("_permission_admin_spot_id") or data.get("admin_selected_spot_id") or 0)
    user_id = data.get("admin_selected_employee_id")
    request_id = data.get("admin_selected_employee_request_id")
    if message.text == BTN_BACK_SPOT_DATA:
        await send_admin_employee_list(message, db, state, spot_id)
        return
    if not user_id:
        await send_admin_employee_list(message, db, state, spot_id)
        return
    if message.text == BTN_EMPLOYEE_APPROVE:
        result = await db.decide_access_request(int(request_id), message.from_user.id, True) if request_id else await db.set_membership_status(int(user_id), spot_id, "employee", "approved", message.from_user.id)
        notify = "✅ Администратор подтвердил твой доступ. Напиши /start, чтобы войти."
    elif message.text == BTN_EMPLOYEE_REJECT:
        result = await db.decide_access_request(int(request_id), message.from_user.id, False) if request_id else await db.set_membership_status(int(user_id), spot_id, "employee", "rejected", message.from_user.id)
        notify = "Твоя заявка на доступ отклонена администратором."
    elif message.text == BTN_EMPLOYEE_BLOCK:
        result = await db.set_membership_status(int(user_id), spot_id, "employee", "blocked", message.from_user.id)
        notify = "Доступ к споту временно заблокирован администратором."
    elif message.text == BTN_EMPLOYEE_UNBLOCK:
        result = await db.set_membership_status(int(user_id), spot_id, "employee", "approved", message.from_user.id)
        notify = "✅ Доступ к споту восстановлен администратором. Напиши /start."
    elif message.text == BTN_REVOKE_EMPLOYEE:
        result = await db.set_membership_status(int(user_id), spot_id, "employee", "rejected", message.from_user.id)
        notify = "Твои права сотрудника этого спота отозваны администратором. История и данные сохранены."
    elif message.text == BTN_GRANT_EMPLOYEE:
        result = await db.assign_employee(spot_id, int(user_id), message.from_user.id)
        notify = "✅ Администратор повторно выдал тебе доступ сотрудника. Напиши /start."
    else:
        await message.answer("Выбери действие кнопкой.")
        return
    success = result in {"approved", "rejected", "created", "restored"} or result is True
    if success:
        try:
            await bot.send_message(
                int(user_id), notify,
                reply_markup=ReplyKeyboardRemove() if message.text in {BTN_EMPLOYEE_BLOCK, BTN_REVOKE_EMPLOYEE, BTN_EMPLOYEE_REJECT} else None,
            )
        except Exception:
            pass
        await message.answer("✅ Права сотрудника обновлены. Каталог и история сохранены.")
    elif result == "already_assigned":
        await message.answer("Сотрудник уже привязан к другому споту.")
    elif result == "already_member_here":
        await message.answer("У сотрудника уже есть активный доступ к этому споту.")
    else:
        await message.answer("Не удалось изменить права. Возможно, статус уже изменился или сотрудник занят другим спотом.")
    await send_admin_employee_list(message, db, state, spot_id)


@router.message(BotStates.choosing_admin_manager, F.text)
async def admin_manager_selected(message: Message, db: Database, state: FSMContext):
    if not await admin_message_access(message, db):
        await state.clear()
        return
    data = await state.get_data()
    spot_id = int(data.get("_permission_admin_spot_id") or data.get("admin_selected_spot_id") or 0)
    if message.text == BTN_BACK_SPOT_DATA:
        await show_admin_spot_sections(message, spot_id, db)
        await state.set_state(None)
        return
    if message.text == BTN_GRANT_MANAGER:
        await send_admin_manager_candidate_list(message, db, state, spot_id)
        return
    user_id = (data.get("admin_manager_choices") or {}).get(message.text)
    if not user_id:
        await message.answer("Выбери управляющего кнопкой или воспользуйся поиском.")
        return
    manager = next((row for row in await db.spot_members(
        spot_id, role="manager", statuses=["approved", "blocked", "rejected"]
    ) if int(row["telegram_id"]) == int(user_id)), None)
    if not manager:
        await send_admin_manager_list(message, db, state, spot_id)
        await message.answer("Управляющий не найден.")
        return
    other_active = any(
        row["status"] == "approved" and int(row["telegram_id"]) != int(user_id)
        for row in await db.spot_members(spot_id, role="manager", statuses=["approved"])
    )
    if manager["status"] == "approved":
        actions = [BTN_BLOCK_MANAGER, BTN_REVOKE_MANAGER]
    elif manager["status"] == "blocked":
        actions = [BTN_REVOKE_MANAGER] + ([] if other_active else [BTN_UNBLOCK_MANAGER])
    else:
        actions = [] if other_active else [BTN_GRANT_MANAGER]
    await state.update_data(admin_selected_manager_id=int(user_id), admin_selected_manager_status=manager["status"])
    await state.set_state(BotStates.choosing_admin_manager_action)
    status_label = {
        "approved": "действующий", "blocked": "заблокирован", "rejected": "права отозваны",
    }[manager["status"]]
    info = "\nНа споте уже есть другой управляющий; повторное назначение недоступно." if other_active else ""
    await message.answer(
        f"<b>{escape(manager['full_name'])}</b>\nTelegram ID: <code>{manager['telegram_id']}</code>\n"
        f"Статус: <b>{status_label}</b>{info}\n\nВыбери действие:",
        reply_markup=choice_keyboard(actions, back_text=BTN_BACK_SPOT_DATA), parse_mode="HTML",
    )


@router.message(BotStates.choosing_admin_manager_action, F.text)
async def admin_manager_action_selected(message: Message, db: Database, state: FSMContext, bot: Bot):
    if not await admin_message_access(message, db):
        await state.clear()
        return
    data = await state.get_data()
    spot_id = int(data.get("_permission_admin_spot_id") or data.get("admin_selected_spot_id") or 0)
    user_id = data.get("admin_selected_manager_id")
    if message.text == BTN_BACK_SPOT_DATA:
        await send_admin_manager_list(message, db, state, spot_id)
        return
    if not user_id:
        await send_admin_manager_list(message, db, state, spot_id)
        return
    if message.text == BTN_GRANT_MANAGER:
        changed = await db.assign_manager(spot_id, int(user_id), message.from_user.id)
        status = "approved"
        notify = "✅ Администратор повторно назначил тебя управляющим этого спота. Напиши /start."
    elif message.text == BTN_BLOCK_MANAGER:
        changed = await db.set_membership_status(int(user_id), spot_id, "manager", "blocked", message.from_user.id)
        status = "blocked"
        notify = "Доступ управляющего этого спота временно заблокирован администратором."
    elif message.text == BTN_UNBLOCK_MANAGER:
        changed = await db.set_membership_status(int(user_id), spot_id, "manager", "approved", message.from_user.id)
        status = "approved"
        notify = "✅ Права управляющего этого спота восстановлены. Напиши /start."
    elif message.text == BTN_REVOKE_MANAGER:
        changed = await db.set_membership_status(int(user_id), spot_id, "manager", "rejected", message.from_user.id)
        status = "rejected"
        notify = "Твои права управляющего этого спота отозваны администратором. Данные и история сохранены."
    else:
        await message.answer("Выбери действие кнопкой.")
        return
    if changed:
        try:
            await bot.send_message(
                int(user_id), notify,
                reply_markup=ReplyKeyboardRemove() if status in {"blocked", "rejected"} else None,
            )
        except Exception:
            pass
        await message.answer("✅ Права управляющего обновлены. Его доступ к другим спотам не изменился.")
    else:
        await message.answer("Не удалось изменить права. Возможно, у спота уже есть другой управляющий.")
    await send_admin_manager_list(message, db, state, spot_id)


@router.message(BotStates.waiting_admin_manager_telegram_id, F.text)
async def grant_manager_by_telegram_id(message: Message, db: Database, state: FSMContext, bot: Bot):
    if not await admin_message_access(message, db):
        await state.clear()
        return
    raw_id = message.text.strip()
    if not raw_id.isdigit():
        await message.answer("Telegram ID должен состоять только из цифр. Отправь ID ещё раз.")
        return
    data = await state.get_data()
    spot_id = int(data.get("_permission_admin_spot_id") or 0)
    if not await db.get_user(int(raw_id)):
        await message.answer("Пользователь не найден. Он должен сначала запустить бота командой /start.")
        return
    assigned = await db.assign_manager(spot_id, int(raw_id), message.from_user.id)
    if assigned:
        spot = await db.get_spot(spot_id)
        try:
            await bot.send_message(int(raw_id), f"✅ Тебя назначили управляющим спота «{spot['name']}». Напиши /start, чтобы войти.")
        except Exception:
            pass
        await message.answer("✅ Управляющий назначен. Один спот может иметь только одного управляющего.")
        await send_admin_manager_list(message, db, state, spot_id)
    else:
        await message.answer("Не удалось назначить управляющего: возможно, у спота уже есть действующий управляющий.")




# ---------------------------------------------------------------------------
# Commands and normal menu
# ---------------------------------------------------------------------------


@router.message(Command("menu"))
async def menu_handler(message: Message, db: Database, state: FSMContext):
    await state.clear()
    await show_menu(message, db)


@router.message(F.text == BTN_LIST)
async def stoplist_handler(message: Message, db: Database, state: FSMContext):
    await state.clear()
    allowed, is_manager = await get_access(db, message.from_user.id)
    spot_id = await current_spot_id(db, message.from_user.id)
    if not allowed or not spot_id:
        await show_entry_menu(message, db)
        return
    rows = await db.stoplist_grouped(spot_id)
    if not rows:
        await message.answer("✅ Сейчас стоп-лист этого спота пуст.", reply_markup=main_menu(is_manager, message.from_user.id == db.admin_id))
        return
    items = [{
        "product_id": int(row["product_id"]),
        "product": row["product"],
        "supplier": row["supplier"],
        "reason": row.get("reason"),
        "added_at": row.get("added_at"),
        "category": row.get("category"),
    } for row in rows]
    await state.update_data(current_stop_records={str(item["product_id"]): item for item in items})
    spot = await db.get_spot(spot_id)
    await send_searchable_choices(
        message, state, items,
        lambda item: f"{item['product']} · {item['supplier']}",
        target_state=BotStates.choosing_current_stop_item,
        mapping_key="current_stop_choices",
        prompt=(f"<b>📋 АКТУАЛЬНЫЙ СТОП-ЛИСТ · {escape(spot['name'])}</b>\n"
                f"Позиций: {len(items)}\nВыбери товар, чтобы посмотреть подробности:"),
        id_field="product_id",
        search_builder=lambda item: f"{item['product']} {item['supplier']} {item.get('reason') or ''} {item.get('category') or ''}",
        back_text=BTN_BACK_MENU,
        extra_texts=[BTN_BACK_SEARCH],
        placeholder="Поиск по стоп-листу",
    )


@router.message(BotStates.choosing_current_stop_item, F.text)
async def current_stop_item_selected(message: Message, db: Database, state: FSMContext):
    allowed, is_manager = await get_access(db, message.from_user.id)
    spot_id = await current_spot_id(db, message.from_user.id)
    if not allowed or not spot_id:
        await state.clear()
        await show_entry_menu(message, db)
        return
    if message.text == BTN_BACK_MENU:
        await state.clear()
        await show_menu(message, db)
        return
    if message.text == BTN_BACK_SEARCH:
        await stoplist_handler(message, db, state)
        return
    data = await state.get_data()
    product_id = (data.get("current_stop_choices") or {}).get(message.text)
    item = (data.get("current_stop_records") or {}).get(str(product_id)) if product_id else None
    if not item:
        await message.answer("Выбери товар кнопкой или воспользуйся поиском.")
        return
    details = (
        f"<b>{escape(item['product'])}</b>\n"
        f"Поставщик: {escape(item['supplier'])}\n"
        f"Статус: ⛔ В стоп-листе"
    )
    if item.get("category"):
        details += f"\nКатегория: {escape(str(item['category']))}"
    if item.get("reason"):
        details += f"\nПричина: {escape(str(item['reason']))}"
    if item.get("added_at"):
        details += f"\nДобавлен: <code>{escape(str(item['added_at']))}</code>"
    await message.answer(
        details,
        reply_markup=choice_keyboard([BTN_BACK_SEARCH], back_text=BTN_BACK_MENU),
        parse_mode="HTML",
    )


@router.message(F.text == BTN_CATALOG)
async def catalog_handler(message: Message, db: Database, state: FSMContext):
    await state.clear()
    allowed, is_manager = await get_access(db, message.from_user.id)
    spot_id = await current_spot_id(db, message.from_user.id)
    if not allowed or not spot_id:
        await show_entry_menu(message, db)
        return
    suppliers = await db.suppliers(spot_id)
    if not suppliers:
        await message.answer("📦 В каталоге этого спота пока нет поставщиков.", reply_markup=main_menu(is_manager, message.from_user.id == db.admin_id))
        return
    await send_searchable_choices(
        message, state, suppliers, lambda item: item["name"],
        target_state=BotStates.choosing_catalog_supplier, mapping_key="catalog_supplier_choices",
        prompt="📦 <b>Имеющаяся продукция</b>\n\nВыбери поставщика:",
        search_builder=lambda item: f"{item['name']} {item['id']}", back_text=BTN_BACK_MENU,
    )


@router.message(BotStates.choosing_catalog_supplier, F.text)
async def catalog_supplier_selected(message: Message, db: Database, state: FSMContext):
    allowed, is_manager = await get_access(db, message.from_user.id)
    spot_id = await current_spot_id(db, message.from_user.id)
    if not allowed or not spot_id:
        await state.clear()
        await show_entry_menu(message, db)
        return
    if message.text == BTN_BACK_MENU:
        await state.clear()
        await show_menu(message, db)
        return
    data = await state.get_data()
    supplier_id = (data.get("catalog_supplier_choices") or {}).get(message.text)
    if not supplier_id:
        await message.answer("Выбери поставщика кнопкой или воспользуйся поиском.")
        return
    supplier = next((item for item in await db.suppliers(spot_id) if int(item["id"]) == int(supplier_id)), None)
    products = await db.catalog_for_supplier(spot_id, int(supplier_id))
    if not supplier:
        await message.answer("Поставщик больше не найден. Обнови список.")
        return
    if not products:
        await message.answer(f"У поставщика <b>{escape(supplier['name'])}</b> пока нет продукции.", parse_mode="HTML")
        return
    await state.update_data(catalog_selected_supplier_id=int(supplier_id), catalog_selected_supplier_name=supplier["name"])
    await send_searchable_choices(
        message, state, products,
        lambda item: f"{item['product']}{' · ⛔ В стоп-листе' if item['is_stopped'] else ''}",
        target_state=BotStates.choosing_catalog_product, mapping_key="catalog_product_choices",
        prompt=f"📦 <b>{escape(supplier['name'])}</b> · товаров: {len(products)}\nВыбери товар для просмотра или воспользуйся поиском:",
        id_field="product_id",
        search_builder=lambda item: f"{item['product']} {supplier['name']} {'в стопе' if item['is_stopped'] else ''}",
        back_text=BTN_BACK_SUPPLIERS, placeholder="Выбери продукцию",
    )


@router.message(BotStates.choosing_catalog_product, F.text)
async def catalog_product_selected(message: Message, db: Database, state: FSMContext):
    allowed, is_manager = await get_access(db, message.from_user.id)
    spot_id = await current_spot_id(db, message.from_user.id)
    if not allowed or not spot_id:
        await state.clear()
        await show_entry_menu(message, db)
        return
    data = await state.get_data()
    if message.text == BTN_BACK_MENU:
        await state.clear()
        await show_menu(message, db)
        return
    if message.text == BTN_BACK_SUPPLIERS:
        suppliers = await db.suppliers(spot_id)
        await send_searchable_choices(
            message, state, suppliers, lambda item: item["name"],
            target_state=BotStates.choosing_catalog_supplier, mapping_key="catalog_supplier_choices",
            prompt="📦 <b>Имеющаяся продукция</b>\n\nВыбери поставщика:",
            search_builder=lambda item: f"{item['name']} {item['id']}", back_text=BTN_BACK_MENU,
        )
        return
    product_id = (data.get("catalog_product_choices") or {}).get(message.text)
    if not product_id:
        await message.answer("Выбери продукцию кнопкой или воспользуйся поиском.")
        return
    supplier_id = int(data.get("catalog_selected_supplier_id"))
    products = await db.catalog_for_supplier(spot_id, supplier_id)
    product = next((item for item in products if int(item["product_id"]) == int(product_id)), None)
    if not product:
        await message.answer("Товар больше не найден. Обнови каталог.")
        return
    status = "⛔ Сейчас в стоп-листе" if product["is_stopped"] else "✅ Доступен"
    await message.answer(
        f"📦 <b>{escape(product['product'])}</b>\nПоставщик: {escape(str(data.get('catalog_selected_supplier_name', '')))}\nСтатус: {status}",
        reply_markup=choice_keyboard([BTN_BACK_SUPPLIERS], back_text=BTN_BACK_MENU), parse_mode="HTML",
    )


@router.message(F.text == BTN_MANAGE_CATALOG)
async def manage_catalog_start(message: Message, db: Database, state: FSMContext):
    if await manager_message_access(message, db):
        await show_catalog_management_menu(message, state)


@router.message(F.text == BTN_MANAGE_PRODUCTS)
async def manage_products_start(message: Message, db: Database, state: FSMContext):
    if await manager_message_access(message, db):
        await show_product_management_menu(message, state)


@router.message(F.text == BTN_MANAGE_SUPPLIERS)
async def manage_suppliers_start(message: Message, db: Database, state: FSMContext):
    if await manager_message_access(message, db):
        await show_supplier_management_menu(message, state)


@router.message(F.text == BTN_BACK_CATALOG)
async def back_to_catalog_management(message: Message, db: Database, state: FSMContext):
    if await manager_message_access(message, db):
        await show_catalog_management_menu(message, state)


@router.message(F.text == BTN_ADD_SUPPLIER)
async def add_supplier_start(message: Message, db: Database, state: FSMContext):
    await state.clear()
    if not await manager_message_access(message, db):
        return
    await state.set_state(BotStates.waiting_supplier_name)
    await message.answer(
        "Отправь одним сообщением список для нового поставщика:\n\n<b>Первая строка</b> — название поставщика.\n"
        "<b>Следующие строки</b> — продукция, по одному товару на строку.\n\nМожно отправить только название поставщика.\nДля отмены отправь /menu.",
        reply_markup=main_menu(True, message.from_user.id == db.admin_id), parse_mode="HTML")


@router.message(BotStates.waiting_supplier_name, F.text)
async def supplier_name_received(message: Message, db: Database, state: FSMContext):
    if not await manager_message_access(message, db):
        await state.clear()
        return
    if message.text.strip() in {BTN_BACK_MENU, "/menu"}:
        await state.clear(); await show_menu(message, db); return
    entries = split_catalog_input(message.text)
    if not entries:
        await message.answer("Укажи название поставщика первой строкой."); return
    if len(entries) > 101:
        await message.answer("За сообщение можно указать поставщика и не более 100 товаров."); return
    supplier_name, product_names = entries[0], entries[1:]
    if len(supplier_name) > 120:
        await message.answer("Название поставщика длиннее 120 символов."); return
    spot_id = await current_spot_id(db, message.from_user.id)
    supplier_result = await db.add_supplier(int(spot_id), supplier_name, message.from_user.id)
    if supplier_result not in {"created", "restored", "duplicate"}:
        await message.answer("Не удалось добавить поставщика."); return
    supplier = await db.supplier_by_name(int(spot_id), supplier_name)
    if not supplier:
        await state.clear(); await show_menu(message, db, "Не удалось найти активного поставщика после добавления."); return
    created: list[str] = []; restored: list[str] = []; duplicates: list[str] = []; invalid: list[str] = []
    for product_name in product_names:
        if len(product_name) > 120:
            invalid.append(product_name); continue
        result = await db.add_product_to_catalog(int(spot_id), int(supplier["id"]), product_name, message.from_user.id)
        if result == "created": created.append(product_name)
        elif result == "restored": restored.append(product_name)
        elif result == "duplicate": duplicates.append(product_name)
        else: invalid.append(product_name)
    supplier_status = {"created": "Новый поставщик создан.", "restored": "Поставщик восстановлен.",
                       "duplicate": "Поставщик уже был в каталоге — использована существующая запись."}[supplier_result]
    await state.clear()
    await show_menu(message, db, format_batch_result(heading="Поставщик и продукция обработаны", supplier_name=supplier["name"],
        created=created, restored=restored, duplicates=duplicates, invalid=invalid, supplier_status=supplier_status))


@router.message(F.text == BTN_ADD_PRODUCT)
async def add_product_start(message: Message, db: Database, state: FSMContext):
    await state.clear()
    if not await manager_message_access(message, db): return
    spot_id = await current_spot_id(db, message.from_user.id)
    suppliers = await db.suppliers(int(spot_id))
    if not suppliers:
        await message.answer("Сначала добавь поставщика.", reply_markup=main_menu(True, message.from_user.id == db.admin_id)); return
    await send_searchable_choices(
        message, state, suppliers, lambda item: item["name"],
        target_state=BotStates.choosing_product_supplier, mapping_key="product_supplier_choices",
        prompt="Выбери поставщика:", search_builder=lambda item: f"{item['name']} {item['id']}",
    )


@router.message(BotStates.choosing_product_supplier, F.text)
async def product_supplier_selected(message: Message, db: Database, state: FSMContext):
    if not await manager_message_access(message, db): await state.clear(); return
    if message.text == BTN_BACK_MENU: await state.clear(); await show_menu(message, db); return
    data = await state.get_data(); supplier_id = (data.get("product_supplier_choices") or {}).get(message.text)
    if not supplier_id: await message.answer("Выбери поставщика кнопкой."); return
    spot_id = await current_spot_id(db, message.from_user.id)
    supplier = next((s for s in await db.suppliers(int(spot_id)) if int(s["id"]) == int(supplier_id)), None)
    if not supplier: await state.clear(); await show_menu(message, db, "Поставщик не найден."); return
    await state.update_data(new_product_supplier_id=int(supplier_id), new_product_supplier_name=supplier["name"])
    await state.set_state(BotStates.waiting_product_name)
    await message.answer(f"Поставщик: <b>{escape(supplier['name'])}</b>\nОтправь товары одним сообщением, каждый с новой строки. Максимум 100 позиций, 120 символов на название. Для отмены — /menu.", parse_mode="HTML")


@router.message(BotStates.waiting_product_name, F.text)
async def new_product_name_received(message: Message, db: Database, state: FSMContext):
    if not await manager_message_access(message, db): await state.clear(); return
    if message.text.strip() in {BTN_BACK_MENU, "/menu"}: await state.clear(); await show_menu(message, db); return
    names = split_catalog_input(message.text)
    if not names: await message.answer("Отправь хотя бы один товар, каждый с новой строки."); return
    if len(names) > 100: await message.answer("За одно сообщение можно добавить не более 100 товаров."); return
    data = await state.get_data(); supplier_id = data.get("new_product_supplier_id"); supplier_name = data.get("new_product_supplier_name", "поставщику")
    spot_id = await current_spot_id(db, message.from_user.id)
    if not supplier_id or not spot_id: await state.clear(); await show_menu(message, db, "Сессия добавления потеряна."); return
    created: list[str] = []; restored: list[str] = []; duplicates: list[str] = []; invalid: list[str] = []
    missing = False
    for name in names:
        if len(name) > 120: invalid.append(name); continue
        result = await db.add_product_to_catalog(int(spot_id), int(supplier_id), name, message.from_user.id)
        if result == "created": created.append(name)
        elif result == "restored": restored.append(name)
        elif result == "duplicate": duplicates.append(name)
        elif result == "supplier_not_found": missing = True; break
        else: invalid.append(name)
    await state.clear()
    if missing: await show_menu(message, db, "Не удалось завершить добавление: поставщик не найден."); return
    await show_menu(message, db, format_batch_result(heading="Добавление продукции завершено", supplier_name=supplier_name,
        created=created, restored=restored, duplicates=duplicates, invalid=invalid))


@router.message(F.text == BTN_DELETE_PRODUCT)
async def delete_product_start(message: Message, db: Database, state: FSMContext):
    await state.clear()
    if not await manager_message_access(message, db): return
    spot_id = await current_spot_id(db, message.from_user.id)
    suppliers = await db.suppliers_with_products(int(spot_id))
    if not suppliers: await show_product_management_menu(message, state); await message.answer("В каталоге пока нет продукции для удаления."); return
    await send_searchable_choices(
        message, state, suppliers, lambda item: item["name"],
        target_state=BotStates.choosing_delete_product_supplier, mapping_key="delete_product_supplier_choices",
        prompt="Выбери поставщика:", search_builder=lambda item: f"{item['name']} {item['id']}",
        back_text=BTN_BACK_CATALOG,
    )


@router.message(BotStates.choosing_delete_product_supplier, F.text)
async def delete_product_supplier_selected(message: Message, db: Database, state: FSMContext):
    if not await manager_message_access(message, db): await state.clear(); return
    if message.text == BTN_BACK_CATALOG: await show_catalog_management_menu(message, state); return
    data = await state.get_data(); supplier_id = (data.get("delete_product_supplier_choices") or {}).get(message.text)
    if not supplier_id: await message.answer("Выбери поставщика кнопкой."); return
    spot_id = await current_spot_id(db, message.from_user.id)
    supplier = next((s for s in await db.suppliers(int(spot_id)) if int(s["id"]) == int(supplier_id)), None)
    products = await db.catalog_for_supplier(int(spot_id), int(supplier_id))
    if not supplier or not products: await show_product_management_menu(message, state); await message.answer("У поставщика нет активной продукции."); return
    await state.update_data(selected_delete_product_supplier_id=int(supplier_id))
    search_products = [{"product_id": int(p["product_id"]), "product": p["product"], "is_stopped": p["is_stopped"]} for p in products]
    await send_searchable_choices(
        message, state, search_products,
        lambda item: f"{item['product']}{' · ⛔ В стоп-листе' if item['is_stopped'] else ''}",
        target_state=BotStates.choosing_delete_product, mapping_key="delete_product_choices",
        prompt=f"Выбери товар поставщика <b>{escape(supplier['name'])}</b>:", id_field="product_id",
        search_builder=lambda item: f"{item['product']} {supplier['name']}", back_text=BTN_BACK_CATALOG,
    )


@router.message(BotStates.choosing_delete_product, F.text)
async def delete_product_selected(message: Message, db: Database, state: FSMContext):
    if not await manager_message_access(message, db): await state.clear(); return
    if message.text == BTN_BACK_CATALOG: await show_catalog_management_menu(message, state); return
    data = await state.get_data(); product_id = (data.get("delete_product_choices") or {}).get(message.text)
    if not product_id: await message.answer("Выбери продукцию кнопкой."); return
    spot_id = await current_spot_id(db, message.from_user.id)
    supplier_id = data.get("selected_delete_product_supplier_id")
    products = await db.catalog_for_supplier(int(spot_id), int(supplier_id))
    product = next((p for p in products if int(p["product_id"]) == int(product_id)), None)
    if not product: await show_product_management_menu(message, state); await message.answer("Товар больше не найден."); return
    if product["is_stopped"]: await message.answer("Нельзя удалить товар, пока он находится в стоп-листе. Сначала убери его из стопа."); return
    await state.update_data(selected_delete_product_id=int(product_id), selected_delete_product_name=product["product"])
    await state.set_state(BotStates.confirming_delete_product)
    await message.answer(f"Подтверди удаление продукции <b>{escape(product['product'])}</b>?", reply_markup=choice_keyboard([BTN_CONFIRM_DELETE, BTN_CANCEL_DELETE], back_text=BTN_BACK_CATALOG), parse_mode="HTML")


@router.message(BotStates.confirming_delete_product, F.text)
async def confirm_delete_product(message: Message, db: Database, state: FSMContext):
    if not await manager_message_access(message, db): await state.clear(); return
    if message.text in {BTN_CANCEL_DELETE, BTN_BACK_CATALOG}: await show_product_management_menu(message, state); return
    if message.text != BTN_CONFIRM_DELETE: await message.answer("Выбери подтверждение или отмену."); return
    data = await state.get_data(); spot_id = await current_spot_id(db, message.from_user.id)
    result = await db.delete_product_from_catalog(int(spot_id), int(data.get("selected_delete_product_id")), message.from_user.id)
    name = data.get("selected_delete_product_name", "продукция")
    await show_product_management_menu(message, state)
    await message.answer(f"✅ Продукция <b>{escape(name)}</b> удалена." if result == "deleted" else "Удаление не выполнено: товар в стоп-листе или уже удалён.", parse_mode="HTML")


@router.message(F.text == BTN_DELETE_SUPPLIER)
async def delete_supplier_start(message: Message, db: Database, state: FSMContext):
    await state.clear()
    if not await manager_message_access(message, db): return
    spot_id = await current_spot_id(db, message.from_user.id); suppliers = await db.suppliers(int(spot_id))
    if not suppliers: await show_supplier_management_menu(message, state); await message.answer("Нет поставщиков для удаления."); return
    await send_searchable_choices(
        message, state, suppliers, lambda item: item["name"],
        target_state=BotStates.choosing_delete_supplier, mapping_key="delete_supplier_choices",
        prompt="Выбери поставщика для удаления:", search_builder=lambda item: f"{item['name']} {item['id']}",
        back_text=BTN_BACK_CATALOG,
    )


@router.message(BotStates.choosing_delete_supplier, F.text)
async def delete_supplier_selected(message: Message, db: Database, state: FSMContext):
    if not await manager_message_access(message, db): await state.clear(); return
    if message.text == BTN_BACK_CATALOG: await show_catalog_management_menu(message, state); return
    data = await state.get_data(); supplier_id = (data.get("delete_supplier_choices") or {}).get(message.text)
    if not supplier_id: await message.answer("Выбери поставщика кнопкой."); return
    spot_id = await current_spot_id(db, message.from_user.id)
    summary = await db.supplier_delete_summary(int(spot_id), int(supplier_id))
    if not summary: await show_supplier_management_menu(message, state); await message.answer("Поставщик не найден."); return
    if summary["stopped_count"]: await message.answer(f"Нельзя удалить поставщика: {summary['stopped_count']} его товаров в стоп-листе."); return
    await state.update_data(selected_delete_supplier_id=int(supplier_id), selected_delete_supplier_name=summary["name"], selected_delete_supplier_products_count=summary["products_count"])
    await state.set_state(BotStates.confirming_delete_supplier)
    await message.answer(f"Удалить поставщика <b>{escape(summary['name'])}</b> и скрыть его активные товары ({summary['products_count']})? История сохранится.",
                         reply_markup=choice_keyboard([BTN_CONFIRM_DELETE, BTN_CANCEL_DELETE], back_text=BTN_BACK_CATALOG), parse_mode="HTML")


@router.message(BotStates.confirming_delete_supplier, F.text)
async def confirm_delete_supplier(message: Message, db: Database, state: FSMContext):
    if not await manager_message_access(message, db): await state.clear(); return
    if message.text in {BTN_CANCEL_DELETE, BTN_BACK_CATALOG}: await show_supplier_management_menu(message, state); return
    if message.text != BTN_CONFIRM_DELETE: await message.answer("Выбери подтверждение или отмену."); return
    data = await state.get_data(); spot_id = await current_spot_id(db, message.from_user.id)
    result = await db.delete_supplier_from_catalog(int(spot_id), int(data.get("selected_delete_supplier_id")), message.from_user.id)
    await show_supplier_management_menu(message, state)
    if result == "deleted": await message.answer(f"✅ Поставщик <b>{escape(data.get('selected_delete_supplier_name', ''))}</b> удалён из активного каталога. История сохранена.", parse_mode="HTML")
    elif result == "active_stops": await message.answer("Удаление отменено: у поставщика появились товары в стоп-листе.")
    else: await message.answer("Поставщик уже удалён или не найден.")


# ---------------------------------------------------------------------------
# Stop-list actions
# ---------------------------------------------------------------------------


@router.message(F.text == BTN_ADD_STOP)
async def add_stop_start(message: Message, db: Database, state: FSMContext):
    allowed, _ = await get_access(db, message.from_user.id)
    if not allowed: await show_entry_menu(message, db); return
    await state.clear(); await send_stop_supplier_choices(message, db, state, "add")


@router.message(F.text == BTN_REMOVE_STOP)
async def remove_stop_start(message: Message, db: Database, state: FSMContext):
    allowed, _ = await get_access(db, message.from_user.id)
    if not allowed: await show_entry_menu(message, db); return
    await state.clear(); await send_stop_supplier_choices(message, db, state, "remove")


@router.message(BotStates.choosing_stop_supplier, F.text)
async def stop_supplier_selected(message: Message, db: Database, state: FSMContext):
    allowed, _ = await get_access(db, message.from_user.id); spot_id = await current_spot_id(db, message.from_user.id)
    if not allowed or not spot_id: await state.clear(); await show_entry_menu(message, db); return
    if message.text == BTN_BACK_MENU: await state.clear(); await show_menu(message, db); return
    data = await state.get_data(); supplier_id = (data.get("stop_supplier_choices") or {}).get(message.text)
    if not supplier_id: await message.answer("Выбери поставщика кнопкой."); return
    action = data.get("stop_action")
    products = await db.products_for_supplier(spot_id, int(supplier_id), stopped_only=(action == "remove"))
    if not products:
        await message.answer("У этого поставщика нет подходящих товаров.", reply_markup=choice_keyboard(list(data.get("stop_supplier_choices", {}))))
        return
    await state.update_data(selected_stop_supplier_id=int(supplier_id))
    title = "Выбери товар для добавления в стоп:" if action == "add" else "Выбери товар для удаления из стопа:"
    await send_searchable_choices(
        message, state, products, lambda item: item["name"],
        target_state=BotStates.choosing_stop_product, mapping_key="stop_product_choices",
        prompt=title, search_builder=lambda item: f"{item['name']} {item.get('id', '')}",
        back_text=BTN_BACK_SUPPLIERS,
    )


@router.message(BotStates.choosing_stop_product, F.text)
async def stop_product_selected(message: Message, db: Database, state: FSMContext):
    allowed, is_manager = await get_access(db, message.from_user.id); spot_id = await current_spot_id(db, message.from_user.id)
    if not allowed or not spot_id: await state.clear(); await show_entry_menu(message, db); return
    data = await state.get_data()
    if message.text == BTN_BACK_MENU: await state.clear(); await show_menu(message, db); return
    if message.text == BTN_BACK_SUPPLIERS:
        suppliers = await db.suppliers(spot_id, only_with_stopped=(data.get("stop_action") == "remove"))
        prompt = "Выбери поставщика:" 
        await send_searchable_choices(
            message, state, suppliers, lambda item: item["name"],
            target_state=BotStates.choosing_stop_supplier, mapping_key="stop_supplier_choices",
            prompt=prompt, search_builder=lambda item: f"{item['name']} {item['id']}", back_text=BTN_BACK_MENU,
        )
        return
    product_id = (data.get("stop_product_choices") or {}).get(message.text)
    if not product_id: await message.answer("Выбери продукцию кнопкой."); return
    if data.get("stop_action") == "add":
        changed = await db.add_to_stop(spot_id, int(product_id), message.from_user.id)
        result = "✅ Товар добавлен в стоп-лист." if changed else "Этот товар уже находится в стоп-листе."
    elif data.get("stop_action") == "remove":
        changed = await db.remove_from_stop(spot_id, int(product_id), message.from_user.id)
        result = "✅ Товар убран из стоп-листа." if changed else "Этот товар уже отсутствует в стоп-листе."
    else:
        await state.clear(); await show_menu(message, db, "Не удалось определить действие. Начни заново."); return
    await state.clear(); await show_menu(message, db, result)


# ---------------------------------------------------------------------------
# Employees and audit log (always scoped to the current spot)
# ---------------------------------------------------------------------------


@router.message(F.text == BTN_EMPLOYEES)
async def employees_handler(message: Message, db: Database, state: FSMContext):
    await state.clear()
    if not await manager_message_access(message, db): return
    await send_employee_list(message, db, state)


async def send_manager_employee_candidate_list(message: Message, db: Database, state: FSMContext) -> None:
    spot_id = await current_spot_id(db, message.from_user.id)
    spot = await db.get_spot(int(spot_id)) if spot_id else None
    if not spot_id or not spot:
        await state.clear()
        await show_entry_menu(message, db)
        return
    users = await db.list_employee_candidates()
    if not users:
        await state.update_data(manager_employee_candidate_choices={})
        await state.set_state(BotStates.choosing_manager_employee_candidate)
        await message.answer(
            "Нет свободных пользователей для назначения. Пользователи, уже ожидающие или имеющие доступ сотрудника к другому споту, здесь не показываются.",
            reply_markup=choice_keyboard([], back_text=BTN_BACK_EMPLOYEES),
        )
        return
    await send_searchable_choices(
        message, state, users,
        lambda user: f"{user['full_name']} · {user['telegram_id']}",
        target_state=BotStates.choosing_manager_employee_candidate,
        mapping_key="manager_employee_candidate_choices",
        prompt=(f"<b>Выдача доступа сотруднику · {escape(spot['name'])}</b>\n"
                "Найди пользователя по имени, username или Telegram ID:"),
        id_field="telegram_id",
        search_builder=lambda user: f"{user['full_name']} {user['telegram_id']} @{user.get('username') or ''}",
        back_text=BTN_BACK_EMPLOYEES,
        extra_texts=[BTN_ENTER_TELEGRAM_ID],
        placeholder="Поиск пользователей",
    )


@router.message(BotStates.choosing_manager_employee_candidate, F.text)
async def manager_employee_candidate_selected(message: Message, db: Database, state: FSMContext, bot: Bot):
    if not await manager_message_access(message, db):
        await state.clear()
        return
    if message.text == BTN_BACK_EMPLOYEES:
        await send_employee_list(message, db, state)
        return
    if message.text == BTN_ENTER_TELEGRAM_ID:
        await state.set_state(BotStates.waiting_employee_telegram_id)
        await message.answer("Отправь Telegram ID сотрудника. Пользователь должен хотя бы один раз запустить бота через /start.")
        return
    data = await state.get_data()
    user_id = (data.get("manager_employee_candidate_choices") or {}).get(message.text)
    if not user_id:
        await message.answer("Выбери пользователя кнопкой или воспользуйся поиском.")
        return
    spot_id = await current_spot_id(db, message.from_user.id)
    result = await db.assign_employee(int(spot_id), int(user_id), message.from_user.id)
    if result in {"created", "restored"}:
        try:
            spot = await db.get_spot(int(spot_id))
            await bot.send_message(int(user_id), f"✅ Тебе выдан доступ сотрудника к споту «{spot['name']}». Напиши /start, чтобы войти.")
        except Exception:
            pass
        await message.answer("✅ Доступ сотрудника выдан." if result == "created" else "✅ Доступ сотрудника восстановлен.")
    elif result == "already_assigned":
        await message.answer("Пользователь уже закреплён за другим спотом как сотрудник.")
    elif result == "already_member_here":
        await message.answer("У пользователя уже есть активный доступ к этому споту.")
    else:
        await message.answer("Не удалось выдать доступ. Возможно, пользователь уже получил назначение или больше не доступен.")
    await send_employee_list(message, db, state)


async def send_employee_list(message: Message, db: Database, state: FSMContext) -> None:
    spot_id = await current_spot_id(db, message.from_user.id)
    spot = await db.get_spot(int(spot_id)) if spot_id else None
    if not spot_id or not spot:
        await state.clear()
        await show_entry_menu(message, db)
        return
    members = await db.spot_members(
        int(spot_id), role="employee", statuses=["pending", "approved", "blocked", "rejected"]
    )
    counts = {
        status: sum(1 for row in members if row["status"] == status)
        for status in ("approved", "blocked", "pending", "rejected")
    }
    prompt = (
        f"<b>👥 Сотрудники спота {escape(spot['name'])}</b>\n"
        f"Активных: {counts['approved']} · Заблокировано: {counts['blocked']} · "
        f"Ожидают: {counts['pending']} · Отклонены/отозваны: {counts['rejected']}\n\n"
        "Выбери сотрудника или выдай доступ по Telegram ID:"
    )
    if not members:
        await state.set_state(BotStates.choosing_employee)
        await message.answer(
            prompt,
            reply_markup=choice_keyboard([BTN_GRANT_EMPLOYEE], back_text=BTN_BACK_MENU),
            parse_mode="HTML",
        )
        return
    await send_searchable_choices(
        message, state, members,
        lambda user: f"{user['full_name']} · {user['telegram_id']} · {user['status']}",
        target_state=BotStates.choosing_employee, mapping_key="employee_choices",
        prompt=prompt, id_field="telegram_id",
        search_builder=lambda user: f"{user['full_name']} {user['telegram_id']} @{user.get('username') or ''} {user['status']}",
        back_text=BTN_BACK_MENU, extra_texts=[BTN_GRANT_EMPLOYEE],
    )


@router.message(BotStates.choosing_employee, F.text)
async def employee_selected(message: Message, db: Database, state: FSMContext):
    if not await manager_message_access(message, db):
        await state.clear()
        return
    if message.text == BTN_BACK_MENU:
        await state.clear()
        await show_menu(message, db)
        return
    if message.text == BTN_GRANT_EMPLOYEE:
        await send_manager_employee_candidate_list(message, db, state)
        return
    data = await state.get_data()
    user_id = (data.get("employee_choices") or {}).get(message.text)
    if not user_id:
        await message.answer("Выбери сотрудника кнопкой или воспользуйся поиском.")
        return
    spot_id = await current_spot_id(db, message.from_user.id)
    members = await db.spot_members(
        int(spot_id), role="employee", statuses=["pending", "approved", "blocked", "rejected"]
    )
    user = next((member for member in members if int(member["telegram_id"]) == int(user_id)), None)
    if not user:
        await send_employee_list(message, db, state)
        await message.answer("Сотрудник не найден.")
        return
    request = next((r for r in await db.pending_requests("employee", int(spot_id)) if int(r["telegram_id"]) == int(user_id)), None)
    await state.update_data(selected_employee_id=int(user_id), selected_employee_request_id=int(request["id"]) if request else None)
    await state.set_state(BotStates.choosing_employee_action)
    labels = {
        "pending": "ожидает подтверждения", "approved": "доступ активен",
        "blocked": "доступ заблокирован", "rejected": "заявка отклонена / права отозваны",
    }
    actions = {
        "pending": [BTN_EMPLOYEE_APPROVE, BTN_EMPLOYEE_REJECT],
        "approved": [BTN_EMPLOYEE_BLOCK, BTN_REVOKE_EMPLOYEE],
        "blocked": [BTN_EMPLOYEE_UNBLOCK, BTN_REVOKE_EMPLOYEE],
        "rejected": [BTN_GRANT_EMPLOYEE],
    }.get(user["status"], [])
    await message.answer(
        f"<b>{escape(user['full_name'])}</b>\nTelegram ID: <code>{user['telegram_id']}</code>\n"
        f"Username: @{escape(user['username']) if user['username'] else 'не указан'}\n"
        f"Статус: <b>{labels[user['status']]}</b>\n\nВыбери действие:",
        parse_mode="HTML",
        reply_markup=choice_keyboard(actions, back_text=BTN_BACK_MENU, extra_texts=[BTN_BACK_EMPLOYEES]),
    )


@router.message(BotStates.waiting_employee_telegram_id, F.text)
async def grant_employee_by_telegram_id(message: Message, db: Database, state: FSMContext, bot: Bot):
    data = await state.get_data()
    admin_spot_id = data.get("_permission_admin_spot_id")
    if admin_spot_id:
        if not await admin_message_access(message, db):
            await state.clear()
            return
        spot_id = int(admin_spot_id)
        back_to_admin = True
    else:
        if not await manager_message_access(message, db):
            await state.clear()
            return
        spot_id = await current_spot_id(db, message.from_user.id)
        back_to_admin = False
    raw_id = message.text.strip()
    if not raw_id.isdigit():
        await message.answer("Telegram ID должен состоять только из цифр. Отправь ID ещё раз.")
        return
    result = await db.assign_employee(int(spot_id), int(raw_id), message.from_user.id)
    if result in {"created", "restored"}:
        try:
            spot = await db.get_spot(int(spot_id))
            await bot.send_message(int(raw_id), f"✅ Тебе выдан доступ сотрудника к споту «{spot['name']}». Напиши /start, чтобы войти.")
        except Exception:
            pass
        await message.answer("✅ Доступ сотрудника выдан." if result == "created" else "✅ Доступ сотрудника восстановлен.")
        if back_to_admin:
            await send_admin_employee_list(message, db, state, int(spot_id))
        else:
            await send_employee_list(message, db, state)
    elif result == "already_assigned":
        await message.answer("Этот пользователь уже привязан к другому споту. Один сотрудник может иметь только один спот.")
    elif result == "already_member_here":
        await message.answer("У этого сотрудника уже есть активный доступ к текущему споту.")
        if back_to_admin:
            await send_admin_employee_list(message, db, state, int(spot_id))
        else:
            await send_employee_list(message, db, state)
    elif result == "user_not_found":
        await message.answer("Пользователь не найден. Он должен сначала запустить бота командой /start.")
    elif result == "forbidden":
        await state.clear()
        await message.answer("Нет прав выдавать доступ этому споту.")
    else:
        await message.answer("Не удалось выдать доступ. Проверь Telegram ID и попробуй снова.")


@router.message(BotStates.choosing_employee_action, F.text)
async def employee_action_selected(message: Message, db: Database, state: FSMContext, bot: Bot):
    if not await manager_message_access(message, db): await state.clear(); return
    if message.text == BTN_BACK_MENU: await state.clear(); await show_menu(message, db); return
    if message.text == BTN_BACK_EMPLOYEES: await send_employee_list(message, db, state); return
    data = await state.get_data(); user_id = data.get("selected_employee_id"); request_id = data.get("selected_employee_request_id")
    spot_id = await current_spot_id(db, message.from_user.id)
    if not user_id or not spot_id: await state.clear(); await show_menu(message, db); return
    notify_text = None
    if message.text == BTN_EMPLOYEE_APPROVE:
        changed = await db.decide_access_request(int(request_id), message.from_user.id, True) if request_id else await db.set_membership_status(int(user_id), spot_id, "employee", "approved", message.from_user.id)
        result_text = "✅ Заявка сотрудника подтверждена."; notify_text = "✅ Управляющий подтвердил твой доступ. Напиши /start, чтобы открыть меню."
    elif message.text == BTN_EMPLOYEE_REJECT:
        changed = await db.decide_access_request(int(request_id), message.from_user.id, False) if request_id else await db.set_membership_status(int(user_id), spot_id, "employee", "rejected", message.from_user.id)
        result_text = "Заявка сотрудника отклонена."; notify_text = "Твоя заявка на доступ отклонена управляющим."
    elif message.text == BTN_EMPLOYEE_BLOCK:
        changed = await db.set_membership_status(int(user_id), spot_id, "employee", "blocked", message.from_user.id)
        result_text = "🚫 Доступ сотрудника заблокирован."; notify_text = "Твой доступ к Surf Stock Bot временно приостановлен управляющим."
    elif message.text == BTN_EMPLOYEE_UNBLOCK:
        changed = await db.set_membership_status(int(user_id), spot_id, "employee", "approved", message.from_user.id)
        result_text = "✅ Доступ сотрудника восстановлен."; notify_text = "✅ Управляющий восстановил твой доступ. Напиши /start, чтобы открыть меню."
    elif message.text == BTN_REVOKE_EMPLOYEE:
        changed = await db.set_membership_status(int(user_id), spot_id, "employee", "rejected", message.from_user.id)
        result_text = "❎ Права сотрудника отозваны. Его история сохранена."; notify_text = "Твои права сотрудника этого спота отозваны управляющим. История и данные сохранены."
    elif message.text == BTN_GRANT_EMPLOYEE:
        changed = await db.assign_employee(int(spot_id), int(user_id), message.from_user.id)
        result_text = "✅ Доступ сотрудника выдан повторно."; notify_text = "✅ Управляющий повторно выдал тебе доступ. Напиши /start."
    else:
        await message.answer("Выбери действие кнопкой."); return
    success = changed is True or changed in {"approved", "rejected", "created", "restored"}
    if not success:
        if changed == "already_assigned":
            await message.answer("Сотрудник уже привязан к другому споту.")
        elif changed == "already_member_here":
            await message.answer("У сотрудника уже есть активный доступ к этому споту.")
        else:
            await message.answer("Не удалось изменить доступ. Возможно, статус уже изменился или сотрудник активен на другом споте.")
        await send_employee_list(message, db, state); return
    try:
        if message.text in {BTN_EMPLOYEE_BLOCK, BTN_REVOKE_EMPLOYEE, BTN_EMPLOYEE_REJECT}:
            await bot.send_message(int(user_id), notify_text, reply_markup=ReplyKeyboardRemove())
        else:
            await bot.send_message(int(user_id), notify_text)
    except Exception:
        pass
    await message.answer(result_text)
    await send_employee_list(message, db, state)


@router.message(F.text == BTN_HISTORY)
async def history_handler(message: Message, db: Database, state: FSMContext):
    await state.clear()
    context = await db.get_context(message.from_user.id)
    if message.from_user.id == db.admin_id and context and context.get("mode") == "admin":
        spots = await db.list_spots(active_only=False)
    else:
        allowed, is_manager = await get_access(db, message.from_user.id)
        if not allowed or not is_manager:
            await message.answer("История доступна управляющему или администратору."); return
        spots = await db.user_memberships(message.from_user.id, role="manager", approved_only=True)
    if not spots: await message.answer("Нет спотов для просмотра истории."); return
    await send_searchable_choices(
        message, state, spots, lambda item: item.get("name", item.get("spot_name")),
        target_state=BotStates.choosing_history_spot, mapping_key="history_spot_choices",
        prompt="Выбери спот для просмотра истории действий:",
        id_field="id" if spots and "id" in spots[0] else "spot_id",
        search_builder=lambda item: f"{item.get('name', item.get('spot_name'))} {item.get('id', item.get('spot_id'))}",
        back_text=BTN_BACK_ADMIN if message.from_user.id == db.admin_id and context and context.get("mode") == "admin" else BTN_BACK_MENU,
    )


def _history_action_names() -> dict[str, str]:
    return {
        "ADD_STOP": "Добавил в стоп", "REMOVE_STOP": "Убрал из стопа",
        "CREATE_PRODUCT": "Добавил продукцию", "CREATE_SUPPLIER": "Добавил поставщика",
        "DELETE_PRODUCT": "Удалил продукцию", "DELETE_SUPPLIER": "Удалил поставщика",
        "RESTORE_PRODUCT": "Восстановил продукцию", "RESTORE_SUPPLIER": "Восстановил поставщика",
        "CREATE_SPOT": "Создал спот", "RENAME_DEFAULT_SPOT": "Переименовал старый спот",
        "ASSIGN_MANAGER": "Назначил управляющего", "GRANT_MANAGER": "Выдал права управляющего",
        "REVOKE_MANAGER": "Отозвал права управляющего", "BLOCK_MANAGER": "Заблокировал управляющего",
        "APPROVE_MANAGER": "Подтвердил управляющего", "REJECT_MANAGER": "Отклонил управляющего",
        "APPROVE_EMPLOYEE": "Подтвердил сотрудника", "REJECT_EMPLOYEE": "Отклонил сотрудника",
        "GRANT_EMPLOYEE": "Выдал права сотрудника", "REVOKE_EMPLOYEE": "Отозвал права сотрудника",
        "BLOCK_EMPLOYEE": "Заблокировал сотрудника", "BLOCK_USER": "Заблокировал доступ",
        "RESTORE_USER": "Восстановил доступ", "DELETE_SPOT": "Архивировал спот",
    }


async def send_history_action_choices(message: Message, db: Database, state: FSMContext, spot_id: int) -> None:
    spot = await db.get_spot(int(spot_id))
    if not spot:
        await state.clear()
        await message.answer("Спот не найден.")
        return
    rows = await db.audit_recent(int(spot_id), 5000)
    if not rows:
        await state.update_data(history_spot_id=int(spot_id))
        await state.set_state(BotStates.choosing_history_action)
        await message.answer(
            f"История действий спота <b>{escape(spot['name'])}</b> пока пуста.",
            reply_markup=choice_keyboard([], back_text=BTN_BACK_HISTORY_SPOTS), parse_mode="HTML",
        )
        return
    names = _history_action_names()
    records = {str(int(row["id"])): dict(row) for row in rows}
    await state.update_data(history_spot_id=int(spot_id), history_action_records=records)
    await send_searchable_choices(
        message, state, rows,
        lambda row: f"{str(row['created_at'])[:16]} · {names.get(row['action'], row['action'])} · "
                    f"{row.get('product') or row.get('details') or 'действие'}",
        target_state=BotStates.choosing_history_action, mapping_key="history_action_choices",
        prompt=f"<b>История действий · {escape(spot['name'])}</b>\nПоказаны последние {len(rows)} записей. Выбери запись или воспользуйся поиском:",
        id_field="id",
        search_builder=lambda row: f"{row['created_at']} {names.get(row['action'], row['action'])} "
                                   f"{row['action']} {row.get('product') or ''} {row.get('details') or ''} {row['actor_id']}",
        back_text=BTN_BACK_HISTORY_SPOTS, placeholder="Поиск по истории",
    )


@router.message(BotStates.choosing_history_spot, F.text)
async def history_spot_selected(message: Message, db: Database, state: FSMContext):
    data = await state.get_data()
    spot_id = (data.get("history_spot_choices") or {}).get(message.text)
    context = await db.get_context(message.from_user.id)
    back = BTN_BACK_ADMIN if message.from_user.id == db.admin_id and context and context.get("mode") == "admin" else BTN_BACK_MENU
    if message.text == back:
        await state.clear()
        await show_menu(message, db)
        return
    if not spot_id:
        await message.answer("Выбери спот кнопкой или воспользуйся поиском.")
        return
    if message.from_user.id != db.admin_id:
        memberships = await db.user_memberships(message.from_user.id, role="manager", approved_only=True)
        if not any(int(item["spot_id"]) == int(spot_id) for item in memberships):
            await state.clear()
            await message.answer("Нет доступа к истории этого спота.")
            return
    await send_history_action_choices(message, db, state, int(spot_id))


@router.message(BotStates.choosing_history_action, F.text)
async def history_action_selected(message: Message, db: Database, state: FSMContext):
    data = await state.get_data()
    spot_id = int(data.get("history_spot_id") or 0)
    context = await db.get_context(message.from_user.id)
    back_to_menu = BTN_BACK_ADMIN if message.from_user.id == db.admin_id and context and context.get("mode") == "admin" else BTN_BACK_MENU
    if message.from_user.id != db.admin_id:
        memberships = await db.user_memberships(message.from_user.id, role="manager", approved_only=True)
        if not any(int(item["spot_id"]) == spot_id for item in memberships):
            await state.clear()
            await message.answer("Нет доступа к истории этого спота.")
            return
    if message.text == BTN_BACK_HISTORY_SPOTS:
        await history_handler(message, db, state)
        return
    if message.text == BTN_BACK_HISTORY:
        await send_history_action_choices(message, db, state, spot_id)
        return
    if message.text == back_to_menu:
        await state.clear()
        await show_menu(message, db)
        return
    action_id = (data.get("history_action_choices") or {}).get(message.text)
    if not action_id:
        await message.answer("Выбери запись кнопкой или воспользуйся поиском.")
        return
    row = (data.get("history_action_records") or {}).get(str(action_id))
    if not row:
        await send_history_action_choices(message, db, state, spot_id)
        await message.answer("Запись больше недоступна. Список обновлён.")
        return
    names = _history_action_names()
    title = names.get(row["action"], row["action"])
    lines = [
        f"<b>{escape(title)}</b>",
        f"Спот ID: <code>{spot_id}</code>",
        f"Дата: <code>{escape(str(row['created_at']))}</code>",
        f"Инициатор Telegram ID: <code>{row['actor_id']}</code>",
    ]
    if row.get("product"):
        lines.append(f"Продукция: <b>{escape(str(row['product']))}</b>")
    if row.get("details"):
        lines.append(f"Подробности: {escape(str(row['details']))}")
    await message.answer(
        "\n".join(lines),
        reply_markup=choice_keyboard([], back_text=BTN_BACK_HISTORY),
        parse_mode="HTML",
    )

    # The detail card has a single return button; retain the selected spot/list.
    await state.update_data(history_last_selected_id=str(action_id))


# ---------------------------------------------------------------------------
# Fallback
# ---------------------------------------------------------------------------


@router.message(F.text == BTN_BACK_MENU)
async def back_to_main_menu(message: Message, db: Database, state: FSMContext):
    await state.clear(); await show_menu(message, db)


@router.message()
async def fallback_handler(message: Message, db: Database):
    context = await db.get_context(message.from_user.id)
    if context and context.get("mode") == "admin" and message.from_user.id == db.admin_id:
        markup = admin_menu()
    else:
        allowed, is_manager = await get_access(db, message.from_user.id)
        if not allowed:
            return
        markup = main_menu(is_manager, message.from_user.id == db.admin_id)
    text = "Бот не принимает Excel-файлы. Каталог заполняется вручную через меню." if message.document else "Не понял сообщение. Используй кнопки на клавиатуре или команду /menu."
    await message.answer(text, reply_markup=markup)
