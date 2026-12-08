# EventHub

Event registration platform built with Python, Flask and SQLite.

## Run
    pip install -r requirements.txt
    python app.py

Open http://127.0.0.1:5000. The database (`eventhub.db`) is created automatically.

## Try it
1. Sign up as an organizer, create an event and tick **Publish**.
2. Log out, sign up as an attendee and register.
3. Log in as the organizer to check in attendees or export the list.

## Features
- Event search and category filter
- Registration with ticket code, cancellation and calendar (.ics) download
- Organizer studio with capacity limits and drafts
- Attendee management, check-in and CSV export

## Limitations
- Paid bookings stay Pending until the organizer confirms them; there is no online payment.
- Anyone can sign up as an organizer.
- For local use. A public deployment needs a production server, HTTPS and a fixed `SECRET_KEY`.
