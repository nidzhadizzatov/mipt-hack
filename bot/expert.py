"""M5: анкета эксперта /expert."""

from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from bot import texts, ui
from bot.api import ApiClient, ApiError
from core.store import Expert, Store
from core.taxonomy import INDUSTRIES, TOPICS

router = Router(name="expert")
router.message.filter(F.chat.type == ChatType.PRIVATE)
router.callback_query.filter(F.message.chat.type == ChatType.PRIVATE)


class Form(StatesGroup):
    name = State()
    contact = State()
    skills = State()
    industries = State()
    formats = State()
    hours = State()
    tags = State()


OPTIONS = {"industries": {k: TOPICS[k] for k in INDUSTRIES}, "formats": texts.FORMATS, "tags": TOPICS}
TITLES = {"industries": texts.FORM_INDUSTRIES, "formats": texts.FORM_FORMATS, "tags": texts.FORM_TAGS}

CANCEL = ui.cancel_keyboard("Form")


def picker(field: str, selected: list[str]):
    label = texts.CONFIRM if field == "tags" else texts.NEXT
    return ui.rows(*ui.toggles(f"form:{field}", OPTIONS[field], selected), [ui.button(label, f"form:{field}:done")], *CANCEL.inline_keyboard)


@router.message(Command("expert"))
async def begin(message: Message, state: FSMContext) -> None:
    await state.clear()
    await state.set_state(Form.name)
    await message.answer(texts.FORM_START, reply_markup=CANCEL)


@router.message(StateFilter(Form.name, Form.contact, Form.skills), F.text, ~F.text.startswith("/"))
async def text_field(message: Message, state: FSMContext, api: ApiClient) -> None:
    field = (await state.get_state()).split(":")[1]
    limit = 2000 if field == "skills" else 200
    if len(message.text) > limit:
        await message.answer(texts.TOO_LONG.format(limit=limit))
        return
    await state.update_data({field: message.text.strip()})
    if field == "name":
        await state.set_state(Form.contact)
        await message.answer(texts.FORM_CONTACT, reply_markup=CANCEL)
    elif field == "contact":
        await state.set_state(Form.skills)
        try:
            service = await api.ai_service()
        except ApiError:
            service = None  # модель недоступна, темы эксперт отметит сам
        notice = f"\n\n{texts.FORM_SKILLS_AI.format(service=service)}" if service else ""
        await message.answer(texts.FORM_SKILLS + notice, reply_markup=CANCEL)
    else:
        await state.set_state(Form.industries)
        await message.answer(texts.FORM_INDUSTRIES, reply_markup=picker("industries", []))


@router.message(Form.hours, F.text, ~F.text.startswith("/"))
async def hours(message: Message, state: FSMContext, api: ApiClient) -> None:
    value = message.text.strip()
    if not value.isdecimal() or not 1 <= int(value[:4]) <= 200:
        await message.answer(texts.FORM_HOURS_WRONG)
        return
    try:
        tags = (await api.extract_skills((await state.get_data())["skills"])).tags
    except ApiError:
        tags = []  # модуль недоступен: эксперт отметит темы сам
    await state.update_data(hours=int(value), tags=tags)
    await state.set_state(Form.tags)
    await message.answer(texts.FORM_TAGS, reply_markup=picker("tags", tags))


@router.message(StateFilter(Form.industries, Form.formats, Form.tags), ~F.text.startswith("/"))
async def use_buttons(message: Message) -> None:
    await message.answer(texts.USE_BUTTONS)


@router.callback_query(F.data.startswith("form:"))
async def pick(callback: CallbackQuery, state: FSMContext, store: Store) -> None:
    _, field, value = callback.data.split(":")
    if await state.get_state() != f"Form:{field}":
        await callback.answer(texts.FORM_EXPIRED, show_alert=True)
        return
    data = await state.get_data()
    selected = list(data.get(field, []))
    if value != "done":
        if value in OPTIONS[field]:
            selected.remove(value) if value in selected else selected.append(value)
            await state.update_data({field: selected})
            await ui.edit(callback, TITLES[field], picker(field, selected))
        await callback.answer()
        return
    if not selected:
        await callback.answer(texts.FORM_PICK_ONE, show_alert=True)
        return
    await callback.answer()
    if field == "industries":
        await state.set_state(Form.formats)
        await ui.edit(callback, texts.FORM_FORMATS, picker("formats", []))
    elif field == "formats":
        await state.set_state(Form.hours)
        await ui.edit(callback, texts.FORM_HOURS, CANCEL)
    else:
        await store.save_expert(Expert(
            user_id=callback.from_user.id, name=data["name"], contact=data["contact"], skills=data["skills"], hours=data["hours"],
            tags=tuple(selected), industries=tuple(data["industries"]), formats=tuple(data["formats"])))
        await state.clear()
        await ui.edit(callback, texts.FORM_DONE)
