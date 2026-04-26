# OpenDesk — School-Family Communication Platform

A fully functional clone of TalkingPoints. Real-time multilingual messaging between teachers and families, with attendance tracking, announcements, and student management.

---

## ⚡ Quick Start (3 steps)

```bash
# 1. Install Python dependencies
pip install Flask Werkzeug PyJWT

# 2. Start the server
python app.py

# 3. Open your browser
open http://localhost:5000
```

That's it. The database and demo data are created automatically on first run.

---

## 🔑 Demo Accounts

All demo accounts use password: **`Demo1234!`**

| Role | Email | Notes |
|------|-------|-------|
| Teacher | `teacher@opendesk.demo` | Full teacher dashboard, 8 students |
| Admin | `admin@opendesk.demo` | School admin view |
| Family (Spanish) | `magonzalez@email.com` | Maria Gonzalez, parent of Sofia |
| Family (Somali) | `habdi@email.com` | Halima Abdi, parent of Omar |
| Family (Vietnamese) | `lnguyen@email.com` | Linh Nguyen, parent of Mai |
| Family (English) | `jparker@email.com` | James Parker, parent of Tyler |

---

## 🚀 Deploy to Production

### Option 1: Railway (recommended — free tier)
```bash
# Install Railway CLI
npm install -g @railway/cli

# Login and deploy
railway login
railway init
railway up
```

### Option 2: Render.com (free tier)
1. Push to GitHub
2. Create new Web Service on render.com
3. Set Build Command: `pip install -r requirements.txt`
4. Set Start Command: `python app.py`
5. Add environment variable: `JWT_SECRET=your-secret-key`

### Option 3: Docker
```bash
docker compose up -d
# App runs at http://localhost:5000
```

### Option 4: Any Linux VPS (DigitalOcean, Linode, EC2)
```bash
# On your server
git clone <your-repo> opendesk
cd opendesk
pip install -r requirements.txt
export JWT_SECRET="your-very-long-random-secret"

# Run with gunicorn for production
pip install gunicorn
gunicorn -w 4 -b 0.0.0.0:5000 app:app

# Or run directly
python app.py
```

### Option 5: Nginx reverse proxy (production)
```nginx
server {
    listen 80;
    server_name yourdomain.com;

    location / {
        proxy_pass http://127.0.0.1:5000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        client_max_body_size 16M;
    }
}
```

---

## 🌐 Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `JWT_SECRET` | auto-generated | **Change in production!** JWT signing key |
| `FLASK_ENV` | `production` | Set to `development` for debug mode |
| `PORT` | `5000` | Server port |

---

## 📁 File Structure

```
opendesk/
├── app.py              ← Flask backend (all API routes)
├── opendesk.db         ← SQLite database (auto-created)
├── requirements.txt    ← Python dependencies
├── Dockerfile          ← Container config
├── docker-compose.yml  ← Docker Compose config
├── start.sh            ← One-click startup script
└── static/
    ├── index.html      ← Full SPA frontend
    └── uploads/        ← File attachments
```

---

## 🔧 API Reference

All endpoints return JSON. Authentication uses Bearer tokens.

### Auth
| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/api/auth/register` | Create account |
| POST | `/api/auth/login` | Login |
| GET | `/api/auth/me` | Current user |
| PUT | `/api/auth/update-profile` | Update profile |
| PUT | `/api/auth/change-password` | Change password |

### Messaging
| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/conversations` | List conversations |
| POST | `/api/conversations` | Create conversation |
| GET | `/api/conversations/:id/messages` | Get messages |
| POST | `/api/conversations/:id/messages` | Send message |

### Students
| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/students` | List students |
| POST | `/api/students` | Add student |

### Announcements
| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/announcements` | List announcements |
| POST | `/api/announcements` | Send announcement |

### Attendance
| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/attendance` | Get attendance |
| POST | `/api/attendance` | Record attendance |
| GET | `/api/attendance/stats` | 30-day stats |

---

## ✨ Features

- **Two-way messaging** between teachers and families
- **150+ language auto-translation** (simulated — wire up Google Translate API or DeepL for production)
- **Real JWT authentication** — create accounts, login, sessions persist
- **SQLite database** — no external database needed
- **Attendance tracking** with family notifications
- **Mass announcements** with translation support
- **File attachments** in messages
- **Student roster management**
- **Real-time polling** for new messages
- **FERPA-conscious** data model
- **Responsive design** — works on mobile and desktop

---

## 🔌 Adding Real Translation (Optional)

Replace the `FAKE_TRANSLATIONS` logic in `app.py` with a real API:

```python
# Google Translate (install: pip install google-cloud-translate)
from google.cloud import translate_v2 as translate
client = translate.Client()

def translate_text(text, target_language):
    result = client.translate(text, target_language=target_language)
    return result['translatedText']
```

Get an API key at: https://cloud.google.com/translate

---

## 📞 Support

Built with Flask + SQLite + vanilla JavaScript. No build step required — just Python and a browser.
