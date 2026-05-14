import os
from flask import Flask, render_template, request, redirect, url_for, flash, jsonify
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, UserMixin, login_user, login_required, logout_user, current_user
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime
from dotenv import load_dotenv

load_dotenv()

app = Flask(__name__)
app.config['SECRET_KEY'] = os.getenv('SECRET_KEY', 'dev-secret-change-in-production')
app.config['SQLALCHEMY_DATABASE_URI'] = os.getenv('DATABASE_URL', 'sqlite:///skillswap.db')
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

db = SQLAlchemy(app)
login_manager = LoginManager(app)
login_manager.login_view = 'login'

# ---------- Models ----------

class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    password_hash = db.Column(db.String(200), nullable=False)
    credits = db.Column(db.Integer, default=100)
    portfolio_url = db.Column(db.String(500), default='')
    verified = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

class Category(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(80), unique=True, nullable=False)
    slug = db.Column(db.String(80), unique=True, nullable=False)

class Listing(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, nullable=False)
    price = db.Column(db.Integer, nullable=False, default=0)  # credits offered
    status = db.Column(db.String(20), default='open')  # open, completed
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    category_id = db.Column(db.Integer, db.ForeignKey('category.id'), nullable=False)
    user = db.relationship('User', backref='listings')
    category = db.relationship('Category', backref='listings')

class Interest(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    listing_id = db.Column(db.Integer, db.ForeignKey('listing.id'), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    message = db.Column(db.Text, default='')
    status = db.Column(db.String(20), default='pending')  # pending, accepted, completed, cancelled
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    listing = db.relationship('Listing', backref='interests')
    user = db.relationship('User', backref='interests')

# ---------- Login Manager ----------

@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))

# ---------- Context Processor ----------

@app.context_processor
def inject_categories():
    return dict(categories=Category.query.all())

# ---------- Routes ----------

@app.route('/')
def index():
    search = request.args.get('search', '')
    category_id = request.args.get('category', type=int)
    query = Listing.query.filter_by(status='open')
    if search:
        query = query.filter(Listing.title.contains(search) | Listing.description.contains(search))
    if category_id:
        query = query.filter_by(category_id=category_id)
    listings = query.order_by(Listing.created_at.desc()).all()
    return render_template('index.html', listings=listings, search=search, selected_category=category_id)

@app.route('/listings/<int:id>')
def listing_detail(id):
    listing = Listing.query.get_or_404(id)
    return render_template('item_detail.html', listing=listing)

@app.route('/listings/new', methods=['GET', 'POST'])
@login_required
def new_listing():
    if request.method == 'POST':
        title = request.form.get('title')
        description = request.form.get('description')
        price = request.form.get('price', type=int, default=0)
        category_id = request.form.get('category_id', type=int)
        if not title or not description or not category_id:
            flash('Title, description, and category are required.', 'danger')
            return redirect(url_for('new_listing'))
        listing = Listing(
            title=title,
            description=description,
            price=price,
            user_id=current_user.id,
            category_id=category_id
        )
        db.session.add(listing)
        db.session.commit()
        flash('Listing created!', 'success')
        return redirect(url_for('index'))
    return render_template('post.html')

@app.route('/listings/<int:id>/interest', methods=['POST'])
@login_required
def express_interest(id):
    listing = Listing.query.get_or_404(id)
    if listing.user_id == current_user.id:
        flash('You cannot express interest in your own listing.', 'warning')
        return redirect(url_for('listing_detail', id=id))
    existing = Interest.query.filter_by(listing_id=id, user_id=current_user.id, status='pending').first()
    if existing:
        flash('You already expressed interest.', 'info')
        return redirect(url_for('listing_detail', id=id))
    message = request.form.get('message', '')
    interest = Interest(listing_id=id, user_id=current_user.id, message=message)
    db.session.add(interest)
    db.session.commit()
    flash('Interest expressed! The listing owner will review.', 'success')
    return redirect(url_for('listing_detail', id=id))

@app.route('/listings/<int:id>/accept/<int:interest_id>', methods=['POST'])
@login_required
def accept_interest(id, interest_id):
    listing = Listing.query.get_or_404(id)
    if listing.user_id != current_user.id:
        flash('Only the listing owner can accept.', 'danger')
        return redirect(url_for('listing_detail', id=id))
    interest = Interest.query.get_or_404(interest_id)
    if interest.listing_id != listing.id:
        flash('Invalid interest.', 'danger')
        return redirect(url_for('listing_detail', id=id))
    # Transfer credits to escrow (simplified: deduct from learner, add to tutor after completion)
    # For now, we just mark accepted and deduct credits from learner
    learner = User.query.get(interest.user_id)
    if learner.credits < listing.price:
        flash('Learner does not have enough credits.', 'danger')
        return redirect(url_for('listing_detail', id=id))
    learner.credits -= listing.price
    db.session.add(learner)
    interest.status = 'accepted'
    db.session.commit()
    flash('Interest accepted. Credits held in escrow (simulated).', 'success')
    return redirect(url_for('listing_detail', id=id))

@app.route('/listings/<int:id>/complete/<int:interest_id>', methods=['POST'])
@login_required
def complete_trade(id, interest_id):
    listing = Listing.query.get_or_404(id)
    interest = Interest.query.get_or_404(interest_id)
    # Both sides can mark complete; for simplicity, only owner marks complete and credits released
    if listing.user_id == current_user.id:
        interest.status = 'completed'
        listing.status = 'completed'
        # Release credits to owner
        owner = User.query.get(listing.user_id)
        owner.credits += listing.price
        db.session.add(owner)
        # Mark both users as verified if not already
        learner = User.query.get(interest.user_id)
        if not learner.verified:
            learner.verified = True
        if not owner.verified:
            owner.verified = True
        db.session.commit()
        flash('Trade completed! Credits released.', 'success')
    else:
        flash('Only the listing owner can complete the trade.', 'danger')
    return redirect(url_for('listing_detail', id=id))

@app.route('/listings/<int:id>/cancel/<int:interest_id>', methods=['POST'])
@login_required
def cancel_interest(id, interest_id):
    interest = Interest.query.get_or_404(interest_id)
    if interest.user_id != current_user.id and interest.listing.user_id != current_user.id:
        flash('You cannot cancel this interest.', 'danger')
        return redirect(url_for('listing_detail', id=id))
    if interest.status == 'accepted':
        # Refund credits
        learner = User.query.get(interest.user_id)
        learner.credits += interest.listing.price
        db.session.add(learner)
    interest.status = 'cancelled'
    db.session.commit()
    flash('Interest cancelled.', 'info')
    return redirect(url_for('listing_detail', id=id))

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')
        if not username or not password:
            flash('Username and password required.', 'danger')
            return redirect(url_for('register'))
        if User.query.filter_by(username=username).first():
            flash('Username already taken.', 'danger')
            return redirect(url_for('register'))
        user = User(username=username)
        user.set_password(password)
        db.session.add(user)
        db.session.commit()
        flash('Registered successfully. Please log in.', 'success')
        return redirect(url_for('login'))
    return render_template('register.html')

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')
        user = User.query.filter_by(username=username).first()
        if user and user.check_password(password):
            login_user(user)
            flash('Logged in.', 'success')
            next_page = request.args.get('next')
            return redirect(next_page or url_for('index'))
        flash('Invalid credentials.', 'danger')
    return render_template('login.html')

@app.route('/logout')
@login_required
def logout():
    logout_user()
    flash('Logged out.', 'info')
    return redirect(url_for('index'))

@app.route('/user/<username>')
def user_profile(username):
    user = User.query.filter_by(username=username).first_or_404()
    listings = Listing.query.filter_by(user_id=user.id).order_by(Listing.created_at.desc()).all()
    return render_template('user_profile.html', profile_user=user, listings=listings)

# ---------- Seed Data (run once) ----------

@app.cli.command('seed')
def seed():
    """Seed database with categories and a demo user."""
    categories = [
        ('Coding Help', 'coding'),
        ('Essay Editing', 'essay'),
        ('Design', 'design'),
        ('Language Tutoring', 'language'),
        ('Math Tutoring', 'math'),
        ('Music Lessons', 'music'),
        ('Other', 'other'),
    ]
    for name, slug in categories:
        if not Category.query.filter_by(slug=slug).first():
            db.session.add(Category(name=name, slug=slug))
    # Demo user
    if not User.query.filter_by(username='demo').first():
        user = User(username='demo', credits=200)
        user.set_password('demo123')
        db.session.add(user)
    db.session.commit()
    print('Database seeded.')

# ---------- Create Tables ----------

with app.app_context():
    db.create_all()

if __name__ == '__main__':
    app.run(debug=True)
# trying
# trying
