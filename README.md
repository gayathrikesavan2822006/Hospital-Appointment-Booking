# Appointment Booking in Hospital

A simple hospital appointment booking application with two portals:
- Patient portal: patient login by name, age, and query
- Doctor portal: doctor login by name, specialist, and available appointment slots

## Setup

1. Create a virtual environment:
   ```bash
   python -m venv venv
   source venv/Scripts/activate
   ```
2. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
3. Configure MySQL with an environment variable:
   - `DATABASE_URL=mysql://user:password@host:port/dbname`

4. Initialize the database:
   ```bash
   flask init-db
   ```
5. Run the app:
   ```bash
   flask --app app run
   ```

## Notes

- If `DATABASE_URL` is not set, the app will use `sqlite:///instance/app.db`.
- The doctor login screen accepts comma-separated available slots like `9:00,10:30,13:00`.
