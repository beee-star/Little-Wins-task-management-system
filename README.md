# Little Wins — Complete Household Management Platform

Little Wins is a  A web-based chore management platform for organising, assigning and tracking household tasks. Flask + SQLite household productivity application. This upgraded version keeps the existing authentication and personal/shared workspace foundation and adds household collaboration, planning, tracking and budgeting tools.

## Features

### Accounts and workspaces
- Register, sign in and sign out with Werkzeug password hashing.
- Private personal chore lists.
- Create a household and invite others using an invite code.
- Join a household and switch between personal and shared workspaces.
- Server-side membership checks for household data.

### Chore planning
- Create, edit, complete, reopen and delete chores.
- Search by chore title, description or category.
- Filter by completion status and priority.
- Priorities, categories, due dates and household member assignment.
- Daily, weekly and monthly recurring chores. A next occurrence is created when a recurring chore is completed and has a due date.
- Monthly calendar with due-date markers and selected-day details.

### Household tools
- Household member directory and per-member completion counts.
- Owner-only member removal (assigned chores become unassigned).
- Shared shopping list with quantities and purchased status.
- Shared expense records in KSh, category and date.
- Household activity feed.

### Progress and preferences
- Dashboard metrics, completion rate, category breakdown and upcoming chores.
- Earn 10 progress points per completed chore (calculated from completed chores).
- Light and dark themes.
- Update profile display name.
- Responsive desktop, tablet and mobile layout.

## Run locally (Windows PowerShell)

```powershell
cd "path\to\lets code"
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
$env:SECRET_KEY = "replace-this-with-a-long-random-secret"
python app.py
```

Open http://127.0.0.1:5000 and sign in or create an account.

If PowerShell blocks activation, use `.venv\Scripts\python.exe -m pip install -r requirements.txt` followed by `.venv\Scripts\python.exe app.py`.

## Data preservation and migrations

The application uses `chores.db` in the project directory. On startup, it adds the new `category` and `recurrence` columns to the existing chores table if missing and creates the new shopping, expense, activity and preferences tables. It does not drop or recreate existing users, households, memberships or chores.

**Before upgrading an existing installation:** stop the Flask server and make a copy of `chores.db`. Then replace the project code with this upgraded version while keeping the original database file in the same project folder.

## Important security and production notes

- Set a strong, private `SECRET_KEY` in the hosting environment.
- Set `COOKIE_SECURE=1` when served over HTTPS.
- Use HTTPS and a production WSGI server (for example Gunicorn on Linux).
- Back up the SQLite database regularly; use PostgreSQL for multiple production instances or higher traffic.
- Before public deployment, add CSRF protection to form and JSON mutations, rate limiting, email verification, password reset and invite-code rotation/expiry. The starter uses same-site session cookies but is not yet a hardened public SaaS deployment.
- Household member removal is restricted to owners. Expense deletion is restricted to the creator or household owner.

## Known scope boundaries

- Reminders are currently visible in the dashboard/calendar; automated email or push delivery is not configured.
- The budget is a shared expense log, not bank integration or a full accounting system.
- Rewards are calculated from completed chores; redemption and leaderboard features are not implemented yet.
- Profile editing currently supports display name and theme. Password reset and profile photo uploads need an email/storage service.
