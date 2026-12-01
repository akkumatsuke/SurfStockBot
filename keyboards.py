from __future__ import annotations

from aiogram.types import KeyboardButton, ReplyKeyboardMarkup

# Main employee/manager menu
BTN_LIST = "📋 Текущий стоп-лист"
BTN_CATALOG = "📦 Имеющаяся продукция"
BTN_ADD_STOP = "➕ Добавить в стоп"
BTN_REMOVE_STOP = "➖ Убрать из стопа"
BTN_MANAGE_CATALOG = "⚙️ Изменить каталог"
BTN_MANAGE_PRODUCTS = "📦 Продукция"
BTN_MANAGE_SUPPLIERS = "🏭 Поставщики"
BTN_ADD_SUPPLIER = "➕ Добавить поставщика"
BTN_ADD_PRODUCT = "➕ Добавить продукцию"
BTN_DELETE_SUPPLIER = "➖ Удалить поставщика"
BTN_DELETE_PRODUCT = "➖ Удалить продукцию"
BTN_CONFIRM_DELETE = "✅ Да, удалить"
BTN_CANCEL_DELETE = "❌ Отмена"
BTN_BACK_CATALOG = "⬅️ К управлению каталогом"
BTN_BACK_MENU = "⬅️ В меню"
BTN_BACK_SUPPLIERS = "⬅️ К поставщикам"
BTN_BACK_EMPLOYEES = "⬅️ К списку сотрудников"
BTN_EMPLOYEES = "👥 Сотрудники"
BTN_HISTORY = "🕘 История действий"
BTN_EMPLOYEE_APPROVE = "✅ Подтвердить сотрудника"
BTN_EMPLOYEE_REJECT = "❌ Отклонить заявку"
BTN_EMPLOYEE_BLOCK = "🚫 Заблокировать сотрудника"
BTN_EMPLOYEE_UNBLOCK = "✅ Восстановить доступ"
BTN_REVOKE_EMPLOYEE = "❎ Отозвать права сотрудника"

# Entry and context switching
BTN_ENTER_ADMIN = "👑 Администратор"
BTN_ENTER_MANAGER = "☕ Управляющий"
BTN_ADMIN_MANAGER_PANEL = "☕ Панель управляющего"
BTN_ENTER_EMPLOYEE = "👤 Сотрудник"
BTN_REQUEST_EMPLOYEE = "📝 Запросить доступ сотрудника"
BTN_REQUEST_MANAGER = "📝 Запросить права управляющего"
BTN_SWITCH_SPOT = "🔄 Сменить спот"
BTN_BACK_ADMIN = "👑 В панель администратора"

# Global administrator menu
BTN_ADMIN_SPOTS = "🏬 Все споты"
BTN_ADD_SPOT = "➕ Добавить спот"
BTN_MANAGE_SPOTS = "⚙️ Редактировать споты"
BTN_DELETE_SPOT = "🗑 Удалить спот"
BTN_MANAGER_REQUESTS = "👔 Заявки управляющих"
BTN_SPOT_DATA = "📊 Данные спота"
BTN_ASSIGN_SELF = "✅ Назначить меня управляющим"
BTN_SKIP_ASSIGN = "⏭ Пока не назначать"
BTN_APPROVE_MANAGER = "✅ Подтвердить управляющего"
BTN_REJECT_MANAGER = "❌ Отклонить заявку"
BTN_BLOCK_MANAGER = "🚫 Заблокировать управляющего"
BTN_UNBLOCK_MANAGER = "✅ Восстановить управляющего"
BTN_REVOKE_MANAGER = "❎ Отозвать права управляющего"
BTN_GRANT_MANAGER = "➕ Назначить управляющего"
BTN_GRANT_EMPLOYEE = "➕ Выдать доступ сотруднику"
BTN_ENTER_TELEGRAM_ID = "⌨️ Ввести Telegram ID"
BTN_SEARCH = "🔎 Поиск"
BTN_BACK_SEARCH = "⬅️ Назад к списку"
BTN_BACK_HISTORY = "⬅️ К истории"
BTN_BACK_HISTORY_SPOTS = "⬅️ К выбору спота"

# Administrator spot details
BTN_SPOT_OVERVIEW = "ℹ️ Сводка спота"
BTN_SPOT_PRODUCTS = "📦 Продукция спота"
BTN_SPOT_STOPLIST = "📋 Стоп-лист спота"
BTN_SPOT_STAFF = "👥 Сотрудники спота"
BTN_SPOT_MANAGER = "👔 Управляющий спота"
BTN_BACK_SPOT_DATA = "⬅️ К выбору спота"


def _reply_keyboard(rows: list[list[str]], placeholder: str | None = None) -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=label) for label in row] for row in rows if row],
        resize_keyboard=True,
        is_persistent=True,
        input_field_placeholder=placeholder,
    )


def main_menu(is_manager: bool, is_admin: bool = False) -> ReplyKeyboardMarkup:
    rows = [[BTN_LIST, BTN_CATALOG], [BTN_ADD_STOP, BTN_REMOVE_STOP]]
    if is_manager:
        rows.extend([[BTN_MANAGE_CATALOG], [BTN_EMPLOYEES, BTN_HISTORY], [BTN_SWITCH_SPOT], [BTN_REQUEST_MANAGER]])
    if is_admin:
        rows.append([BTN_BACK_ADMIN])
    return _reply_keyboard(rows, "Выбери действие")


def admin_menu() -> ReplyKeyboardMarkup:
    return _reply_keyboard(
        [[BTN_ADMIN_SPOTS, BTN_MANAGE_SPOTS], [BTN_MANAGER_REQUESTS, BTN_SPOT_DATA], [BTN_HISTORY], [BTN_ADMIN_MANAGER_PANEL]],
        "Панель администратора",
    )


def choice_keyboard(
    labels: list[str],
    *,
    back_text: str | None = BTN_BACK_MENU,
    final_text: str | None = None,
    extra_texts: list[str] | None = None,
    placeholder: str = "Выбери вариант",
    columns: int = 1,
) -> ReplyKeyboardMarkup:
    safe_labels = [str(label)[:64] for label in labels]
    rows: list[list[str]] = []
    columns = max(1, columns)
    for index in range(0, len(safe_labels), columns):
        rows.append(safe_labels[index:index + columns])
    if final_text:
        rows.append([final_text])
    if extra_texts:
        rows.extend([[text] for text in extra_texts])
    if back_text:
        rows.append([back_text])
    return _reply_keyboard(rows or [[back_text or BTN_BACK_MENU]], placeholder)
