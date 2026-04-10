from datetime import datetime, timedelta
from functools import wraps
from io import BytesIO, StringIO
import csv
import random

from flask import Flask, render_template, redirect, url_for, request, flash, session, send_file, abort
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, UserMixin, login_user, login_required, logout_user, current_user
from flask_wtf import FlaskForm, CSRFProtect
from wtforms import StringField, PasswordField, TextAreaField, IntegerField, SelectField
from wtforms.validators import DataRequired, Length, Email, EqualTo, NumberRange, Optional
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.config["SECRET_KEY"] = "change-this-to-a-strong-secret-key"
app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///quiz.db"
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["WTF_CSRF_TIME_LIMIT"] = None

db = SQLAlchemy(app)
login_manager = LoginManager(app)
login_manager.login_view = "login"
csrf = CSRFProtect(app)


class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False, default="student")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    attempts = db.relationship("Attempt", backref="user", lazy=True)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)


class Quiz(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(150), nullable=False)
    description = db.Column(db.Text, nullable=True)
    time_limit = db.Column(db.Integer, default=10)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    questions = db.relationship("Question", backref="quiz", lazy=True, cascade="all, delete-orphan")
    attempts = db.relationship("Attempt", backref="quiz", lazy=True, cascade="all, delete-orphan")


class Question(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    quiz_id = db.Column(db.Integer, db.ForeignKey("quiz.id"), nullable=False)
    text = db.Column(db.Text, nullable=False)
    option_a = db.Column(db.String(255), nullable=False)
    option_b = db.Column(db.String(255), nullable=False)
    option_c = db.Column(db.String(255), nullable=False)
    option_d = db.Column(db.String(255), nullable=False)
    correct_option = db.Column(db.String(1), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class Attempt(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    quiz_id = db.Column(db.Integer, db.ForeignKey("quiz.id"), nullable=False)
    score = db.Column(db.Integer, nullable=False, default=0)
    total_questions = db.Column(db.Integer, nullable=False, default=0)
    time_taken = db.Column(db.Integer, nullable=False, default=0)
    started_at = db.Column(db.DateTime, nullable=False)
    completed_at = db.Column(db.DateTime, default=datetime.utcnow)

    answers = db.relationship("AttemptAnswer", backref="attempt", lazy=True, cascade="all, delete-orphan")


class AttemptAnswer(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    attempt_id = db.Column(db.Integer, db.ForeignKey("attempt.id"), nullable=False)
    question_id = db.Column(db.Integer, db.ForeignKey("question.id"), nullable=False)
    selected_option = db.Column(db.String(1), nullable=True)
    is_correct = db.Column(db.Boolean, default=False)

    question = db.relationship("Question")


class RegisterForm(FlaskForm):
    username = StringField("Username", validators=[DataRequired(), Length(min=3, max=80)])
    email = StringField("Email", validators=[DataRequired(), Email(), Length(max=120)])
    password = PasswordField("Password", validators=[DataRequired(), Length(min=6, max=100)])
    confirm_password = PasswordField("Confirm Password", validators=[DataRequired(), EqualTo("password", message="Passwords must match.")])


class LoginForm(FlaskForm):
    username = StringField("Username", validators=[DataRequired()])
    password = PasswordField("Password", validators=[DataRequired()])


class QuizForm(FlaskForm):
    title = StringField("Quiz Title", validators=[DataRequired(), Length(min=3, max=150)])
    description = TextAreaField("Description", validators=[Optional(), Length(max=1000)])
    time_limit = IntegerField("Time Limit (minutes)", validators=[DataRequired(), NumberRange(min=1, max=180)])


class QuestionForm(FlaskForm):
    text = TextAreaField("Question", validators=[DataRequired(), Length(min=3, max=1000)])
    option_a = StringField("Option A", validators=[DataRequired(), Length(min=1, max=255)])
    option_b = StringField("Option B", validators=[DataRequired(), Length(min=1, max=255)])
    option_c = StringField("Option C", validators=[DataRequired(), Length(min=1, max=255)])
    option_d = StringField("Option D", validators=[DataRequired(), Length(min=1, max=255)])
    correct_option = SelectField("Correct Option", choices=[("A", "Option A"), ("B", "Option B"), ("C", "Option C"), ("D", "Option D")], validators=[DataRequired()])


@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))


def admin_required(view_func):
    @wraps(view_func)
    @login_required
    def wrapped(*args, **kwargs):
        if current_user.role != "admin":
            flash("You do not have permission to access that page.", "danger")
            return redirect(url_for("dashboard"))
        return view_func(*args, **kwargs)
    return wrapped


def seed_admin():
    admin = User.query.filter_by(username="admin").first()
    if not admin:
        admin = User(username="admin", email="admin@quiz.local", role="admin")
        admin.set_password("admin123")
        db.session.add(admin)
        db.session.commit()


def get_best_attempts_for_quiz(quiz_id):
    attempts = Attempt.query.filter_by(quiz_id=quiz_id).all()
    best_by_user = {}
    for attempt in attempts:
        if attempt.user_id not in best_by_user:
            best_by_user[attempt.user_id] = attempt
        else:
            old = best_by_user[attempt.user_id]
            if (attempt.score, -attempt.time_taken) > (old.score, -old.time_taken):
                best_by_user[attempt.user_id] = attempt
    return sorted(best_by_user.values(), key=lambda a: (-a.score, a.time_taken, a.completed_at))


with app.app_context():
    db.create_all()
    seed_admin()


@app.route("/")
def index():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard"))
    return render_template("landing.html")


@app.route("/dashboard")
@login_required
def dashboard():
    if current_user.role == "admin":
        return redirect(url_for("admin_dashboard"))
    return redirect(url_for("student_dashboard"))


@app.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard"))
    form = RegisterForm()
    if form.validate_on_submit():
        if User.query.filter_by(username=form.username.data.strip()).first():
            flash("Username already exists.", "danger")
            return render_template("register.html", form=form)
        if User.query.filter_by(email=form.email.data.strip().lower()).first():
            flash("Email already exists.", "danger")
            return render_template("register.html", form=form)
        user = User(username=form.username.data.strip(), email=form.email.data.strip().lower(), role="student")
        user.set_password(form.password.data)
        db.session.add(user)
        db.session.commit()
        flash("Account created successfully. Please login.", "success")
        return redirect(url_for("login"))
    return render_template("register.html", form=form)


@app.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard"))
    form = LoginForm()
    if form.validate_on_submit():
        user = User.query.filter_by(username=form.username.data.strip()).first()
        if not user or not user.check_password(form.password.data):
            flash("Invalid username or password.", "danger")
            return render_template("login.html", form=form)
        login_user(user)
        flash("Welcome back!", "success")
        return redirect(url_for("dashboard"))
    return render_template("login.html", form=form)


@app.route("/logout")
@login_required
def logout():
    logout_user()
    flash("You have been logged out.", "info")
    return redirect(url_for("index"))


@app.route("/admin")
@admin_required
def admin_dashboard():
    users_count = User.query.count()
    quizzes_count = Quiz.query.count()
    questions_count = Question.query.count()
    attempts_count = Attempt.query.count()
    quizzes = Quiz.query.order_by(Quiz.created_at.desc()).all()
    recent_attempts = Attempt.query.order_by(Attempt.completed_at.desc()).limit(10).all()
    return render_template("admin_dashboard.html", users_count=users_count, quizzes_count=quizzes_count, questions_count=questions_count, attempts_count=attempts_count, quizzes=quizzes, recent_attempts=recent_attempts)


@app.route("/student")
@login_required
def student_dashboard():
    quizzes = Quiz.query.order_by(Quiz.created_at.desc()).all()

    attempts = Attempt.query.filter_by(user_id=current_user.id).all()

    # Create mapping: quiz_id -> attempt
    attempt_dict = {}
    for a in attempts:
        attempt_dict[a.quiz_id] = a

    total_attempts = len(attempts)

    best_score = db.session.query(db.func.max(Attempt.score))\
        .filter_by(user_id=current_user.id).scalar() or 0

    return render_template(
        "student_dashboard.html",
        quizzes=quizzes,
        attempts=attempts,
        attempt_dict=attempt_dict,
        total_attempts=total_attempts,
        best_score=best_score
    )





@app.route("/admin/quizzes/create", methods=["GET", "POST"])
@admin_required
def create_quiz():
    form = QuizForm()
    if form.validate_on_submit():
        quiz = Quiz(title=form.title.data.strip(), description=form.description.data.strip() if form.description.data else "", time_limit=form.time_limit.data)
        db.session.add(quiz)
        db.session.commit()
        flash("Quiz created successfully.", "success")
        return redirect(url_for("quiz_questions", quiz_id=quiz.id))
    return render_template("quiz_form.html", form=form, title_text="Create Quiz")


@app.route("/admin/quizzes/<int:quiz_id>/edit", methods=["GET", "POST"])
@admin_required
def edit_quiz(quiz_id):
    quiz = Quiz.query.get_or_404(quiz_id)
    form = QuizForm(obj=quiz)
    if form.validate_on_submit():
        quiz.title = form.title.data.strip()
        quiz.description = form.description.data.strip() if form.description.data else ""
        quiz.time_limit = form.time_limit.data
        db.session.commit()
        flash("Quiz updated successfully.", "success")
        return redirect(url_for("admin_dashboard"))
    return render_template("quiz_form.html", form=form, title_text="Edit Quiz")


@app.route("/admin/quizzes/<int:quiz_id>/delete", methods=["POST"])
@admin_required
def delete_quiz(quiz_id):
    quiz = Quiz.query.get_or_404(quiz_id)
    db.session.delete(quiz)
    db.session.commit()
    flash("Quiz deleted successfully.", "warning")
    return redirect(url_for("admin_dashboard"))


@app.route("/admin/quizzes/<int:quiz_id>/questions")
@admin_required
def quiz_questions(quiz_id):
    quiz = Quiz.query.get_or_404(quiz_id)
    questions = Question.query.filter_by(quiz_id=quiz.id).order_by(Question.created_at.desc()).all()
    return render_template("quiz_questions.html", quiz=quiz, questions=questions)


@app.route("/admin/quizzes/<int:quiz_id>/questions/add", methods=["GET", "POST"])
@admin_required
def add_question(quiz_id):
    quiz = Quiz.query.get_or_404(quiz_id)
    form = QuestionForm()
    if form.validate_on_submit():
        question = Question(
            quiz_id=quiz.id,
            text=form.text.data.strip(),
            option_a=form.option_a.data.strip(),
            option_b=form.option_b.data.strip(),
            option_c=form.option_c.data.strip(),
            option_d=form.option_d.data.strip(),
            correct_option=form.correct_option.data,
        )
        db.session.add(question)
        db.session.commit()
        flash("Question added successfully.", "success")
        return redirect(url_for("quiz_questions", quiz_id=quiz.id))
    return render_template("question_form.html", form=form, quiz=quiz, title_text="Add Question")


@app.route("/admin/questions/<int:question_id>/edit", methods=["GET", "POST"])
@admin_required
def edit_question(question_id):
    question = Question.query.get_or_404(question_id)
    form = QuestionForm(obj=question)
    if form.validate_on_submit():
        question.text = form.text.data.strip()
        question.option_a = form.option_a.data.strip()
        question.option_b = form.option_b.data.strip()
        question.option_c = form.option_c.data.strip()
        question.option_d = form.option_d.data.strip()
        question.correct_option = form.correct_option.data
        db.session.commit()
        flash("Question updated successfully.", "success")
        return redirect(url_for("quiz_questions", quiz_id=question.quiz_id))
    return render_template("question_form.html", form=form, quiz=question.quiz, title_text="Edit Question")


@app.route("/admin/questions/<int:question_id>/delete", methods=["POST"])
@admin_required
def delete_question(question_id):
    question = Question.query.get_or_404(question_id)
    quiz_id = question.quiz_id
    db.session.delete(question)
    db.session.commit()
    flash("Question deleted successfully.", "warning")
    return redirect(url_for("quiz_questions", quiz_id=quiz_id))


@app.route("/quiz/<int:quiz_id>/attempt", methods=["GET", "POST"])
@login_required
def attempt_quiz(quiz_id):
    quiz = Quiz.query.get_or_404(quiz_id)
    questions = Question.query.filter_by(quiz_id=quiz.id).all()
    if not questions:
        flash("This quiz has no questions yet.", "warning")
        return redirect(url_for("student_dashboard"))

    if request.method == "GET":
        random.shuffle(questions)
        start_key = f"quiz_start_{quiz.id}_{current_user.id}"
        session[start_key] = datetime.utcnow().isoformat()
        end_time = datetime.utcnow() + timedelta(minutes=quiz.time_limit)
        return render_template("attempt_quiz.html", quiz=quiz, questions=questions, end_time=end_time)

    start_key = f"quiz_start_{quiz.id}_{current_user.id}"
    started_at_str = session.get(start_key)
    try:
        started_at = datetime.fromisoformat(started_at_str)
    except:
        started_at = datetime.utcnow() if started_at_str else datetime.utcnow()

    answers = {}
    score = 0
    for question in questions:
        selected = request.form.get(f"q_{question.id}", None)

        # handle not answered case
        if selected is None:
            is_correct = False
        else:
            is_correct = selected == question.correct_option
        if is_correct:
            score += 1
        answers[question.id] = (selected, is_correct)

    completed_at = datetime.utcnow()
    time_taken = int((completed_at - started_at).total_seconds())

    attempt = Attempt(user_id=current_user.id, quiz_id=quiz.id, score=score, total_questions=len(questions), time_taken=time_taken, started_at=started_at, completed_at=completed_at)
    db.session.add(attempt)
    db.session.flush()

    for question in questions:
        selected, is_correct = answers.get(question.id, (None, False))
        db.session.add(AttemptAnswer(attempt_id=attempt.id, question_id=question.id, selected_option=selected, is_correct=is_correct))

    db.session.commit()
    session.pop(start_key, None)
    flash("Quiz submitted successfully.", "success")
    return redirect(url_for("result", attempt_id=attempt.id))


@app.route("/result/<int:attempt_id>")
@login_required
def result(attempt_id):
    attempt = Attempt.query.get_or_404(attempt_id)
    if attempt.user_id != current_user.id and current_user.role != "admin":
        abort(403)
    return render_template("result.html", attempt=attempt)


@app.route("/leaderboard")
def leaderboard():
    quizzes = Quiz.query.order_by(Quiz.created_at.desc()).all()
    if not quizzes:
        return render_template("leaderboard.html", quizzes=[], selected_quiz=None, rows=[])
    quiz_id = request.args.get("quiz_id", type=int)
    selected_quiz = Quiz.query.get_or_404(quiz_id) if quiz_id else quizzes[0]
    rows = get_best_attempts_for_quiz(selected_quiz.id)
    return render_template("leaderboard.html", quizzes=quizzes, selected_quiz=selected_quiz, rows=rows)


@app.route("/admin/quizzes/<int:quiz_id>/export/csv")
@admin_required
def export_quiz_csv(quiz_id):
    quiz = Quiz.query.get_or_404(quiz_id)
    attempts = Attempt.query.filter_by(quiz_id=quiz.id).order_by(Attempt.score.desc(), Attempt.time_taken.asc()).all()
    output = StringIO()
    writer = csv.writer(output)
    writer.writerow(["Student", "Quiz", "Score", "Total Questions", "Time Taken (seconds)", "Completed At"])
    for attempt in attempts:
        writer.writerow([attempt.user.username, quiz.title, attempt.score, attempt.total_questions, attempt.time_taken, attempt.completed_at.strftime("%Y-%m-%d %H:%M:%S")])
    mem = BytesIO()
    mem.write(output.getvalue().encode("utf-8"))
    mem.seek(0)
    return send_file(mem, as_attachment=True, download_name=f"{quiz.title.replace(' ', '_')}_results.csv", mimetype="text/csv")


@app.errorhandler(403)
def forbidden(_):
    return render_template("landing.html", forbidden=True), 403


if __name__ == "__main__":
    app.run(debug=True)
