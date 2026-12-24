# CivicQueue Backend (FastAPI + Async SQLAlchemy + WebSockets)

Modern, high-performance, asynchronous backend for the **CivicQueue** Smart Queue Management & Public Service Booking application.

---

## 📁 Project Structure

```
civicqueue-backend/
├── app/
│   ├── main.py                     # FastAPI entrypoint, lifespan seeding & CORS
│   ├── core/
│   │   ├── config.py                # Pydantic Settings & env configuration
│   │   ├── database.py              # Async SQLAlchemy engine, session maker & Base
│   │   ├── security.py              # JWT token generation, bcrypt password hashing
│   │   └── deps.py                  # Auth dependencies & RBAC guards (Student, Staff, Admin)
│   ├── models/                      # SQLAlchemy ORM database models
│   │   ├── user.py                  # Users & roles
│   │   ├── organization.py          # Organizations & Departments
│   │   ├── service.py               # Services & Counters
│   │   ├── queue_token.py           # Queue Tokens & Statuses
│   │   ├── notification.py          # Push & in-app notifications
│   │   ├── support.py               # Support Tickets & Complaints
│   │   ├── chat.py                  # Live Support Messages
│   │   └── knowledge_base.py        # FAQs & RAG Knowledge Base
│   ├── schemas/                     # Pydantic validation schemas (Request / Response)
│   │   ├── auth.py
│   │   ├── service.py
│   │   ├── queue.py
│   │   ├── notification.py
│   │   ├── support.py
│   │   └── admin.py
│   ├── routers/                     # REST API Routers
│   │   ├── auth.py                  # /api/auth (Login, Register, Profile)
│   │   ├── services.py              # /api/services, /api/organizations
│   │   ├── queue.py                 # /api/queue (Join, Active, Grace, Cancel, PDF)
│   │   ├── history.py               # /api/history (Visit records & stats)
│   │   ├── notifications.py         # /api/notifications (List, Mark read)
│   │   ├── support.py               # /api/support (Tickets, Complaints, FAQs)
│   │   ├── admin.py                 # /api/admin (Command center, Call next)
│   │   └── ai_copilot.py            # /api/ai/copilot-query, /api/chat/send
│   ├── services/                    # Business Logic Services
│   │   ├── wait_time.py             # Dynamic wait estimation & velocity formula
│   │   ├── token_generator.py       # Sequential token code + CQ ref code
│   │   ├── rag.py                   # RAG context injection & Gemini LLM synthesis
│   │   └── pass_pdf.py              # Digital pass QR code & PDF generator
│   └── ws/                          # Real-time WebSocket Layer
│       ├── connection_manager.py    # Multi-room / per-user connection pool
│       └── queue_socket.py          # /ws/queue WebSocket streaming endpoint
├── alembic/                         # Database migrations
│   ├── versions/
│   └── env.py
├── alembic.ini                      # Alembic configuration
├── requirements.txt                 # Python dependencies
├── .env.example                     # Environment variables template
└── README.md                        # Documentation
```

---

## 🚀 Quick Start Guide

### 1. Prerequisites
- Python 3.10+
- (Optional) PostgreSQL 14+ or default SQLite for zero-setup local dev

### 2. Create Virtual Environment & Install Dependencies
```bash
# Navigate to backend directory
cd "d:/final year/civilqueue_backend"

# Create virtual environment
python -m venv venv

# Activate virtual environment (Windows PowerShell)
.\venv\Scripts\Activate.ps1

# Install requirements
pip install -r requirements.txt
```

### 3. Configure Environment Variables
```bash
cp .env.example .env
```
*(Optionally edit `.env` to add your `GEMINI_API_KEY` or custom `DATABASE_URL`)*

### 4. Run the Backend Server
```bash
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

- **Interactive Swagger API Docs**: [http://localhost:8000/docs](http://localhost:8000/docs)
- **ReDoc Documentation**: [http://localhost:8000/redoc](http://localhost:8000/redoc)
- **Root Healthcheck**: [http://localhost:8000/](http://localhost:8000/)

---

## 🔑 Default Seed Accounts

On first startup with an empty database, the backend creates these accounts with random
passwords and prints each password once in the server log. Save them then.

| Role | Email | Created when |
| :--- | :--- | :--- |
| **Administrator / Staff** | `admin@college.in` | Always |
| **Student / Citizen** | `student@college.in` | `SEED_DEMO_DATA=True` |

---

## 🌐 Connecting the Frontend

In your React frontend (`final_proj`), update your API endpoint or create `.env`:
```env
VITE_API_URL=http://localhost:8000/api
VITE_WS_URL=ws://localhost:8000/ws/queue
```

---

## ☁️ Deploying to Render (free)

`render.yaml` holds the settings. In Render choose **New → Blueprint**, pick this repo, and enter:

| Key | Value |
| :--- | :--- |
| `DATABASE_URL` | The Neon pooled connection string, starting with `postgresql+asyncpg://` |
| `GEMINI_API_KEY` | Your Gemini key |
| `CORS_ORIGINS` | The frontend address as a list, e.g. `["https://your-site.pages.dev"]` |

`SECRET_KEY` is generated by Render. On the frontend host, set these before building:

```env
VITE_API_URL=https://your-service.onrender.com/api
VITE_WS_URL=wss://your-service.onrender.com/ws/queue
```

**Keep it awake 24/7:** the free server sleeps after 15 idle minutes. On cron-job.org create a job for
`https://your-service.onrender.com/`, every 10 minutes (`*/10 * * * *`). That page never touches the
database, so Neon still rests when nobody is using the app. Do not point the job at an `/api/...`
address: that would keep Neon awake and use up its free compute hours.
