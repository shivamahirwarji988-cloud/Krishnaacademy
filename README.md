# Krishna Academy Results Portal
Krishna Academy welcome.

A small results portal for class 11 and 12. Local development uses SQLite;
production can use PostgreSQL so student records and answer-copy pages remain
available across app restarts.

## Run locally

Requires Python 3.9 or newer.

```sh
cd Krishnaacademy
export COACHING_ADMIN_PASSWORD='use-a-unique-password-of-at-least-14-characters'
python3 app.py
```

Open the student portal at <http://127.0.0.1:8000/> and the private admin page
at <http://127.0.0.1:8000/admin>. The SQLite database is created as
`results.sqlite3` next to `app.py`. Keep it on persistent storage and back it
up securely.

## Add students, tests and results

1. Sign in at `/admin` using `COACHING_ADMIN_PASSWORD`.
2. Register each student with class, roll number, name and date of birth.
   Roll numbers must be unique within their class.
3. Create a test (for example, PT 1) for the applicable class.
4. Enter a student's roll number, select their class and test, and save marks
   and maximum marks. Saving the same student/test again updates that result.
5. Share the student portal URL. Students need their class, roll number, date
   of birth and test selection to view their own result.

## Deploy with Render and Neon

The included `render.yaml` configures a Render web service and its free
`onrender.com` address. Neon stores the database and uploaded page images
outside the app instance, so they persist across restarts.

1. Create a Neon project and copy its pooled PostgreSQL connection string.
   Keep it private; do not paste it into chat or commit it to source.
2. Connect this repository to Render. Keep `results.sqlite3`, `uploads/`,
   credentials and all student data out of GitHub. This repository is public,
   so everything committed here is visible to anyone.
3. In Render, create a Blueprint from that repository and use `render.yaml`.
4. In the Render service's Environment settings, set `DATABASE_URL` to the
   Neon connection string and `COACHING_ADMIN_PASSWORD` to a unique password
   of at least 14 characters. Keep both as secrets.
5. Deploy. Share `https://krishna-academy-results.onrender.com/results`
   with students and keep `/admin` private.

Render's free service may sleep when idle, so the first visit can take a little
while to wake up. The generated hostname is assigned by Render; this app cannot
claim a custom domain on its own. Protect access to Neon and backups because
the database contains student personal information and answer-copy images.

## Cloud dashboard prototype

The **Amex Cloud dashboard** link opens `/platform`, a Render-inspired
interactive UI prototype protected by the same admin sign-in. It can add
sample project cards, show simulated deployment activity and edit demo
environment variables.
It does not connect to GitHub, build or run code, provide hosted app URLs, or
create a hosting service. Demo projects and their sample values live in that
browser's local storage; do not enter real credentials or API keys there.

## Android app

The Android WebView app opens the student results page and admin panel on the
configured Render URL. GitHub Actions builds an installable debug APK whenever
Android project files are pushed to `main`; download it from the successful
`Build Android APK` workflow run's Artifacts section. The Render service must
be live for the app's pages and admin image uploads to work.
