"""An object is shown only when the narrator actually says its name."""
import re

# drawing name -> the Arabic words that mean it (longer phrases win)
WORDS = """
money:فلوس,الفلوس,جنيه,جنيهات|coins:عملة,عملات,فكة|wallet:محفظة,المحفظة|piggybank:حصالة,الحصالة
phone:موبايل,تليفون|chart:رسم بياني|house:بيت صغير|car:عربية,سيارة|bank_card:كارت البنك,فيزا
clock:منبه|book:كتاب|bulb:لمبة|bread:عيش,رغيف,أرغفة|eggs:بيض,بيضة|wheat:قمح|gold:دهب,ذهب
apple:تفاح,تفاحة|bag:كيس|basket:سبت,سلة|bicycle:عجلة,بسكلتة|calculator:آلة حاسبة,الآلة الحاسبة
carrot:جزر,جزرة|coffee:قهوة|coupon:كوبون,خصم|dates:بلح,تمر|fish:سمك,سمكة|fridge:تلاجة,ثلاجة
gift:هدية|hourglass:ساعة رملية|key:مفتاح|laptop:لابتوب,كمبيوتر|medicine:دوا,دواء|oil:زيت,ازازة زيت
potato:بطاطس|safe:خزنة,الخزنة|scale:ميزان|shirt:قميص|shoes:جزمة,جزم,حذاء,كوتشي|sugar:سكر
tools:شاكوش,مفك,عدة التصليح|tv:تليفزيون,تلفزيون|ball:كورة|bus:أتوبيس,باص|envelope:ظرف,جواب
map:خريطة|schoolbag:شنطة المدرسة,شنطتها المدرسية,حقيبة المدرسة,حقيبتها المدرسية|toy:دبدوب,لعبة|treasure:كنز,صندوق الكنز|trophy:كأس البطولة,الجايزة
umbrella:شمسية|banana:موز,موزة|orange:برتقال,برتقالة|tomato:طماطم|onion:بصل,بصلة|rice:رز,أرز
flour:دقيق|milk:لبن,حليب|cheese:جبنة,جبن|honey:عسل|meat:لحمة,لحم|falafel:طعمية,فلافل|foul:فول,قدرة الفول
koshary:كشري|cake:كيكة,تورتة|juice:عصير|water:ازازة مية,كوباية مية,إزازة ميه|tea:شاي,كوباية شاي
pot:حلة,الحلة|pan:طاسة|plate:طبق,أطباق|spoon:معلقة,ملعقة,شوكة|chair:كرسي|table:ترابيزة,طاولة
bed:سرير|sofa:كنبة|lamp:أباجورة|fan:مروحة|washer:غسالة|stove:بوتاجاز|iron:مكواة|lantern:فانوس
broom:مقشة|pencil:قلم|notebook:كشكول,كراسة|ruler:مسطرة|scissors:مقص|calendar:النتيجة,التقويم
magnifier:عدسة مكبرة,العدسة المكبرة|stopwatch:ساعة إيقاف|target:الهدف|ladder:السلم الخشب,سلم خشب
paintbrush:فرشة الدهان,فرشة الألوان|shovel:جاروف,كوريك|wateringcan:رشاش المية|seeds:بذور,تقاوي
watch:ساعة إيد,ساعة يد|glasses:نضارة,نظارة|ring:خاتم|hat:برنيطة,طاقية|handbag:شنطة إيد
dress:فستان|socks:شراب,شرابات|receipt:فاتورة,الفاتورة,فواتير|pricetag:تيكت السعر,السعر
cart:عربية الخضار,عربية كارو|truck:عربية نقل,لوري|train:قطر,القطر,قطار|boat:مركب,فلوكة
plane:طيارة,طائرة|tuktuk:توكتوك
chicken:فرخة,فراخ,دجاجة|sheep:خروف|goat:معزة,عنزة|cow:بقرة|camel:جمل|donkey:حمار|horse:حصان
bucket:جردل|towel:فوطة|soap:صابونة,صابون|toothbrush:فرشة سنان|toothpaste:معجون سنان|heater:سخان|aircon:تكييف|charger:شاحن|plug:فيشة,بريزة|remote:ريموت|candle:شمعة|trashcan:زبالة,صفيحة الزبالة|jar:برطمان|lunchbox:لانش بوكس,علبة الأكل|chocolate:شوكولاتة|chips:شيبسي|icecream:آيس كريم,جيلاتي|sandwich:ساندوتش,سندوتش|candy:بونبون,حلويات|kite:طيارة ورق|tap:حنفية,الحنفية,حنفيات|duck:بطة,بط|rabbit:أرنب|cat:قطة,قط
"""


def normal(text: str) -> str:
    text = re.sub("[\u064B-\u0652\u0640]", "", text)
    return text.translate(str.maketrans("أإآةىؤئ", "اااهيوي"))


def _pattern(word: str) -> re.Pattern:
    w = re.escape(normal(word))
    if w.endswith("ه"):  # حصالة، حصالته، حصالتي
        w = w[:-1] + "(?:ه|ت(?:ه|ها|ي|ك|هم))"
    else:
        w += "(?:ه|ها|ي|ك|هم|ين|ات)?"
    return re.compile(rf"(?<!\w)(?:و|ف)?(?:ب|ل|ك|ع)?(?:ال|لل)?{w}(?!\w)")


TABLE = [(name, len(word), _pattern(word))
         for entry in WORDS.replace("\n", "|").split("|") if entry
         for name, words in [entry.split(":")] for word in words.split(",")]


def prop_for(text: str, available) -> str | None:
    """The most specific object named in the sentence, or nothing."""
    said = normal(text)
    hits = [(-size, m.start(), name) for name, size, rx in TABLE if name in available for m in [rx.search(said)] if m]
    return min(hits)[2] if hits else None
