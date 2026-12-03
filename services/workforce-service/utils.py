from flask import jsonify, request
from flask_bcrypt import bcrypt
from functools import wraps
from sqlalchemy.exc import SQLAlchemyError, IntegrityError, OperationalError
from datetime import date, datetime, timezone, timedelta

import jwt
import os

from extensions import db
from models import User, StaffProfile

EDITABLE_FIELDS = {"email", "display_name", "role", "is_active"}
REQUIRED_FIELDS = {"email", "display_name", "role"}

def hash_and_check_password_constraints(password):

    password_min_length = 10
    password_max_length = 64

    if (not isinstance(password, str) or
        len(password) < password_min_length or
        len(password) > password_max_length or
        not any(ch.isupper() for ch in password) or
        not any(ch.islower() for ch in password) or
        not any(ch.isdigit() for ch in password)
        ):
        return None, f"Please pass a password of length between {password_min_length} and {password_max_length} with a mix of lowercase, uppercase and number characters"

    salt = bcrypt.gensalt()
    return bcrypt.hashpw(password.encode('utf-8'), salt).decode('utf-8'), None

def availability_of_required_fields(data: dict, required_fields: set):
    if not isinstance(data, dict):
        return False, "The payload must be of type JSON ;)"

    missing_fields = required_fields - set(data.keys())
    if missing_fields:
        return False, f"Please pass the following required attributes ({', '.join(missing_fields)})"

    return True, None

def validate_user_data_payload(data: dict, is_update: bool = False):
    FieldsRequiredForUser = {"email", "display_name", "role", "password_hash", "profile"}
    EditableFieldsForUser = {"email", "display_name", "role", "is_active"}
    verified_user_data = {}

    valid, error = availability_of_required_fields(data, FieldsRequiredForUser)
    if not valid and not is_update:
        return None, error
    if is_update:
        if data.get("password_hash"):
            return None, "Passwords CANNOT be updated through this endpoint!!!"   
        elif not any(property in EditableFieldsForUser for property in data.keys()):
            return None, f"To update a user, please pass at least one of the following attributes ({', '.join(EditableFieldsForUser)})"

    for property, value in data.items():
        if property not in (FieldsRequiredForUser | EditableFieldsForUser):
            return None, f"Attribute {property} is rejected :("
        elif property == "profile":
            continue
        elif property == "is_active" and not isinstance(value, bool):
            return None, f"Attribute {property} not correct data type(Bool) :("
        elif property != "is_active" and not isinstance(value, str):
            return None, f"Attribute {property} not correct data type(String) :("

        verified_user_data[property] = value

    return verified_user_data, None

def validate_profile_data_payload(data, is_update: bool = False):
    FieldsRequiredForProfile = {"full_name", "job_title", "employee_number"}
    EditableFieldsForProfile = {"full_name", "job_title", "team", "phone", "employee_number"}
    verified_profile_data = {}

    valid, error = availability_of_required_fields(data, FieldsRequiredForProfile)
    if not valid and not is_update:
        return None, error
    if is_update and not any(property in EditableFieldsForProfile for property in data.keys()):
        return None, f"To update a user profile, please pass at least one of the following attributes ({', '.join(EditableFieldsForProfile)})"

    for property, value in data.items():
        if property not in (FieldsRequiredForProfile | EditableFieldsForProfile) or not isinstance(value, str):
            return None, f"Attribute {property} is rejected/not correct data type(String) :("

        verified_profile_data[property] = value

    return verified_profile_data, None

def validate_availability_data_payload(data, mode):
    FieldsRequiredForAvailability = {"default_shift", "working_days", "start_date", "end_date", "type", "created_by"}
    EditableFieldsForAvailability = {"default_shift", "working_days","staff_id", "start_date", "end_date", "type", "note"}
    verified_availability_data = {}

    if not isinstance(data, dict):
        return None, "The payload must be of type JSON ;)"

    match mode:
        case "create":
            missing_fields = FieldsRequiredForAvailability - set(data.keys())
            if missing_fields:
                return None, f"To add shift details for a user, please pass the attributes ({', '.join(missing_fields)})"
        case "update":
            has_overlap = any(property in EditableFieldsForAvailability for property in data.keys())
            if not has_overlap:
                return None, f"To update shift details for a user, please pass at least one of the following attributes ({', '.join(EditableFieldsForAvailability)})"

    for property, value in data.items():
        if property == "working_days" and (not isinstance(value, list) or not all(isinstance(day, int) or day < 1 or day > 7 for day in value)):
            return None, f"Attribute {property} must be a list of integers with values between 1 and 7, representing the days of the week (Mon-Sun)"
        elif property in {"start_date", "end_date"} and not isinstance(value, date):
            return None, f"Attribute {property} must be a properly format date (YYYY-MM-DD)!"
        elif not isinstance(value, str):
            return None, f"Attribute {property} must be a String!"
        if property not in (FieldsRequiredForAvailability | EditableFieldsForAvailability) or not isinstance(value, str):
            return None, f"Attribute {property} is rejected/not correct data type(String) :("

        verified_availability_data[property] = value

    return verified_availability_data, None

def database_error_response(e: SQLAlchemyError):
    db.session.rollback()

    if isinstance(e, IntegrityError):
        return jsonify({
            "code": "user_conflict",
            "message": "New user details conflict with exisiting user records"
        }), 409

    if isinstance(e, OperationalError):
        return jsonify({
            "code": "database_unavailable",
            "message": "The database service is temporarily unavailable"
        }), 503

    return jsonify({
        "code": "database_error",
        "message": str(e)
    }), 500

def compile_full_user_and_profile(user: User, profile: StaffProfile, mode):
    return {
        "user_id": user.id,
        "email": user.email,
        "role": user.role,
        "is_active": user.is_active,
        "updated_at": user.updated_at,
        "account": {
            "staff_id": profile.id,
            "full_name": profile.full_name,
            "job_title": profile.job_title,
            "team": profile.team,
            "phone": profile.phone,
            "employee_number": profile.employee_number,
            "default_shift": profile.default_shift,
            "working_days": profile.working_days,
            "created_at": profile.created_at,
            "updated_at": profile.updated_at
        }
    }

def compile_summary_user_and_profile(user: User, profile: StaffProfile):
    return {
        "user_id": user.id,
        "email": user.email,
        "role": user.role,
        "is_active": user.is_active,
        "account": {
            "staff_id": profile.id,
            "full_name": profile.full_name,
            "job_title": profile.job_title,
            "team": profile.team
        }
    }

def grant_token(user: User, current_app):
    token = jwt.encode(
        {
            "sub": str(user.id),
            "role": user.role,
            "iat": datetime.now(timezone.utc), # Records when token was created
            "exp": datetime.now(timezone.utc) + timedelta(minutes=15), # Records when token needs to expire
            "iss": current_app.config["JWT_ISSUER"],
            "aud": current_app.config["JWT_AUDIENCE"]
        },
        current_app.config["JWT_SECRET_KEY"],
        algorithm="HS256"
    )
    return token

def verify_jwt_token(jwt_token):
    try:
        return jwt.decode(
            jwt_token,
            os.getenv("JWT_SECRET_KEY"),
            algorithms=["HS256"],
            issuer=os.getenv("WORKFORCE_JWT_ISSUER"),
            audience=os.getenv("WORKFORCE_JWT_AUDIENCE")
        )
    except jwt.InvalidTokenError:
        return None

def require_roles(*allowed_roles: str):
    def inner_func(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            auth_header = request.headers.get("Authorization", "")
            scheme, _, jwt_token = auth_header.partition(" ")

            if scheme.lower() != "bearer" or not jwt_token:
                return jsonify({
                    "code": "unauthorized_request",
                    "message": "A Bearer access token is required to carry this function!"
                }), 401

            jwt_token = verify_jwt_token(jwt_token)
            if jwt_token is None:
                return jsonify({
                    "code": "unauthorized_request",
                    "message": "The Bearer token is expired or invalid."
                }), 401
            user_id = jwt_token.get("sub")

            try:
                user = db.session.get(User, user_id)
            except SQLAlchemyError as e:
                return database_error_response(e)

            if user is None or not user.is_active:
                return jsonify({
                    "code": "unauthorized_request",
                    "message": "User not available"
                }), 403

            if user.role not in allowed_roles:
                return jsonify({
                    "code": "forbidden",
                    "message": "You do not have permission to perform this action"
                }), 403

            return func(*args, **kwargs)
        return wrapper
    return inner_func

