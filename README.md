# AutoTube — kunlik YouTube Shorts + Instagram Reels agenti

Har kuni (Moskva vaqti):

| Vaqt | Agent | Nima qiladi |
|---|---|---|
| 09:00 | analyst | YouTube va Instagram statistikasini yig'adi |
| 11:00 | planner | Telegramga 3 ta mavzu yuboradi, siz bittasini bosasiz |
| 11:00–12:45 | producer + publisher | Ssenariy, inglizcha ovoz, video va subtitr tayyorlaydi; YouTube Shorts va Instagram Reels'ga joylaydi. 12:00 gacha tanlamasangiz, 1-mavzuni o'zi oladi |
| 21:00 | reporter | Telegramga kunlik hisobot yuboradi |

Hammasi **bepul**: GitHub Actions, Gemini, Edge TTS, Pexels, YouTube/Instagram/Telegram API.

---

## Sozlash (bir marta, taxminan 1 soat)

Har bir qadamda olingan kalitni **GitHub → repo → Settings → Secrets and variables → Actions → New repository secret** ga shu nom bilan qo'ying.

### 1. GitHub repo
1. github.com da akkaunt oching.
2. Yangi **Public** repo yarating (Instagram videoni ochiq havoladan oladi, shuning uchun repo public bo'lishi kerak). Bu papkadagi hamma faylni yuklang.
3. **Settings → Actions → General → Workflow permissions → Read and write** ni yoqing.

### 2. Telegram bot
1. Telegramda **@BotFather** → `/newbot` → nom bering → token keladi → `TELEGRAM_BOT_TOKEN`.
2. Botingizga `/start` yozing.
3. Brauzerda `https://api.telegram.org/bot<TOKEN>/getUpdates` ni oching. `"chat":{"id":123456789` dagi raqamni oling → `TELEGRAM_CHAT_ID`.

### 3. Gemini (ssenariy yozadi)
aistudio.google.com → **Get API key** → `GEMINI_API_KEY`.

### 4. Pexels (bepul videolar)
pexels.com/api → ro'yxatdan o'ting → `PEXELS_API_KEY`.

### 5. YouTube
1. console.cloud.google.com → yangi loyiha yarating → **YouTube Data API v3** ni yoqing (Enable).
2. **OAuth consent screen** → External → ma'lumotlarni to'ldiring → **Publish app** (holati "In production" bo'lsin; "Testing" holatida token 7 kunda o'chib qoladi).
3. **Credentials → Create credentials → OAuth client ID → Desktop app** → `YT_CLIENT_ID` va `YT_CLIENT_SECRET`.
4. O'z kompyuteringizda: `pip install requests` va keyin `python scripts/get_youtube_token.py CLIENT_ID CLIENT_SECRET`. Kanal egasi akkauntida "Allow" bosing. Chiqqan token → `YT_REFRESH_TOKEN`.
5. ⚠️ **Muhim:** Google auditdan o'tmagan API loyihalar orqali yuklangan videolar **private** bo'lib qoladi. Shuning uchun "YouTube API Services – Audit and Quota Extension Form" ni to'ldiring (bepul, bir necha hafta oladi). Ungacha videolar Studio'da turadi va ularni qo'lda Public qilasiz.

### 6. Instagram
1. Instagram akkauntni **Professional (Business yoki Creator)** ga o'tkazing va Facebook sahifaga ulang.
2. developers.facebook.com → **Create App** → **Instagram API** (Facebook Login orqali) qo'shing.
3. Graph API Explorer'da `instagram_basic, instagram_content_publish, pages_show_list, pages_read_engagement, instagram_manage_insights` ruxsatlari bilan token oling. Keyin uni **long-lived** (60 kunlik) tokenga almashtiring → `IG_ACCESS_TOKEN`.
4. `me/accounts?fields=instagram_business_account` so'rovidan chiqqan id → `IG_USER_ID`.
5. Token 60 kunda tugaydi, uni yangilab turish kerak (eslatma qo'yib qo'ying).

### 7. Ixtiyoriy
- `AFFILIATE_TEXT` (secret): har bir video tavsifiga qo'shiladigan matn, masalan `💰 My favorite budgeting app: https://...`.
- `NICHE` (**Variables** bo'limida): mavzuni o'zgartirish uchun. Standart qiymati: `US personal finance money tips`.

---

## Sinab ko'rish
GitHub → **Actions → AutoTube daily → Run workflow** → `step` maydoniga `plan` deb yozing. Telegramga 3 ta mavzu kelishi kerak. Bittasini bosing, keyin `produce` ni ishga tushiring.

Kompyuterda kalitlarsiz sinash uchun: `python -m autotube plan --dry-run`.

## Xavfsizlik va qoidalar
- Kalitlar faqat GitHub Secrets'da turadi, kodda hech qanday parol yo'q.
- Har kuni mavzuni **siz** tanlaysiz. Bu YouTube "inauthentic content" qoidasi uchun muhim, chunki to'liq avtomatik qolip videolar pul topmaydi.
- Har bir videoda "Not financial advice" yozuvi bor.
