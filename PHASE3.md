# Phase 3: نمو القناة، القوائم، والاسترجاع من الأعطال

## ⚠️ أهم معلومة
حسب [YouTube](https://support.google.com/youtube/answer/12843009)، من **1 فبراير 2027** المتقدمين الجداد لبرنامج الشركاء محتاجين 1,000 مشترك و**8,000 ساعة** مشاهدة عامة في 365 يوم، أو **20 مليون** مشاهدة شورتس في 90 يوم. قبلها: 4,000 ساعة أو 10 ملايين.
وسياسة [المحتوى غير الأصيل](https://support.google.com/youtube/answer/1311392) ممكن ترفض القنوات اللي بتنتج فيديوهات متكررة بقالب واحد. الكود بيقلل الخطر، **ومش بيضمن القبول**.

## البنية
| الجزء | بيشتغل فين | بيعمل إيه |
|---|---|---|
| الإنتاج (`run_pipeline.py`, `short.py`) | workflow الحلقة والشورت | تقويم ← سيناريو ← فحص جودة ← صوت ورندر ← فحص تقني ← رفع ← صورة |
| التحليلات والنمو (`analytics.py`) | workflow Analytics | أرقام، قوائم، روابط، تقارير |
| التحكم (`orchestrator_bot.py`) | البوت عندك | أوامر، إيقاف وتشغيل، إعادة رفع |

الذاكرة في تليجرام: `state.json` و`shorts.json` و`analytics.json`.

**مراحل الحلقة:** `generated → rendered → backed_up → upload_started → upload_confirmed → thumbnail`، والقوائم متسجلة لكل فيديو في `analytics.json`.

## اللي اتعمل
- **القوائم:** 4 سلاسل + قائمة لكل الحلقات الطويلة. بيقرا الموجود على YouTube قبل أي إضافة، وبيستخدم القائمة اللي بنفس الاسم أو اللي في `PLAYLISTS_JSON`. بيشيل التكرار، ويرتب القوائم اللي هو عملها بس. **مقفول لحد ما تحط `PLAYLIST_SYNC=true`**.
- **ترابط الحلقات:** روابط لحلقات مشابهة في وصف الحلقة الجديدة، وإشارة طبيعية لحلقات فاتت. تعديل أوصاف الفيديوهات القديمة اختياري (`UPDATE_OLD_DESCRIPTIONS=true`).
- **من الشورت للطويل:** 3 شورتس بحد أقصى للحلقة ومن المشاهد القوية بس، وقياس المشاهدات الجاية من رابط الشورت (`SHORTS_CONTENT_LINKS`).
- **التقويم:** `PUBLISH_CALENDAR` بأيام وساعات للطويل والشورت المستقل والشورت المستخرج. من غيره كل حاجة زي ما هي. شورت واحد في اليوم بحد أقصى.
- **فحص الجودة:** قبل الصوت والرندر. بيقيّم البداية والترابط والدقة والأصالة والعنوان والسياسات، ويقيس التكرار، ويبعت تقرير. **شغال افتراضياً وبيمنع النشر** لو: المتوسط أقل من 6، أو البداية أقل من 4، أو الدقة أقل من 5، أو السياسات أقل من 7. بعد رفضين في اليوم بيقف لبكرة. الفيديو والصوت والصورة ليهم الفحص التقني من Phase 1.
- **الاسترجاع:** لو الرفع اتقطع، بيسأل YouTube الأول. لو لقى الفيديو يكمل من غير رفع تاني. لو ما لقاهوش يستنى `/retry_upload confirm`. لو مش قادر يسأل، ما يرفعش. والصورة المصغرة بتتجرب تاني 3 مرات.
- **لوحة الأهلية:** أرقام تقديرية، وساعات الشورتس لوحدها.

## أوامر تليجرام
`/dashboard /calendar /playlists /recommendations /next_episode /weekly_report`
`/pause_publishing` بيوقف workflows النشر، و`/resume_publishing confirm` بيرجعها، و`/retry_upload [short] confirm`. كلها لـ `ADMIN_ID` بس.
الإيقاف مش بيلغي الفيديوهات المجدولة على YouTube ولا التشغيلة الشغالة.

## الملفات (Phase 3)
- جديدة: `scripts/` فيها `channel_links.py growth.py playlists.py publish_calendar.py quality.py recovery.py sequencing.py`، و`tests/test_phase3.py`، و`PHASE3.md`
- متعدلة: `run_pipeline.py short.py analytics.py collect.py yt_api.py series.py packaging.py storyboard_gen.py extract.py authorize_analytics.py orchestrator_bot.py`، والـ3 workflows، و`tests/test_phase1.py test_phase2.py`

## GitHub Secrets
| Secret | لازم؟ |
|---|---|
| `GEMINI_API_KEY` `TG_BOT_TOKEN` `TG_STATE_CHAT_ID` `TG_ASSETS_CHAT_ID` `TG_BACKUP_CHAT_ID` `YT_TOKEN_JSON` | موجودين من الأول |
| `TG_ANALYTICS_CHAT_ID` `YT_ANALYTICS_TOKEN_JSON` | للتحليلات والاسترجاع التلقائي |
| `YT_MANAGE_TOKEN_JSON` | للقوائم بس |

## صلاحيات OAuth
| Token | Scope |
|---|---|
| الرفع (موجود) | `youtube.upload` |
| القراءة | `youtube.readonly` و`yt-analytics.readonly` |
| الإدارة | `youtube.force-ssl`. دي صلاحية واسعة، فحافظ على الـ secret |

## المتغيرات (اختيارية)
`PLAYLIST_SYNC` `UPDATE_OLD_DESCRIPTIONS` `PUBLISH_CALENDAR` `QUALITY_GATE` (block/warn/off) `QUALITY_MIN` `SHORT_SOURCE` `USE_ANALYTICS_GUIDANCE` `CONTENT_WEIGHTS` `PLAYLISTS_JSON` `MIN_MINUTES`

مثال: `{"long":{"days":["sat","mon","wed"],"hour":12},"short":{"hour":18},"extracted":{"days":["fri"]}}`
الساعة اللي قبل ميعاد الـ cron مش هتتظبط: الشورت هينزل بعد التشغيل بربع ساعة.

## جدول GitHub Actions (UTC؛ مصر UTC+2 شتاءً و+3 صيفاً)
- الحلقة: `17 3,5,7,9,11 * * *`
- الشورت: `17 13 * * *`
- Analytics والقوائم: `43 6 * * *`

## تقدير الحصص ([التكاليف](https://developers.google.com/youtube/v3/determine_quota_cost))
- Data API (10,000 في اليوم): القراءة اليومية حوالي 30 وحدة، وإضافة حلقة لقائمتين 100، والصورة 50. أول مزامنة 2,000 وحدة بحد أقصى (40 تعديل).
- `videos.insert` ليه حصة منفصلة 100 في اليوم، والمستخدم 2.
- Analytics: عادةً أقل من 60 طلب، بحد 150.
- Gemini: طلب زيادة للجودة في كل حلقة وكل شورت.

## الاختبارات
`python -m pytest tests` (محتاج FFmpeg وpytest)، وكلها بخدمات وهمية. ما اتنشرش أي فيديو.

## خطوات النشر
1. نفّذ خطوات `PHASE2.md` (الـ APIs، token القراءة، جروب التحليلات).
2. للقوائم: `python scripts/authorize_analytics.py client_secret.json manage` (أو OAuth Playground بصلاحية `youtube.force-ssl`)، واحفظه في `YT_MANAGE_TOKEN_JSON`.
3. افتح Pull Request من `phase-3-growth` (فيه Phase 1 و2). قبل الـ merge شغّل الحلقة والشورت بوضع `preview` على الفرع.
4. اعمل merge، وشغّل Analytics بأمر `collect` وبعده `dashboard` و`playlists` (معاينة).
5. لو المعاينة تمام، حط `PLAYLIST_SYNC=true`.
6. حدّث `bot_server` وأعد تشغيله. الـ `GH_TOKEN` محتاج صلاحية Actions: write.

## القيود
- **ما اتجربش على YouTube ولا Gemini ولا Telegram الحقيقيين، ولا على GitHub Actions.**
- فحص الجودة هو Gemini بيراجع Gemini: بيمسك الأخطاء الواضحة بس، ومش بيضمن الدقة.
- Related video و end screen و A/B للصور من Studio بس.
- ساعات المشاهدة ومشاهدات الشورتس تقدير (`engagedViews`، أعلى 200 فيديو). الرقم الرسمي في تبويب Earn.
- الاسترجاع بيطابق العنوان ووقت الرفع في آخر 50 فيديو. ما تغيرش العنوان قبل ما يتأكد.
- رسومات `assets/` واللي في جروب الأصول، حقوقها مسؤوليتك؛ الكود ما يقدرش يتأكد منها.
