from flask import Flask, request, jsonify, current_app
from flask_sqlalchemy import SQLAlchemy
from flask_bcrypt import bcrypt
from sqlalchemy import or_
from sqlalchemy.exc import SQLAlchemyError
from pathlib import Path
from dotenv import load_dotenv

import os

from models import User, StaffProfile
from extensions import db, migrate
from utils import (
    hash_and_check_password_constraints, 
    validate_user_data_payload,
    validate_profile_data_payload,
    validate_availability_data_payload,
    database_error_response,
    compile_full_user_and_profile,
    compile_summary_user_and_profile,
    return_user_details,
    grant_token,
    verify_jwt_token,
    require_roles
)


load_dotenv(Path(__file__).resolve().parents[2] / ".env")

def create_app():
    app = Flask(__name__)

    app.config["SQLALCHEMY_DATABASE_URI"] = f"postgresql+psycopg://{os.getenv("DB_USER")}:{os.getenv("DB_PASSWORD")}@{os.getenv("DB_HOST")}:5432/workforce"
    app.config["JWT_SECRET_KEY"] = os.getenv("JWT_SECRET_KEY")
    app.config["JWT_ISSUER"] = os.getenv("WORKFORCE_JWT_ISSUER")
    app.config["JWT_AUDIENCE"] = os.getenv("WORKFORCE_JWT_AUDIENCE")

    db.init_app(app)
    migrate.init_app(app, db)
    return app

app = create_app()

@app.route("/api/v1/workforce/health", methods=["GET"])
def health():
    try:
        db.session.execute(db.text("SELECT 1"))
        db_status = "connected"
    except Exception:
        return jsonify({
            "service status": "healthy",
            "service": "workforce-service",
            "language": "python",
            "database status": "disconnected"
        }), 500

    return jsonify({
        "service status": "healthy",
        "service": "workforce-service",
        "language": "python",
        "database status": db_status
    }), 200

@app.route("/api/v1/sudousers", methods=["POST"])
def create_sudo_users():
    # A temp API route to add the initial admin & manager user/s
    data = request.get_json()
    
    # Validate data & hash password
    password = data.pop("password", None)
    data["password_hash"], password_err = hash_and_check_password_constraints(password)
    if password_err:
        return jsonify({
            "code": "invalid_request",
            "message": password_err
        }), 400
    
    verified_user_data, error = validate_user_data_payload(data)
    if error:
        return jsonify({
            "code": "invalid_object",
            "message": str(error)
        }), 400

    verified_profile_data, error = validate_profile_data_payload(data.get("profile"))

    try:
        # Unpacks user_data to a User object
        user = User(**verified_user_data)
        db.session.add(user)
        db.session.flush()
    
        # Unpacks profile_data to a StaffProfiles object
        profile = StaffProfile(user_id=user.id, **verified_profile_data)
        db.session.add(profile)
    
        db.session.commit()
    except SQLAlchemyError as e:
        return database_error_response(e)
    
    return jsonify(compile_full_user_and_profile(user, profile, "viewFullUser")), 201
    

@app.route("/api/v1/users", methods=["POST"])
@require_roles("administrator")
def create_user():
    data = request.get_json()

    # Validate data & hash password
    password = data.pop("password", None)
    data["password_hash"], password_err = hash_and_check_password_constraints(password)
    if password_err:
        return jsonify({
            "code": "invalid_request",
            "message": password_err
        }), 400

    verified_user_data, error = validate_user_data_payload(data)
    if error:
        return jsonify({
            "code": "invalid_object",
            "message": str(error)
        }), 400

    verified_profile_data, error = validate_profile_data_payload(data.get("profile"))
    if error:
        return jsonify({
            "code": "invalid_request",
            "message": str(error)
        }), 400
    
    try:
        # Unpacks user_data to a User object
        user = User(**verified_user_data)
        db.session.add(user)
        db.session.flush()

        # Unpacks profile_data to a StaffProfiles object
        profile = StaffProfile(user_id=user.id, **verified_profile_data)
        db.session.add(profile)

        db.session.commit()
    except SQLAlchemyError as e:
        return database_error_response(e)

    return jsonify(compile_full_user_and_profile(user, profile, "viewFullUser")), 201

@app.route("/api/v1/users/login", methods=["POST"])
def user_login():
    data = request.get_json()

    if not isinstance(data, dict):
        return jsonify({
            "code": "invalid_request",
            "message": "Request body must be a JSON object."
        }), 400

    email = data.get("email")
    password = data.get("password")

    if (not isinstance(email, str) or not email or not isinstance(password, str) or not password):
        return jsonify({
            "code": "invalid_request",
            "message": "Both 'email' and 'password' fields are mandatory to login!"
        }), 400

    try:
        query = db.select(User).where(User.email == email)
        user: User = db.session.execute(query).scalar_one_or_none()
    except SQLAlchemyError as e:
        return database_error_response(e)

    if not user or not user.is_active or not bcrypt.checkpw(password.encode("utf-8"), user.password_hash.encode("utf-8")):
        return jsonify({
            "code": "invalid_request",
            "message": "Email or password is incorrect"
        }), 401

    auth_token = grant_token(user, current_app)
    return jsonify({
        "access_token": auth_token,
        "token_type": "Bearer",
        "expires_in": 900
    }), 200

@app.route("/api/v1/users/me", methods=["GET"])
def whoami():
    auth_header = request.headers.get("Authorization", "")
    scheme, _, jwt_token = auth_header.partition(" ")

    if scheme.lower() != "bearer" or not jwt_token:
        return jsonify({
            "code": "unauthorized_request",
            "message": "A Bearer access token is required to carry this function!"
        }), 401

    jwt_token = verify_jwt_token(jwt_token)
    if not jwt_token:
        return jsonify({
            "code": "unauthorized_request",
            "message": "The Bearer token is expired or invalid!"
        }), 401
    user_id = jwt_token.get("sub")

    try:
        profile = db.select(StaffProfile).where(StaffProfile.user_id == user_id)
        user = db.session.get(User, user_id)
        if user is None:
            return jsonify({
                "code": "unauthorized_request",
                "message": "The user is unavailable!" 
            }), 401
    except SQLAlchemyError as e:
        return database_error_response(e)

    return jsonify(compile_full_user_and_profile(user, profile)), 200

@app.route("/api/v1/workforce/users", methods=["GET"])
@require_roles("administrator", "manager")
def search_and_filter_users():
    try:
        limit = int(request.args.get("limit", 20))
        offset = int(request.args.get("offset", 0))
    except ValueError:
        return jsonify({
            "code": "invalid_request",
            "message": "Please pass limit & offset as integers"
        }), 400

    if not 1 <= limit <= 100 or offset < 0:
        return jsonify({
            "code": "invalid_request",
            "message": "Please pass limit between 0 and 100, offset must be greater than or equal to 0"
        }), 400

    try:
        stmt = db.select(User, StaffProfile).outerjoin(StaffProfile, StaffProfile.user_id == User.id)

        role = (request.args.get("role") or "")
        if role:
            if not isinstance(role, str):
                return jsonify({
                    "code": "invalid_request",
                    "message": "A String value must be passed to filter users by roles."
                }), 400
            if role.lower() not in {"admin", "manager", "technician"}:
                return jsonify({
                    "code": "invalid_request",
                    "message": "role must be filtered with 'Admin', 'Manager' or 'Technician'"
                }), 400
            stmt = stmt.where(User.role == role.strip())

        match_email_or_name = request.args.get("name_or_email_pattern", "")
        if not isinstance(match_email_or_name, str):
            return jsonify({
                "code": "invalid_request",
                "message": "A String value must be passed to filter users by name or email."
            }), 400
        if match_email_or_name:
            pattern = f"%{match_email_or_name.strip()}%"
            stmt = stmt.where(or_(
                User.display_name.ilike(pattern),
                User.email.ilike(pattern)
            ))

        active = request.args.get("is_active")
        if active:
            if not isinstance(active, str):
                return jsonify({
                    "code": "invalid_request",
                    "message": "A String value must be passed to filter users by activity status."
                }), 400
            if active.lower() not in {"true", "false"}:
                return jsonify({
                    "code": "invalid_request",
                    "message": "activity status must be filtered with either 'true' or 'false'"
                }), 400
            stmt = stmt.where(User.is_active == (active.lower() == "true"))

        stmt = stmt.order_by(User.id.asc()).limit(limit).offset(offset)
        rows = db.session.execute(stmt).all()

        return jsonify({
            "users": [
                compile_summary_user_and_profile(user, profile)
                for user, profile in rows
            ],
            "pagination": {
                "limit": limit,
                "offset": offset
            }
        }), 200

    except SQLAlchemyError as e:
        return database_error_response(e)

@app.route("/api/v1/users/<uuid:user_id>", methods=["GET"])
@require_roles("administrator", "manager")
def view_user(user_id):
    try:
        profile = db.session.execute(db.select(StaffProfile).where(StaffProfile.user_id == user_id)).scalar_one_or_none()
        user = db.session.get(User, user_id)

        if user is None:
            return jsonify({
                "code": "user_unavailable",
                "message": "The requested user was not found!"
            }), 404

    except SQLAlchemyError as e:
        return database_error_response(e)

    return jsonify(compile_full_user_and_profile(user, profile)), 201

@app.route("/api/v1/users/<uuid:user_id>", methods=["PATCH"])
@require_roles("administrator")
def update_user_details(user_id):
    data = request.get_json()
    verified_user_data, error = validate_user_data_payload(data, is_update=True)

    if error:
        return jsonify({
            "code": "invalid_request",
            "message": str(error)
        }), 400

    try:
        profile = db.session.execute(db.select(StaffProfile).where(StaffProfile.user_id == user_id)).scalar_one_or_none()
        user = db.session.get(User, user_id)
        if user is None:
            return jsonify({
                "code": "user_unavailable",
                "message": "The requested user was not found!"
            }), 404

        for property, value in verified_user_data.items():
            setattr(user, property, value)

        db.session.add(user)
        db.session.commit()
        db.session.refresh(user)

        if profile is None:
            return jsonify({
                "code": "invalid_profile",
                "message": "The profile requested was not found"
            }), 404
    except SQLAlchemyError as e:
        return database_error_response(e)

    return jsonify(compile_full_user_and_profile(user, profile)), 201

@app.route("/api/v1/users/<uuid:user_id>/profile", methods=["PATCH"])
@require_roles("administrator", "manager")
def update_user_profile(user_id):
    data = request.get_json()
    verified_profile_data, error = validate_profile_data_payload(data, is_update=True)

    if error:
        return jsonify({
            "code": "invalid_request",
            "message": str(error)
        }), 400

    try:
        query = db.select(StaffProfile).where(StaffProfile.user_id == user_id)
        user = db.session.get(User, user_id)
        profile = db.session.execute(query).scalar_one_or_none()

        if profile is None:
            return jsonify({
                "code": "invalid_profile",
                "message": "The requested profile was not found!"
            }), 404

        for property, value in verified_profile_data.items():
            setattr(profile, property, value)

        db.session.add(profile)
        db.session.commit()
        db.session.refresh(profile)

    except SQLAlchemyError as e:
        return database_error_response(e)

    return jsonify(compile_full_user_and_profile(user, profile)), 201

@app.route("/api/v1/workforce/staff/<uuid:user_id>/availability", methods=["PATCH"])
def update_profile_availability(user_id):
    data = request.get_json()
    verified_availability_data, error = validate_availability_data_payload(data)

    if error:
        return jsonify({
            "code": "invalid_request",
            "message": error
        })
    try:
        query = db.select(StaffProfile).where(StaffProfile.user_id == user_id)
        user = db.session.execute(query).scalar_one_or_none()

    except SQLAlchemyError as e:
        return database_error_response(e)

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
