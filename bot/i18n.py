from __future__ import annotations
from . import db

LANGS = {"fa": "🇮🇷 فارسی", "en": "🇬🇧 English", "ar": "🇸🇦 العربية", "ru": "🇷🇺 Русский", "es": "🇪🇸 Español"}
DEFAULT = "fa"
_cache: dict[int, str] = {}

# متن‌های ثابت: کلید -> {زبان: متن}. اگه ترجمه نبود فارسی نشون داده می‌شه.
TR = {
    "lang_btn": {"fa": "🌐 زبان / Language", "en": "🌐 Language", "ar": "🌐 اللغة", "ru": "🌐 Язык", "es": "🌐 Idioma"},
    "lang_pick": {"fa": "🌐 زبان خود را انتخاب کنید:", "en": "🌐 Choose your language:",
                  "ar": "🌐 اختر لغتك:", "ru": "🌐 Выберите язык:", "es": "🌐 Elige tu idioma:"},
    "lang_done": {"fa": "✅ زبان تغییر کرد.", "en": "✅ Language changed.", "ar": "✅ تم تغيير اللغة.",
                  "ru": "✅ Язык изменён.", "es": "✅ Idioma cambiado."},
    "home": {"fa": "🏠 منوی اصلی", "en": "🏠 Main menu", "ar": "🏠 القائمة الرئيسية", "ru": "🏠 Главное меню", "es": "🏠 Menú principal"},
    "welcome": {
        "en": "🌟 Dear {name}, welcome to {shop}!\nChoose one of the options below.",
        "ar": "🌟 {name} العزيز، أهلاً بك في {shop}!\nاختر أحد الخيارات أدناه.",
        "ru": "🌟 {name}, добро пожаловать в {shop}!\nВыберите один из вариантов ниже.",
        "es": "🌟 ¡{name}, te damos la bienvenida a {shop}!\nElige una de las opciones.",
    },
}

# عنوان دکمه‌های منو بر اساس کلید جدول buttons
BTN = {
    "buy": {"en": "Buy panel", "ar": "شراء لوحة", "ru": "Купить панель", "es": "Comprar panel"},
    "account": {"en": "My account", "ar": "حسابي", "ru": "Мой аккаунт", "es": "Mi cuenta"},
    "test": {"en": "Test panel", "ar": "لوحة تجريبية", "ru": "Тестовая панель", "es": "Panel de prueba"},
    "faq": {"en": "FAQ", "ar": "الأسئلة الشائعة", "ru": "Частые вопросы", "es": "Preguntas frecuentes"},
    "panels": {"en": "My panels", "ar": "لوحاتي", "ru": "Мои панели", "es": "Mis paneles"},
    "wallet": {"en": "Wallet", "ar": "المحفظة", "ru": "Кошелёк", "es": "Billetera"},
    "support": {"en": "Support", "ar": "الدعم", "ru": "Поддержка", "es": "Soporte"},
}


def t(key: str, lang: str = DEFAULT, **kw) -> str:
    d = TR.get(key, {})
    s = d.get(lang) or d.get(DEFAULT) or key
    return s.format(**kw) if kw else s


async def get_lang(uid: int) -> str:
    if uid in _cache:
        return _cache[uid]
    r = await db.row("SELECT lang FROM users WHERE tg_id=?", uid)
    lg = (r["lang"] if r and r["lang"] in LANGS else DEFAULT)
    _cache[uid] = lg
    return lg


async def set_lang(uid: int, lang: str) -> None:
    if lang in LANGS:
        await db.run("UPDATE users SET lang=? WHERE tg_id=?", lang, uid)
        _cache[uid] = lang


def btn_title(key: str, lang: str, default: str) -> str:
    """ترجمه‌ی عنوان دکمه؛ اگه ادمین عنوان رو دستی عوض کرده باشه همون می‌مونه."""
    return BTN.get(key, {}).get(lang) or default
