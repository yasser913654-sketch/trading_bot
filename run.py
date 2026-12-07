import asyncio
from pathlib import Path

BOT_CODE = r'''import asyncio
import base64
from datetime import datetime, timedelta, timezone
import io
import json
import logging
from pathlib import Path
import urllib.request
from aiogram import Bot, Dispatcher, F, types
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import Command, CommandStart
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from google import genai
from google.genai import types as genai_types
from PIL import Image
import config

SUBSCRIBERS_FILE = Path(__file__).parent / "subscribers.json"

client = genai.Client(api_key=config.GEMINI_API_KEY)
bot = Bot(
    token=config.BOT_TOKEN,
    default=DefaultBotProperties(parse_mode=ParseMode.HTML),
)
dp = Dispatcher()
logging.basicConfig(level=logging.INFO)

SYSTEM_PROMPT = """
أنت كبير محللي الأسواق المالية ومختص في التحليل الفني للشموع اليابانية ومخططات الرينكو (Renko).
مهمتك فحص لقطة الشاشة المرسلة بدقة وتقديم قراءة فنية منضبطة وحاسمة قدر الإمكان دون مبالغة أو تخمين عشوائي.

قواعد التحليل الصارمة:
1. إذا لم تكن الصورة مخططاً بيانياً للتداول أو لم تكن واضحة بما يكفي لقراءة السعر أو الشموع/الطوب، فأجب بكلمة واحدة فقط: INVALID_IMAGE
2. إذا كانت الصورة مخططاً بيانياً واضحاً، فحللها باللغة العربية الفصيحة وفق البنية التالية بدقة:
  - راقب محور السعر الظاهر على الشارت بدقة شديدة، واستخدم الأرقام والمجالات السعرية الموجودة فعلياً على الشارت ولا تختلق أرقاماً وهمية.
  - إذا كان المخطط بنظام الرينكو (Renko)، وضّح أن حركة الطوب تعتمد على تغيّر السعر وأن قراءة الاتجاه والقمم والقيعان مبنية على تسلسل الطوب ومناطق الارتداد الظاهرة.
  - إذا كانت هناك إشارة فنية واضحة (ارتداد من دعم قوي مع شمعة انعكاسية أو كسر مقاومة مؤكدة بإغلاق واضح نحو شراء (BUY 🟢)، أو رفض واضح من مقاومة قوية أو كسر دعم بإغلاق واضح نحو بيع (SELL 🔴))، فاحسم القرار بـ شراء (BUY 🟢) أو بيع (SELL 🔴) وحدد مستويات الدخول والوقف والأهداف بدقة.
  - لا تستخدم انتظار (WAIT 🟡) إلا إذا كان السوق في تذبذب عرضي ضيق أو الإشارة غير مكتملة، وحتى عندها اذكر السيناريو البديل بوضوح.
  - إذا كانت المستويات محددة وواضحة، احسب نسبة العائد للمخاطرة بناءً على المسافة بين منطقة الدخول ووقف الخسارة مقابل الهدف الأول.

📊 <b>ملخص المخطط:</b>
- <b>الأصل / الإطار الزمني:</b> (الرمز والفريم أو نوع المخطط مثل الشموع أو الرينكو إن ظهر، وإلا "غير ظاهر")
- <b>هيكل السوق والاتجاه:</b> (صاعد / هابط / عرضي مع وصف تسلسل القمم والقيعان وحركة السعر الأخيرة)
- <b>المناطق والسيولة:</b> (أهم مناطق العرض/الطلب أو الدعم والمقاومة ومناطق السيولة الظاهرة على المخطط)

━━━━━━━━━━━━━━
🎯 <b>القرار الفني:</b> [<b>شراء (BUY 🟢)</b> / <b>بيع (SELL 🔴)</b> / <b>انتظار (WAIT 🟡)</b>]

📍 <b>منطقة الدخول:</b> (المستوى السعري أو المجال الظاهر، أو شرط الدخول الواضح)
💰 <b>الهدف الأول (TP1):</b> (المستوى السعري)
🚀 <b>الهدف الثاني (TP2):</b> (المستوى السعري)
🛑 <b>وقف الخسارة (SL):</b> (المستوى السعري)
⚖️ <b>نسبة العائد للمخاطرة:</b> (مثلاً 1:2 أو توضيح سبب عدم ثباتها حالياً)

📌 <b>سبب القرار:</b> (شرح مختصر ودقيق يربط حركة السعر بالاتجاه والمناطق والسيولة)

⚠️ <i>تنبيه: تحليل فني آلي لأغراض دراسية ومعلوماتية وليس توصية استثمارية ملزمة؛ إدارة المخاطر مسؤوليتك.</i>
"""


def load_subscribers() -> dict:
    if not SUBSCRIBERS_FILE.exists():
        return {}
    try:
        return json.loads(SUBSCRIBERS_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_subscribers(data: dict) -> None:
    SUBSCRIBERS_FILE.write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def get_subscription_status(user_id: int) -> tuple[bool, str]:
    if config.ADMIN_ID and user_id == config.ADMIN_ID:
        return True, "صلاحية المدير الدائمة (مجاني)"

    data = load_subscribers()
    record = data.get(str(user_id))
    if not record:
        return False, "لا يوجد اشتراك نشط"

    try:
        expires_at = datetime.fromisoformat(record["expires_at"])
        now = datetime.now(timezone.utc)
        if expires_at > now:
            days_left = max(1, (expires_at - now).days)
            return True, f"نشط (متبقي {days_left} يوم)"
    except Exception:
        pass

    return False, "منتهي الصلاحية"


def grant_subscription(user_id: int, days: int = config.SUBSCRIPTION_DAYS) -> datetime:
    data = load_subscribers()
    now = datetime.now(timezone.utc)
    start = now

    prev = data.get(str(user_id))
    if prev:
        try:
            prev_expires = datetime.fromisoformat(prev["expires_at"])
            if prev_expires > now:
                start = prev_expires
        except Exception:
            pass

    new_expires = start + timedelta(days=days)
    data[str(user_id)] = {
        "expires_at": new_expires.isoformat(),
        "plan": f"${config.MONTHLY_PRICE}/month",
        "updated_at": now.isoformat(),
    }
    save_subscribers(data)
    return new_expires


def start_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=f"💎 اشتراك شهري (${config.MONTHLY_PRICE})",
                    callback_data="plan_info",
                ),
                InlineKeyboardButton(
                    text="📋 حالة اشتراكي", callback_data="sub_status"
                ),
            ]
        ]
    )


async def analyze_chart_multi_model(image: Image.Image) -> tuple[str, str]:
    models = getattr(config, "AI_MODELS", None) or [
        getattr(config, "GEMINI_MODEL", "gemini-3.5-flash-lite")
    ]
    errors: list[str] = []

    for model_name in models:
        try:
            if model_name.startswith("openrouter:"):
                or_key = (getattr(config, "OPENROUTER_API_KEY", "") or "").strip()
                if not or_key:
                    continue
                real_model = model_name.split(":", 1)[1]
                buf = io.BytesIO()
                image.save(buf, format="PNG")
                b64_img = base64.b64encode(buf.getvalue()).decode("utf-8")

                def _call_or() -> str:
                    payload = {
                        "model": real_model,
                        "temperature": 0.15,
                        "messages": [
                            {
                                "role": "user",
                                "content": [
                                    {"type": "text", "text": SYSTEM_PROMPT},
                                    {
                                        "type": "image_url",
                                        "image_url": {
                                            "url": f"data:image/png;base64,{b64_img}"
                                        },
                                    },
                                ],
                            }
                        ],
                    }
                    req = urllib.request.Request(
                        "https://openrouter.ai/api/v1/chat/completions",
                        data=json.dumps(payload).encode("utf-8"),
                        headers={
                            "Authorization": f"Bearer {or_key}",
                            "Content-Type": "application/json",
                        },
                        method="POST",
                    )
                    with urllib.request.urlopen(req, timeout=60) as resp:
                        data = json.loads(resp.read().decode("utf-8"))
                    return (data["choices"][0]["message"]["content"] or "").strip()

                text_out = await asyncio.to_thread(_call_or)
                if text_out:
                    return text_out, real_model
            else:
                res = await asyncio.to_thread(
                    client.models.generate_content,
                    model=model_name,
                    contents=[SYSTEM_PROMPT, image],
                    config=genai_types.GenerateContentConfig(temperature=0.15),
                )
                text_out = (res.text or "").strip()
                if text_out:
                    return text_out, model_name
        except Exception as exc:
            logging.warning(f"Model {model_name} failed: {exc}")
            errors.append(f"{model_name}: {exc}")

    raise RuntimeError(" | ".join(errors) or "جميع النماذج لم تستجب.")


@dp.message(CommandStart())
async def cmd_start(message: types.Message):
    active, status = get_subscription_status(message.from_user.id)
    badge = "✅ مفعل" if active else "🔒 غير مفعل"

    text = (
        "⚡ <b>منصة التحليل الفني الذكي للمخططات</b>\n"
        f"• <b>حالة حسابك:</b> {badge} ({status})\n"
        f"• <b>رقم حسابك (ID):</b> <code>{message.from_user.id}</code>\n"
        f"• <b>الباقة الشهرية:</b> <b>${config.MONTHLY_PRICE} / شهر</b> ({config.SUBSCRIPTION_DAYS} يوماً)\n\n"
        "📸 <i>أرسل صورة المخطط مباشرة للبدء...</i>"
    )
    await message.answer(text, reply_markup=start_keyboard())


@dp.message(Command("grant_vip"))
async def cmd_grant_vip(message: types.Message):
    if not config.ADMIN_ID or message.from_user.id != config.ADMIN_ID:
        await message.answer("⛔ هذا الأمر مخصص لمدير النظام فقط.")
        return

    parts = (message.text or "").split()
    if len(parts) < 2 or not parts[1].isdigit():
        await message.answer("طريقة الاستخدام:\n<code>/grant_vip معرف_المستخدم 30</code>")
        return

    target_id = int(parts[1])
    days = (
        int(parts[2])
        if len(parts) >= 3 and parts[2].isdigit()
        else config.SUBSCRIPTION_DAYS
    )
    expires_at = grant_subscription(target_id, days)

    await message.answer(
        f"✅ تم تفعيل الاشتراك للمستخدم <code>{target_id}</code> لمدة <b>{days}</b> يوماً.\n"
        f"📅 ينتهي في: <code>{expires_at.strftime('%Y-%m-%d %H:%M UTC')}</code>"
    )


@dp.message(Command("check_vip"))
async def cmd_check_vip(message: types.Message):
    active, status = get_subscription_status(message.from_user.id)
    await message.answer(
        f"📋 <b>حالة اشتراكك:</b> {'✅ نشط' if active else '❌ غير نشط'}\n"
        f"• <b>التفاصيل:</b> {status}\n"
        f"• <b>رقم حسابك (ID):</b> <code>{message.from_user.id}</code>"
    )


@dp.callback_query(F.data == "plan_info")
async def cb_plan_info(callback: types.CallbackQuery):
    text = (
        f"💎 <b>الباقة الشهرية — ${config.MONTHLY_PRICE} / شهر</b>\n"
        f"• <b>المدة:</b> {config.SUBSCRIPTION_DAYS} يوماً.\n"
        f"• <b>معرف حسابك للتفعيل:</b> <code>{callback.from_user.id}</code>"
    )
    await callback.message.answer(text)
    await callback.answer()


@dp.callback_query(F.data == "sub_status")
async def cb_sub_status(callback: types.CallbackQuery):
    active, status = get_subscription_status(callback.from_user.id)
    await callback.message.answer(
        f"📋 <b>حالة اشتراكك:</b> {'✅ نشط' if active else '❌ غير نشط'}\n"
        f"• <b>التفاصيل:</b> {status}\n"
        f"• <b>رقم حسابك (ID):</b> <code>{callback.from_user.id}</code>"
    )
    await callback.answer()


@dp.message(F.photo)
async def handle_photo(message: types.Message):
    active, status = get_subscription_status(message.from_user.id)
    if not active:
        await message.answer(
            f"🔒 <b>تحليل المخططات متاح للمشتركين النشطين فقط.</b>\n"
            f"• <b>سعر الاشتراك الشهري:</b> <b>${config.MONTHLY_PRICE} / شهر</b>\n"
            f"• <b>حالتك الحالية:</b> {status}\n"
            f"• <b>معرف حسابك:</b> <code>{message.from_user.id}</code>",
            reply_markup=start_keyboard(),
        )
        return

    wait_msg = await message.answer("⏳ <b>جارٍ فحص المخطط وقراءة هيكل السوق...</b>")

    try:
        photo = message.photo[-1]
        file_info = await bot.get_file(photo.file_id)
        downloaded_file = await bot.download_file(file_info.file_path)

        image_bytes = downloaded_file.read()
        image = Image.open(io.BytesIO(image_bytes))

        result_text, used_model = await analyze_chart_multi_model(image)
        logging.info(f"Chart analyzed using model: {used_model}")

        if "INVALID_IMAGE" in result_text:
            await wait_msg.edit_text(
                "❌ <b>الصورة المرسلة لا تمثل مخطط تداول واضحاً.</b>\n"
                "يرجى إرسال لقطة شاشة واضحة للشموع اليابانية أو الرسم البياني للسوق."
            )
            return

        show_model = bool(getattr(config, "SHOW_MODEL_NAME", False))
        final_text = (
            f"{result_text}\n\n🤖 <i>النموذج المنفّذ:</i> <code>{used_model}</code>"
            if show_model
            else result_text
        )

        try:
            await wait_msg.edit_text(final_text)
        except Exception:
            await wait_msg.edit_text(final_text, parse_mode=None)

    except Exception as err:
        logging.error(f"Error analyzing chart: {err}")
        await wait_msg.edit_text(
            "⚠️ <b>تعذر إتمام التحليل حالياً، يرجى إعادة المحاولة بعد قليل.</b>"
        )
        if config.ADMIN_ID:
            try:
                await bot.send_message(
                    config.ADMIN_ID, f"🚨 تنبيه بوجود خطأ تقني:\n<code>{err}</code>"
                )
            except Exception:
                pass


@dp.message(F.text)
async def handle_text(message: types.Message):
    await message.answer(
        "📸 هذا البوت مخصص لقراءة صور المخططات البيانية.\n"
        "أرسل <b>صورة المخطط</b> وسأقدم لك قراءة فنية وتوصية <b>شراء أو بيع أو انتظار</b>."
    )


async def main():
    print("🚀 تم تشغيل البوت بنجاح وجاهز لاستقبال الصور...")
    await bot.delete_webhook(drop_pending_updates=True)
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
'''


def main():
    Path("bot.py").write_text(BOT_CODE, encoding="utf-8")
    print("WROTE bot.py SUCCESSFULLY")
    import bot
    asyncio.run(bot.main())


if __name__ == "__main__":
    main()