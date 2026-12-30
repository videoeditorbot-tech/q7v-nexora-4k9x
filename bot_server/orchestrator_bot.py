import os
import requests
from telegram import Update
from telegram.ext import ApplicationBuilder, CommandHandler, ContextTypes

BOT_TOKEN = os.environ["TG_BOT_TOKEN"]
GH_TOKEN = os.environ["GH_TOKEN"]
GH_REPO = os.environ["GH_REPO"]  # owner/repo
ADMIN_ID = int(os.environ["ADMIN_ID"])  # رقم حسابك في تليجرام

def trigger_workflow(mode: str) -> str:
    url = f"https://api.github.com/repos/{GH_REPO}/actions/workflows/daily_episode.yml/dispatches"
    r = requests.post(
        url,
        headers={"Authorization": f"Bearer {GH_TOKEN}", "Accept": "application/vnd.github+json"},
        json={"ref": "phase-3-growth", "inputs": {"mode": mode}},
        timeout=20,
    )
    return "تم إرسال أمر التشغيل بنجاح" if r.status_code == 204 else f"فشل: {r.status_code} {r.text}"

async def run_gen(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        return
    await update.message.reply_text(trigger_workflow("preview"))

async def run_publish(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        return
    await update.message.reply_text(trigger_workflow("full"))

REPORTS = ["stats", "top_videos", "watchtime", "subscribers", "best_topics", "content_ideas", "weekly_report",
           "dashboard", "calendar", "playlists", "recommendations", "next_episode"]
CONTROLS = ["pause_publishing", "resume_publishing", "retry_upload"]
PRODUCTION = ["daily_episode.yml", "daily_short.yml"]


def github(method: str, path: str, **kwargs):
    return requests.request(method, f"https://api.github.com/repos/{GH_REPO}/actions/workflows/{path}",
                            headers={"Authorization": f"Bearer {GH_TOKEN}",
                                     "Accept": "application/vnd.github+json"}, timeout=20, **kwargs)


def control(command: str, args: list) -> str:
    """Pause and resume switch the workflows off and on. Risky ones need the word "confirm"."""
    confirmed = bool(args) and args[-1].lower() == "confirm"
    if command == "pause_publishing":
        ok = all(github("PUT", f"{w}/disable").status_code == 204 for w in PRODUCTION)
        return ("⏸ وقفت النشر التلقائي. الفيديوهات المجدولة على YouTube هتنزل في ميعادها، والتشغيلة الشغالة هتكمل."
                if ok else "فشل الإيقاف، وقّف الـ workflows من تاب Actions")
    if not confirmed:
        extra = "short " if command == "retry_upload" else ""
        return f"للتأكيد ابعت: /{command} confirm" + (f" أو /{command} {extra}confirm للشورت" if extra else "")
    if command == "resume_publishing":
        ok = all(github("PUT", f"{w}/enable").status_code == 204 for w in PRODUCTION)
        return "▶️ رجعت النشر التلقائي" if ok else "فشل التشغيل، فعّل الـ workflows من تاب Actions"
    workflow = PRODUCTION[1] if args[0].lower() == "short" else PRODUCTION[0]
    r = github("POST", f"{workflow}/dispatches", json={"ref": "phase-3-growth", "inputs": {"mode": "retry_upload"}})
    return "هتأكد من YouTube الأول وبعدين أرفع لو مش موجود" if r.status_code == 204 else f"فشل: {r.status_code}"


async def run_control(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        return
    command = update.message.text.split()[0].lstrip("/").split("@")[0].lower()
    await update.message.reply_text(control(command, context.args or []))

def trigger_report(command: str) -> str:
    url = f"https://api.github.com/repos/{GH_REPO}/actions/workflows/analytics.yml/dispatches"
    r = requests.post(
        url,
        headers={"Authorization": f"Bearer {GH_TOKEN}", "Accept": "application/vnd.github+json"},
        json={"ref": "phase-3-growth", "inputs": {"command": command}},
        timeout=20,
    )
    return "بجهز التقرير، هيوصلك خلال دقيقة أو اتنين" if r.status_code == 204 else f"فشل: {r.status_code} {r.text}"

async def run_report(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        return
    command = update.message.text.split()[0].lstrip("/").split("@")[0].lower()
    await update.message.reply_text(trigger_report(command))

def main():
    app = ApplicationBuilder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("gen", run_gen))
    app.add_handler(CommandHandler("publish", run_publish))
    app.add_handler(CommandHandler(REPORTS, run_report))
    app.add_handler(CommandHandler(CONTROLS, run_control))
    app.run_polling(drop_pending_updates=True)

if __name__ == "__main__":
    main()
