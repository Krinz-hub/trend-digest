# AI/ML YouTube Trend Digest Pipeline (100% Free)

An automated CI/CD content-research pipeline powered by **GitHub Actions**, **YouTube Data API v3**, **Gemini API (`gemini-3.8-flash`)**, and **Telegram Bot API**.

Every scheduled run scans curated AI, Machine Learning, Deep Learning, and "ML from scratch" YouTube channels (modeled after `@TinaHuang1` and `@commonLuke`), ranks recent high-velocity outlier videos, reads top viewer comments, and uses Gemini to send **3 ready-to-film video ideas** straight to your Telegram—each with:

1. **Trending Idea** (fresh title angle + concept)
2. **Description** (what to build/cover and the narrative hook)
3. **Why People Find It Interesting** (grounded in view velocity, outlier ratio, and real audience comments)

---

## Why This Pipeline Costs $0/Month

| Component | Free Tier Limit | What This Pipeline Uses |
| :--- | :--- | :--- |
| **GitHub Actions** | Unlimited (public repo) / 2,000 min/mo (private) | ~1 min/run (~8 min/month) |
| **YouTube Data API v3** | 10,000 quota units/day | ~44 units/run (0.4% of daily quota) |
| **Gemini API (AI Studio)** | Free tier on `gemini-3.8-flash` | 1 API call/run |
| **Telegram Bot API** | Unlimited free messages | 1 message/run |

> **Quota optimization:** Instead of calling `search.list` (100 units per call), this pipeline resolves channel `@handles` via `channels.list` (1 unit), reads each channel's `uploads` playlist via `playlistItems.list` (1 unit), batches video stats in `videos.list` (1 unit per 50 videos), and fetches top comments only for the top 12 trending videos.

---

## 5-Minute Setup Guide

### 1. Get Your Free YouTube Data API v3 Key
1. Open [Google Cloud Console](https://console.cloud.google.com/) and create a new project.
2. Go to **APIs & Services → Library**, search for **YouTube Data API v3**, and click **Enable**.
3. Go to **APIs & Services → Credentials → Create Credentials → API Key**.
4. Copy the key (`YOUTUBE_API_KEY`). No billing card is needed for the 10,000 units/day free quota.

### 2. Get Your Free Gemini API Key
1. Open [Google AI Studio](https://aistudio.google.com/apikey).
2. Click **Create API Key** and copy it (`GEMINI_API_KEY`).

### 3. Create Your Free Telegram Bot & Get Your Chat ID
1. Open Telegram and message **[@BotFather](https://t.me/BotFather)**.
2. Send `/newbot`, follow the prompts, and copy the **Bot Token** (`TELEGRAM_BOT_TOKEN`).
3. Open your new bot in Telegram and send it `/start` (or any message).
4. Visit `https://api.telegram.org/bot<YOUR_BOT_TOKEN>/getUpdates` in your browser and copy the numeric `"chat": {"id": ...}` value (`TELEGRAM_CHAT_ID`).

### 4. Push to GitHub & Add Secrets
1. Create a new GitHub repository and push all files in this folder.
2. In your GitHub repo, go to **Settings → Secrets and variables → Actions → New repository secret** and add:
   - `YOUTUBE_API_KEY`
   - `GEMINI_API_KEY`
   - `TELEGRAM_BOT_TOKEN`
   - `TELEGRAM_CHAT_ID`
3. Go to the **Actions** tab → **AI YouTube Trend Digest** → **Run workflow** to test immediately!

---

## Customization

- **Add or edit channels:** Edit `config/channels.json` (`handle`, `category`, `style_note`).
- **Change schedule:** Edit the `cron` expression in `.github/workflows/trending_digest.yml` (default: Monday & Thursday at 09:00 UTC / 14:30 IST). Use `"0 9 * * *"` for daily digests.
- **Change Gemini model:** Set a repository variable `GEMINI_MODEL` in GitHub Settings (defaults to `gemini-3.8-flash`).

---

## Local Testing

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# Fill in your keys in .env, then run a dry run:
python -m src.main --dry-run --days 14
```

Run offline unit tests:
```bash
python -m unittest discover -s tests -v
```
