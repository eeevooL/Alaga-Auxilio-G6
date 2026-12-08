# Alaga — Elderly Care Coordination System

A full-stack Django and PostgreSQL (Supabase) web application designed to help local caregivers and remote family members coordinate medication logs, daily wellness check-ins, appointments, and emergency SOS alerts.

## Tech Stack
- **Backend & Templates:** Django
- **Database:** PostgreSQL (Supabase)
- **Timezone:** Asia/Manila (Philippine Standard Time)
- **Deployment:** Render (gunicorn + WhiteNoise) with Supabase PostgreSQL

## Live Site
**Deployment Link:** https://alaga-auxilio-g6.onrender.com

The site is on Render's free plan, so it sleeps when nobody uses it. The first page load can take about a minute.

### Test Accounts (test passwords only)
| Role | Email | Password |
|------|-------|----------|
| Remote Family Member | Family@alaga.com | Famil1234 |
| Local Caregiver | Caregiver@alaga.com | Caregiver1234 |

Both accounts are already in one care circle with a sample care profile, **Lola Maria Santos**, with 3 medications, 4 dose times and 5 days of dose history. Log in as the caregiver and open *Today's Doses* to try the core feature.

---

## Increment 2: Core Feature (Vertical Slice) — Medication Management & Adherence Tracking

The core feature provides end-to-end management and verification of daily medication routines between remote family members and local caregivers:

1. **Care Profile & Care Circle:**
   - Detailed profile of the elderly relative (blood type, medical conditions, allergies, insurance, and emergency medical notes).
   - Multi-user Care Circle linking both Remote Family and Local Caregiver accounts to a shared patient.
2. **Medication & Schedule Management (CRUD):**
   - Full CRUD operations for medicines linked to a Care Profile.
   - Configure multiple daily dose times (e.g., 08:00, 13:00, 20:00) with pre-dose reminder windows (0–120 minutes).
   - Business validations: end date must be on or after start date; soft-deactivation protection if a medicine already has logged adherence records.
3. **Daily Dose Adherence Checklist (`dose_today`):**
   - Filtered daily checklist showing today's scheduled doses in Philippine local time.
   - One-click actions for caregivers to log doses as **Given** or **Missed**.
   - Database-enforced uniqueness preventing duplicate logs for the same dose time on the same calendar date.
   - Real-time adherence history displaying user attribution and timestamps.
4. **Background Automation:**
   - Management command (`python manage.py mark_missed_doses`) to automatically flag past unrecorded doses as missed.

---

## Increment 1: Account Features (Standard Features)
- **Account Registration:** Role-locked registration (Remote Family Member or Local Caregiver) with email uniqueness validation and password hashing.
- **Authentication:** Email/password login, session logout, and `@login_required` route protection.
- **Role-Based Dashboards:** Dedicated dashboards and URL access guards for Local Caregiver and Remote Family Member roles.
- **User Profile:** Authenticated profile view and update page.

---

## How to Run It on Your Computer

### What you need first
- Python 3.12 or newer
- Git

---

### Step 1: Clone the repo
Open Terminal (Mac) or PowerShell (Windows) and type:
```bash
git clone https://github.com/eeevooL/Alaga-Auxilio-G6.git
cd Alaga-Auxilio-G6
```

---

### Step 2: Make a virtual environment and install the packages

**Mac:**
```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

**Windows:**
```powershell
python -m venv venv
venv\Scripts\Activate
pip install -r requirements.txt
```

---

### Step 3: Set up the database (Supabase / PostgreSQL)

Make a file named `.env` in the main project folder (`Alaga-Auxilio-G6/.env`) and paste this:

```env
DEBUG=True
SECRET_KEY=paste-a-long-random-string-here
ALLOWED_HOSTS=127.0.0.1,localhost
DB_NAME=postgres
DB_USER=postgres.your-project-ref
DB_PASSWORD=your_actual_database_password
DB_HOST=aws-0-region.pooler.supabase.com
DB_PORT=5432
```

A copy of this template is in `.env.example`. The `.env` file is in `.gitignore` and must never be committed.

- `DEBUG` is `False` unless you set it to `True` here. Use `True` only on your own computer.
- `SECRET_KEY`: generate one with
  `python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"`
- To see the custom 404/500 pages, set `DEBUG=False` and start the server with `python manage.py runserver 8080 --insecure` so the CSS still loads.

You can find these details in Supabase under **Project Settings → Database**.

---

### Step 4: Run the migrations and start the server

**Mac:**
```bash
python3 manage.py migrate
python3 manage.py runserver 8080
```

**Windows:**
```powershell
python manage.py migrate
python manage.py runserver 8080
```

Then open **http://127.0.0.1:8080** in your browser.

---

### Step 5: Missed doses
Doses that nobody logs within 2 hours are marked **Missed** automatically whenever someone opens *Today's Doses*. You can also run the same check by hand:
```powershell
python manage.py mark_missed_doses
```

---

### Step 6: Run the automated tests
```powershell
python manage.py test
```
The tests use a temporary in-memory SQLite database, so they never touch Supabase and do not need your `.env` database settings. To run them against PostgreSQL instead, add `TEST_DB=postgres` to `.env`. To run only one app: `python manage.py test care` or `python manage.py test accounts`.

---

## Increment 4: Deployment
- Deployed from the `main` branch on Render with `gunicorn`, `DEBUG=False` and HTTPS.
- Static files are served by WhiteNoise (`collectstatic` runs during the build).
- `SECRET_KEY`, database login, `ALLOWED_HOSTS` and `CSRF_TRUSTED_ORIGINS` are environment variables on Render, not in the code.
- Migrations run during every build, against the hosted Supabase database.
- `python manage.py seed_demo` creates the test accounts and sample data (safe to run twice).

## Increment 3: Hardening (no new features)
- **PD2 issues fixed:** in-app dose reminders (ISS-01), automatic Missed marking (ISS-02), safe `?next=` redirect on login (ISS-03), secrets and `DEBUG` moved to `.env` (ISS-04).
- **Access control:** every care view requires login; roles are checked inside the view; users only reach records of care profiles they belong to (other IDs return 404).
- **Validation:** server-side checks on every care form (dates, duplicates, reminder range, text length) with clear success and error messages.
- **Error pages:** custom 403, 404 and 500 pages (no Django debug page when `DEBUG=False`).
- **Safe deletes:** delete and remove actions show a confirmation page and only change data on POST.
- **Tests:** automated tests for the core feature and the standard features (`python manage.py test`).

---

## How I Deployed It (Render + Supabase)

### 1. Get the Supabase connection details
Supabase project, then **Connect**, then **Session pooler**. Copy the host (`aws-0-...pooler.supabase.com`), the user (`postgres.your-project-ref`) and port `5432`. Use the **pooler** and not the direct connection, because Render cannot reach Supabase's direct address (it only supports IPv6).

### 2. Make the web service on Render
1. Render dashboard, **New**, **Web Service**, connect the GitHub repo `Alaga-Auxilio-G6`.
2. **Branch:** `main`. **Runtime:** Python 3. **Instance type:** Free.
3. **Build Command:** `bash build.sh` (installs packages, runs `collectstatic`, runs `migrate`)
4. **Start Command:** `gunicorn alaga_project.wsgi:application --bind 0.0.0.0:$PORT --workers 2 --timeout 60`
5. The repo also has a `render.yaml` with these same settings if you want to use a Blueprint instead.

### 3. Add the environment variables (Render, Environment tab)
| Key | Value |
|-----|-------|
| `DEBUG` | `False` |
| `SECRET_KEY` | a long random string (see Step 3 above for how to generate one) |
| `ALLOWED_HOSTS` | `your-app.onrender.com` |
| `CSRF_TRUSTED_ORIGINS` | `https://your-app.onrender.com` |
| `PYTHON_VERSION` | `3.13.5` |
| `DB_NAME` | `postgres` |
| `DB_USER` | `postgres.your-project-ref` |
| `DB_PASSWORD` | your database password |
| `DB_HOST` | the pooler host from Supabase |
| `DB_PORT` | `5432` |

Nothing secret is ever committed. `.env` stays in `.gitignore`.

### 4. Deploy and load the demo data
1. Click **Create Web Service**. The build runs `build.sh`, so all migrations are applied to Supabase.
2. On my computer, with `.env` pointing to the same Supabase database, run `python manage.py seed_demo`. This creates the two test accounts and the sample care data. Render's free plan has no shell, so this is done locally.
3. Open the Deployment Link in a private window, log in with both test accounts, and try *Today's Doses*. Open a wrong URL to check the custom 404 page.

### 5. Updating the site
Merge into `main`. Render rebuilds and redeploys automatically.
