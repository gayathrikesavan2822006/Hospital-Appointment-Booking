from flask import Flask, render_template, request, redirect, url_for, abort, flash, session
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash
import os
import sqlite3
import secrets
from datetime import datetime, timedelta
import re

app = Flask(__name__)
instance_path = os.path.join(app.root_path, 'instance')
os.makedirs(instance_path, exist_ok=True)
default_db_path = os.path.join(instance_path, 'app.db')
app.config['SQLALCHEMY_DATABASE_URI'] = os.getenv(
    'DATABASE_URL',
    f"sqlite:///{default_db_path.replace('\\', '/')}")
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.secret_key = os.getenv('SECRET_KEY', 'hospital-secret')

db = SQLAlchemy(app)

class Doctor(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    specialist = db.Column(db.String(120), nullable=True)
    available_slots = db.Column(db.Text, default='')

    def slots_list(self):
        return [s for s in (self.available_slots or '').split(',') if s.strip()]

class Patient(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    medical_query = db.Column('query', db.Text, key='medical_query', nullable=True)
    age = db.Column(db.Integer, nullable=True)
    username = db.Column(db.String(120), unique=True, nullable=True)
    password_hash = db.Column(db.String(256), nullable=True)
    mobile = db.Column(db.String(30), nullable=True)
    otp_code = db.Column(db.String(10), nullable=True)
    otp_created_at = db.Column(db.DateTime, nullable=True)

class Appointment(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    patient_id = db.Column(db.Integer, db.ForeignKey('patient.id'), nullable=False)
    doctor_id = db.Column(db.Integer, db.ForeignKey('doctor.id'), nullable=False)
    time = db.Column(db.String(120), nullable=False)
    status = db.Column(db.String(50), default='pending')

    patient = db.relationship('Patient', backref='appointments')
    doctor = db.relationship('Doctor', backref='appointments')

    def notification_text(self):
        if self.status == 'accepted':
            return f'Dr. {self.doctor.name} accepted your appointment for {self.time}.'
        if self.status == 'rejected':
            return f'Dr. {self.doctor.name} rejected your appointment for {self.time}. Please book another slot.'
        return f'Your appointment request with {self.doctor.name} for {self.time} is pending.'


class Notification(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    patient_id = db.Column(db.Integer, db.ForeignKey('patient.id'), nullable=False)
    message = db.Column(db.Text, nullable=False)
    is_read = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, server_default=db.func.now())

    patient = db.relationship('Patient', backref='notifications')


def seed_default_doctors():
    if Doctor.query.first():
        return
    doctors = [
        Doctor(name='Ananya', specialist='Cardiology', available_slots='09:00,10:30,14:00'),
        Doctor(name='Ravi', specialist='Neurology', available_slots='11:00,13:30,15:00'),
        Doctor(name='Meera', specialist='Pediatrics', available_slots='08:00,12:00,16:00')
    ]
    db.session.add_all(doctors)
    db.session.commit()


def ensure_sqlite_patient_columns():
    if not app.config['SQLALCHEMY_DATABASE_URI'].startswith('sqlite:///'):
        return
    db_path = app.config['SQLALCHEMY_DATABASE_URI'].replace('sqlite:///', '', 1)
    if not os.path.exists(db_path):
        return
    with sqlite3.connect(db_path) as conn:
        cur = conn.cursor()
        cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='patient'")
        if not cur.fetchone():
            return
        existing_columns = [row[1] for row in cur.execute('PRAGMA table_info(patient)').fetchall()]
        columns_to_add = [
            ('username', 'VARCHAR(120)'),
            ('password_hash', 'VARCHAR(256)'),
            ('mobile', 'VARCHAR(30)'),
            ('otp_code', 'VARCHAR(10)'),
            ('otp_created_at', 'DATETIME'),
        ]
        for name, col_type in columns_to_add:
            if name not in existing_columns:
                cur.execute(f'ALTER TABLE patient ADD COLUMN {name} {col_type}')
        conn.commit()


with app.app_context():
    db.create_all()
    ensure_sqlite_patient_columns()
    seed_default_doctors()


@app.template_filter('format_time')
def format_time_filter(time_str):
    """Format HH:MM or HH:MM:SS into human-friendly 12-hour time with AM/PM.

    This implementation avoids platform-specific strftime flags and handles
    inputs like '09:00', '9:00', or '14:30:00'. Returns the original string on
    parse failure.
    """
    if not time_str:
        return ''
    s = str(time_str).strip()
    # accept H, HH, H:MM, HH:MM, HH:MM:SS
    parts = s.split(':')
    try:
        hour = int(parts[0])
        minute = int(parts[1]) if len(parts) > 1 else 0
    except Exception:
        return s
    ampm = 'AM' if hour < 12 else 'PM'
    hour12 = hour % 12
    if hour12 == 0:
        hour12 = 12
    return f"{hour12}:{minute:02d} {ampm}"


@app.route('/')
def index():
    return render_template('index.html')

@app.route('/patient/login', methods=['GET', 'POST'])
def patient_login():
    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')
        if not username or not password:
            flash('Please provide both username and password.', 'error')
            return redirect(url_for('patient_login'))
        user = Patient.query.filter_by(username=username).first()
        if user and user.password_hash and check_password_hash(user.password_hash, password):
            session['patient_id'] = user.id
            flash(f'Welcome back {user.name or user.username}!', 'patient_login')
            if not user.name or not user.age or not user.medical_query:
                flash('Please complete your profile details before booking.', 'info')
                return redirect(url_for('patient_register_profile', patient_id=user.id))
            return redirect(url_for('patient_book', patient_id=user.id))
        flash('Invalid username or password.', 'error')
        return redirect(url_for('patient_login'))
    return render_template('patient_login.html')


def valid_password(pw: str) -> bool:
    """Require at most 8 chars, at least one uppercase and one digit."""
    if not pw:
        return False
    if len(pw) > 8 or len(pw) < 4:
        return False
    if not re.search(r'[A-Z]', pw):
        return False
    if not re.search(r'\d', pw):
        return False
    return True


@app.route('/patient/register', methods=['GET', 'POST'])
def patient_register():
    if request.method == 'POST':
        username = request.form.get('reg_username')
        password = request.form.get('reg_password')
        confirm = request.form.get('confirm_password')
        if not username or not password or not confirm:
            flash('Please fill all fields.', 'error')
            return redirect(url_for('patient_register'))
        if password != confirm:
            flash('Passwords do not match.', 'error')
            return redirect(url_for('patient_register'))
        if not valid_password(password):
            flash('Password must be 4-8 characters long and include at least one uppercase letter and one number.', 'error')
            return redirect(url_for('patient_register'))
        if Patient.query.filter_by(username=username).first():
            flash('Username already taken.', 'error')
            return redirect(url_for('patient_register'))
        patient = Patient(username=username, name=username, password_hash=generate_password_hash(password))
        db.session.add(patient)
        db.session.commit()
        flash('Account created. Please complete your profile.', 'success')
        return redirect(url_for('patient_register_profile', patient_id=patient.id))
    return render_template('patient_register.html')


@app.route('/patient/register-profile/<int:patient_id>', methods=['GET', 'POST'])
def patient_register_profile(patient_id):
    patient = db.session.get(Patient, patient_id)
    if not patient:
        abort(404)
    if request.method == 'POST':
        name = request.form.get('name') or patient.username
        age = request.form.get('age') or None
        medical_query = request.form.get('query') or None
        mobile = request.form.get('mobile') or None
        patient.name = name
        patient.age = int(age) if age else None
        patient.medical_query = medical_query
        patient.mobile = mobile
        db.session.commit()
        flash('Profile completed. You can now book appointments.', 'success')
        return redirect(url_for('patient_book', patient_id=patient.id))
    return render_template('patient_register_profile.html', patient=patient)


@app.route('/patient/forgot', methods=['GET', 'POST'])
def patient_forgot():
    if request.method == 'POST':
        mobile = request.form.get('mobile')
        user = Patient.query.filter_by(mobile=mobile).first()
        if not user:
            flash('No patient found with that mobile number.', 'error')
            return redirect(url_for('patient_forgot'))
        # generate OTP and save
        otp = f"{secrets.randbelow(1000000):06d}"
        user.otp_code = otp
        user.otp_created_at = datetime.utcnow()
        db.session.commit()
        # In real app send OTP via SMS. Here we flash it for demonstration.
        flash(f'OTP sent to {mobile}: {otp}', 'info')
        return redirect(url_for('patient_verify_otp', patient_id=user.id))
    return render_template('patient_forgot.html')


@app.route('/patient/verify-otp/<int:patient_id>', methods=['GET', 'POST'])
def patient_verify_otp(patient_id):
    user = db.session.get(Patient, patient_id)
    if not user:
        abort(404)
    if request.method == 'POST':
        otp = request.form.get('otp')
        new_password = request.form.get('new_password')
        # check otp validity (5 minutes)
        if not user.otp_code or user.otp_code != otp:
            flash('Invalid OTP.', 'error')
            return redirect(url_for('patient_verify_otp', patient_id=patient_id))
        if user.otp_created_at and datetime.utcnow() - user.otp_created_at > timedelta(minutes=10):
            flash('OTP expired. Please request a new one.', 'error')
            return redirect(url_for('patient_forgot'))
        # set new password
        user.password_hash = generate_password_hash(new_password)
        user.otp_code = None
        user.otp_created_at = None
        db.session.commit()
        flash('Password reset successful. Please login with your username and new password.', 'success')
        return redirect(url_for('patient_login'))
    return render_template('patient_verify_otp.html', patient=user)

@app.route('/patient/<int:patient_id>/book')
def patient_book(patient_id):
    patient = db.session.get(Patient, patient_id)
    if patient is None:
        abort(404)
    
    all_doctors = Doctor.query.all()
    
    # Filter doctors based on patient's query/specialist match
    matched_doctors = []
    if patient.medical_query:
        query_lower = patient.medical_query.lower()
        matched_doctors = [d for d in all_doctors if d.specialist and query_lower in d.specialist.lower()]
    
    notifications = Notification.query.filter_by(patient_id=patient.id).order_by(Notification.created_at.desc()).all()
    # Always show all doctors on the patient dashboard; keep matched_doctors for highlighting.
    return render_template('patient_dashboard.html', patient=patient, doctors=all_doctors,
                         matched_doctors=matched_doctors, all_doctors=all_doctors, notifications=notifications)

@app.route('/book', methods=['POST'])
def book():
    patient_id = int(request.form['patient_id'])
    doctor_id = int(request.form['doctor_id'])
    slot = request.form['slot']
    doctor = db.session.get(Doctor, doctor_id)
    if doctor is None:
        abort(404)
    appointment = Appointment(patient_id=patient_id, doctor_id=doctor_id, time=slot, status='pending')
    slots = doctor.slots_list()
    if slot in slots:
        slots.remove(slot)
    doctor.available_slots = ','.join(slots)
    db.session.add(appointment)
    db.session.commit()
    specialist_text = f" ({doctor.specialist})" if doctor.specialist else ""
    flash(f'Appointment booked with Dr. {doctor.name}{specialist_text} at {slot}. Status: PENDING. Doctor notified.', 'booking_success')
    return redirect(url_for('patient_appointments', patient_id=patient_id))

@app.route('/appointment/<int:appointment_id>/cancel', methods=['POST'])
def cancel_appointment(appointment_id):
    appointment = db.session.get(Appointment, appointment_id)
    if appointment is None:
        abort(404)

    doctor = appointment.doctor
    if doctor is not None:
        slots = doctor.slots_list()
        if appointment.time not in slots:
            slots.append(appointment.time)
        doctor.available_slots = ','.join(slots)

    db.session.delete(appointment)
    db.session.commit()
    doctor_info = f"{doctor.name}" if doctor else "Doctor"
    specialist_text = f" ({doctor.specialist})" if doctor and doctor.specialist else ""
    flash(f'Appointment with Dr. {doctor_info}{specialist_text} at {appointment.time} has been cancelled.', 'appointment_cancelled')
    return redirect(url_for('patient_appointments', patient_id=appointment.patient_id))


@app.route('/patient/<int:patient_id>/appointments')
def patient_appointments(patient_id):
    patient = db.session.get(Patient, patient_id)
    if patient is None:
        abort(404)
    notifications = Notification.query.filter_by(patient_id=patient.id).order_by(Notification.created_at.desc()).all()
    return render_template('patient_appointments.html', patient=patient, notifications=notifications)

@app.route('/doctor/login', methods=['GET', 'POST'])
def doctor_login():
    # Allow doctor creation/update on any POST (form submission from login tab).
    if request.method == 'POST':
        name = request.form.get('name', '').strip()
        if not name:
            flash('Please provide your name.', 'error')
            return redirect(url_for('doctor_login'))
        specialist = request.form.get('specialist')
        slots = request.form.get('slots', '')
        doctor = Doctor.query.filter_by(name=name).first()
        if doctor:
            doctor.specialist = specialist
            existing = doctor.available_slots or ''
            combined = ','.join([s for s in (existing + ',' + slots).split(',') if s.strip()])
            doctor.available_slots = combined
        else:
            doctor = Doctor(name=name, specialist=specialist, available_slots=slots)
            db.session.add(doctor)
        db.session.commit()
        flash(f'Welcome Dr. {name}! You have successfully logged in.', 'doctor_login')
        pending_count = len([a for a in doctor.appointments if a.status == 'pending'])
        if pending_count > 0:
            flash(f'You have {pending_count} pending appointment request{"s" if pending_count != 1 else ""}.', 'pending_urgent')
        return redirect(url_for('doctor_dashboard', doctor_id=doctor.id))

    return render_template('doctor_login.html')




@app.route('/appointment/<int:appointment_id>/<string:decision>', methods=['POST'])
def update_appointment(appointment_id, decision):
    appointment = db.session.get(Appointment, appointment_id)
    if appointment is None:
        abort(404)
    if decision not in {'accept', 'reject'}:
        abort(400)

    appointment.status = 'accepted' if decision == 'accept' else 'rejected'
    if decision == 'reject':
        doctor = appointment.doctor
        if doctor is not None:
            slots = doctor.slots_list()
            if appointment.time not in slots:
                slots.append(appointment.time)
            doctor.available_slots = ','.join(slots)

    db.session.commit()
    # create a persistent notification for the patient
    try:
        note = Notification(patient_id=appointment.patient_id, message=appointment.notification_text())
        db.session.add(note)
        db.session.commit()
    except Exception:
        db.session.rollback()
    if decision == 'accept':
        flash(f'Appointment accepted. Patient {appointment.patient.name} will see this notification: "{appointment.notification_text()}"', 'appointment_accepted')
    else:
        flash(f'Appointment rejected. Patient {appointment.patient.name} will see this notification: "{appointment.notification_text()}"', 'appointment_rejected')
    return redirect(url_for('doctor_dashboard', doctor_id=appointment.doctor_id))


@app.route('/doctor/<int:doctor_id>/dashboard')
def doctor_dashboard(doctor_id):
    doctor = db.session.get(Doctor, doctor_id)
    if doctor is None:
        abort(404)
    pending_appointments = [a for a in doctor.appointments if a.status == 'pending']
    
    # Flash alert for pending appointments
    if pending_appointments:
        count = len(pending_appointments)
        flash(f'You have {count} pending appointment request{"s" if count != 1 else ""}. Please review and accept/reject.', 'pending_request')
    
    return render_template('doctor_dashboard.html', doctor=doctor, pending_appointments=pending_appointments)

@app.route('/doctors-list')
def doctors_list():
    doctors = Doctor.query.all()
    return render_template('doctors_list.html', doctors=doctors)

@app.route('/doctor/quick-login/<int:doctor_id>')
def quick_doctor_login(doctor_id):
    doctor = db.session.get(Doctor, doctor_id)
    if doctor is None:
        abort(404)
    flash(f'Logged in as Dr. {doctor.name}.', 'doctor_login')
    return redirect(url_for('doctor_dashboard', doctor_id=doctor.id))

@app.cli.command('init-db')
def init_db():
    db.create_all()
    print('Database initialized')

if __name__ == '__main__':
    app.run(debug=True)
