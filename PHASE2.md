# Phase 2: تحليلات YouTube واقتراح المحتوى

البوت بيقرا أرقام القناة، ويحفظها، ويبعت تقارير على تليجرام. **ما بيغيرش أي حاجة على YouTube** ولا في مواعيد النشر.

## المقاييس: المتاح فعلاً
| المقياس | المصدر |
|---|---|
| المشاهدات، دقايق المشاهدة، متوسط المدة والنسبة، المشتركين المكتسبين والمفقودين | Analytics API |
| منحنى الاحتفاظ (فيديو واحد في كل طلب) | Analytics API |
| شورتس ولا طويل (`creatorContentType`) وكلمات البحث | Analytics API |
| Impressions و CTR للصورة المصغرة | Reporting API (`channel_reach_basic_a1`)، أول تقرير بعد حوالي يومين |
| المشاهدين العائدين | **غير متاح** في أي API. شوفه في Studio |

"غير متاح" معناها مفيش بيانات. الصفر معناه إن YouTube قال صفر.

## اللي اتعمل
- **قاعدة البيانات:** `analytics.json` مثبت في جروب تليجرام خاص بيه.
- **التقارير:** يومي، وأسبوعي يوم الأحد. الأوامر: `/stats /top_videos /watchtime /subscribers /best_topics /content_ideas /weekly_report`. أوامر `/gen` و`/publish` زي ما هي.
- **درجة الأداء:** 40% احتفاظ + 35% مشاهدات + 25% مشتركين، مقارنة بنفس النوع، بعد 3 أيام و30 مشاهدة على الأقل.
- **الأفكار:** Gemini بيقترح ويقيّم، والكود بيحسب التكرار والأداء السابق. الأوزان تتغير بـ `CONTENT_WEIGHTS`. من مصادر الترند: قائمة الأكثر رواجاً الرسمية في مصر.
- **الاحتفاظ:** بدايات ضعيفة، وأماكن النزول ووقتها في أي مشهد. التوقيت مش دليل على السبب.
- **التجارب:** اقتراح A/B يدوي لما يبقى فيه 1000 ظهور و14 يوم و5 فيديوهات للمقارنة، ومرة واحدة لكل فيديو. الصورتين البديلتين بيتبعتوا على تليجرام وقت الرفع.
- **مواعيد النشر:** بتظهر لما يبقى فيه 5 فيديوهات على الأقل في كل ميعاد، ومعاها ميعادين على الأقل.
- **الاعتمادية:** صفحات، إعادة محاولة بتأخير متزايد (5 مرات)، حد 150 طلب للتشغيلة، وحفظ بعد كل مرحلة.

## الملفات
- جديدة: `scripts/yt_api.py` `analytics.py` `analytics_store.py` `collect.py` `insights.py` `reports.py` `ideas.py` `guidance.py` `authorize_analytics.py`، و`.github/workflows/analytics.yml`، و`tests/test_phase2.py`
- متعدلة: `bot_server/orchestrator_bot.py` `scripts/run_pipeline.py` `short.py` `storyboard_gen.py`، وملفين الـ workflows القدام، و`tests/test_phase1.py`

## الصلاحيات
`youtube.readonly` و`yt-analytics.readonly`، في token **منفصل**. الـ token بتاع الرفع ما بيتلمسش.

## خطوات التشغيل
1. **Google Cloud** (نفس مشروع الرفع): فعّل `YouTube Data API v3` و`YouTube Analytics API` و`YouTube Reporting API`.
2. في OAuth consent screen خلي الحالة **In production**. في وضع Testing الـ refresh token بينتهي بعد 7 أيام.
3. **اعمل الـ token** بواحدة من الطريقتين، وبنفس حساب القناة:
   - على كمبيوتر: اعمل OAuth client نوعه Desktop app، وبعدين `pip install google-auth-oauthlib` و`python scripts/authorize_analytics.py client_secret.json`.
   - من المتصفح: اعمل OAuth client نوعه Web application، وضيف `https://developers.google.com/oauthplayground` في redirect URIs. في OAuth Playground، من الإعدادات اختار "Use your own OAuth credentials"، واطلب الصلاحيتين، وبدّل الكود بـ tokens. القيمة: `{"client_id":"...","client_secret":"...","refresh_token":"..."}`
4. **تليجرام:** اعمل جروب خاص جديد، وضيف البوت admin بصلاحية Pin messages.
5. **GitHub Secrets:** `YT_ANALYTICS_TOKEN_JSON` و`TG_ANALYTICS_CHAT_ID`. ما تحطهمش في Variables ولا في الكود.
6. اعمل merge، وبعدين Actions ← Analytics ← Run workflow ← `collect`، وبعده `stats`.
7. لو `bot_server` شغال عندك، حدّثه وأعد تشغيله. الـ `GH_TOKEN` الحالي كفاية.
8. اختياري (Variables): `USE_ANALYTICS_GUIDANCE=true` يخلي ملاحظات التحليل والأفكار تدخل في كتابة القصص. مقفول افتراضياً.

## الحصص
- Data API: حوالي 10 وحدات في التشغيلة لـ 200 فيديو، من 10,000 في اليوم.
- Analytics وReporting: عادةً أقل من 50 طلب. أول تشغيلة أكتر بسبب تقارير 30 يوم، واللي ما يلحقش بيكمل بعدها.
- Gemini: طلب في التقرير الأسبوعي، وطلب في اليوم على الأكثر لو طلبت `/content_ideas`.

## القيود
- **ما اتجربش على Google ولا Telegram ولا Gemini الحقيقيين.** كل الاختبارات بردود وهمية، والـ workflow ما اتشغلش على Actions.
- وحدة الـ CTR (كسر ولا نسبة) مش واضحة في وثائق Google، والكود بيستنتجها. قارن أول رقم بـ Studio.
- الأرقام بتتأخر يومين أو تلاتة، وأيامها بتوقيت المحيط الهادي.
- تقرير أعلى الفيديوهات حده 200. الباقي بيتحدث 20 في التشغيلة، ونوعه (شورت/طويل) بيتخمن من المدة.
- الموضوع والأسلوب بيتسجلوا للحلقات اللي لسه في أرشيف Phase 1، وللشورتس اللي هتترفع بعد الـ merge. الفيديوهات القديمة بعنوانها بس.
- "Playlist" هي اللي متسجلة في `PLAYLISTS_JSON` للسلسلة، مش عضوية الفيديو الفعلية.
- [A/B test](https://support.google.com/youtube/answer/16391400) من Studio على الكمبيوتر بس، ومالوش API، ومش للشورتس.
- الـ repository عام، فسجلات Actions ظاهرة. كود التحليلات ما بيطبعش أرقام ولا عناوين.
- الأوامر بتاخد دقيقة أو اتنين. لو بعت أكتر من أمرين ورا بعض، GitHub ممكن يلغي المستني.
