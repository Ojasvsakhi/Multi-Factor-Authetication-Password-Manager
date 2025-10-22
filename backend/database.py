from flask_sqlalchemy import SQLAlchemy
from datetime import datetime
import os
from dotenv import load_dotenv
import bcrypt
import uuid
import logging
from cryptography.fernet import Fernet
import base64
import hashlib

# Load environment variables
load_dotenv()

db = SQLAlchemy()

# Helper functions for encryption
def derive_key(master_key: str) -> bytes:
    """Derive a 32-byte key from the master key"""
    return base64.urlsafe_b64encode(hashlib.sha256(master_key.encode()).digest())

def encrypt_password(plain_text: str, master_key: str) -> str:
    key = derive_key(master_key)
    f = Fernet(key)
    return f.encrypt(plain_text.encode()).decode()

def decrypt_password(encrypted_text: str, master_key: str) -> str:
    key = derive_key(master_key)
    f = Fernet(key)
    return f.decrypt(encrypted_text.encode()).decode()


class Password(db.Model):
    __tablename__ = 'passwords'
    
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    service = db.Column(db.String(255), nullable=False)
    username = db.Column(db.String(255), nullable=False)
    password = db.Column(db.Text, nullable=False)  # Stored encrypted
    category = db.Column(db.String(50), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def to_dict(self, master_key=None):
        """Convert password object to dictionary"""
        decrypted_password = self.password
        if master_key:
            try:
                decrypted_password = decrypt_password(self.password, master_key)
            except Exception as e:
                logging.error(f"Error decrypting password {self.id}: {str(e)}")
                decrypted_password = None
        return {
            'id': self.id,
            'service': self.service,
            'username': self.username,
            'password': decrypted_password,
            'category': self.category,
            'created_at': self.created_at.isoformat(),
            'updated_at': self.updated_at.isoformat()
        }


class User(db.Model):
    __tablename__ = 'users'
    
    id = db.Column(db.Integer, primary_key=True)
    uid = db.Column(db.String(36), unique=True, nullable=False, default=lambda: str(uuid.uuid4()))
    email = db.Column(db.String(120), unique=True, nullable=False)
    username = db.Column(db.String(80), unique=True)
    master_key_hash = db.Column(db.String(128))
    matrix_pattern = db.Column(db.String(36))
    image_index = db.Column(db.Integer)
    puzzle_completed = db.Column(db.Boolean, default=False)
    otp_verified = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    last_login = db.Column(db.DateTime)
    passwords = db.relationship('Password', backref='user', lazy=True)

    def __init__(self, email: str):
        self.email = email
        self.uid = str(uuid.uuid4())

    def set_master_key(self, master_key: str):
        """Hash and store the master key"""
        salt = bcrypt.gensalt()
        hashed = bcrypt.hashpw(master_key.encode('utf-8'), salt)
        self.master_key_hash = hashed.decode('utf-8')

    def verify_master_key(self, master_key: str) -> bool:
        """Verify the master key"""
        if not self.master_key_hash:
            logging.error(f"No master key hash found for user: {self.username}")
            return False
        try:
            stored_hash = self.master_key_hash.encode('utf-8')
            result = bcrypt.checkpw(master_key.encode('utf-8'), stored_hash)
            logging.info(f"Master key verification for {self.username}: {result}")
            return result
        except Exception as e:
            logging.error(f"Master key verification error for {self.username}: {str(e)}")
            return False

    # Matrix and puzzle methods remain unchanged
    def set_matrix_pattern(self, matrix: list) -> bool:
        try:
            if not matrix or len(matrix) != 6 or any(len(row) != 6 for row in matrix):
                logging.error("Invalid matrix format")
                return False
            matrix_str = ''.join([''.join(map(str, row)) for row in matrix])
            logging.info(f"Setting matrix pattern: {matrix_str}")
            self.matrix_pattern = matrix_str
            return True
        except Exception as e:
            logging.error(f"Error setting matrix pattern: {str(e)}")
            return False

    def verify_matrix_pattern(self, matrix: list) -> bool:
        try:
            if not self.matrix_pattern:
                logging.error(f"No matrix pattern found for user: {self.username}")
                return False
            submitted = ''.join([''.join(map(str, row)) for row in matrix])
            stored = self.matrix_pattern
            logging.info(f"Stored pattern: {stored}, Submitted pattern: {submitted}")
            return submitted == stored
        except Exception as e:
            logging.error(f"Matrix verification error for {self.username}: {str(e)}")
            return False

    def complete_puzzle(self):
        self.puzzle_completed = True
        db.session.commit()

    def set_image_index(self, index: int) -> bool:
        try:
            if not isinstance(index, int) or index < 0 or index > 5:
                logging.error("Invalid image index")
                return False
            self.image_index = index
            return True
        except Exception as e:
            logging.error(f"Error setting image index: {str(e)}")
            return False

    def get_image_index(self) -> int:
        return self.image_index

    # User retrieval helpers
    @staticmethod
    def get_by_email(email: str) -> 'User':
        return User.query.filter_by(email=email).first()

    @staticmethod
    def get_by_username(username: str) -> 'User':
        return User.query.filter_by(username=username).first()

    @staticmethod
    def create_user(email: str) -> 'User':
        user = User(email=email)
        db.session.add(user)
        db.session.commit()
        return user

    # Password methods with encryption
    def get_passwords(self, master_key=None):
        return [p.to_dict(master_key) for p in self.passwords]

    def add_password(self, service: str, username: str, password: str, category: str, master_key: str) -> Password:
        try:
            encrypted = encrypt_password(password, master_key)
            new_password = Password(
                user_id=self.id,
                service=service,
                username=username,
                password=encrypted,
                category=category
            )
            db.session.add(new_password)
            db.session.commit()
            return new_password
        except Exception as e:
            db.session.rollback()
            logging.error(f"Error adding password: {str(e)}")
            raise

    def get_password_by_service(self, service: str, master_key=None):
        return [p.to_dict(master_key) for p in self.passwords if p.service.lower() == service.lower()]

    def search_passwords(self, query: str, master_key=None):
        query = query.lower()
        return [p.to_dict(master_key) for p in self.passwords 
                if query in p.service.lower() or query in p.username.lower()]

    def delete_password(self, password_id: int) -> bool:
        try:
            password = Password.query.filter_by(id=password_id, user_id=self.id).first()
            if password:
                db.session.delete(password)
                db.session.commit()
                return True
            return False
        except Exception as e:
            db.session.rollback()
            logging.error(f"Error deleting password: {str(e)}")
            return False


def init_db(app):
    database_url = os.getenv('DATABASE_URL')
    if database_url and database_url.startswith('postgres://'):
        database_url = database_url.replace('postgres://', 'postgresql://', 1)
    
    app.config['SQLALCHEMY_DATABASE_URI'] = database_url
    app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
    
    db.init_app(app)
    
    with app.app_context():
        try:
            db.create_all()
            logging.info("Database tables created successfully")
        except Exception as e:
            logging.error(f"Error initializing database: {str(e)}")
            raise
