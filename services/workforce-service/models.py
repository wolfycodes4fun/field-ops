from sqlalchemy import (
    ARRAY,
    CheckConstraint,
    Uuid,
    Text,
    String,
    Integer,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    func,
    )
from typing import Literal

import uuid

from extensions import db

class User(db.Model):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(
            "role IN ('administrator', 'manager', 'technician')",
            name="check_user_roles"
        ),
    )

    id = db.Column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email = db.Column(String(length=256), nullable=False, unique=True)
    display_name = db.Column(String(length=128), nullable=False, unique=True)
    password_hash = db.Column(String(length=64), nullable=False)
    role = db.Column(String(length=15), nullable=False)
    is_active = db.Column(Boolean, nullable=False, default=True)
    created_at = db.Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at = db.Column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())

class StaffProfile(db.Model):
    __tablename__ = "profiles"
    __table_args__ = (
        CheckConstraint(
            "default_shift IN ('DAY', 'EVENING', 'NIGHT')",
            name="check_default_shift_time"
        ),
        CheckConstraint(
            "working_days <@ ARRAY[1,2,3,4,5,6,7] AND cardinality(working_days) > 0",
            name="check_validity_of_working_days"
        )
    )

    id = db.Column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = db.Column(Uuid(as_uuid=True), ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    full_name = db.Column(String(length=256), nullable=False)
    job_title = db.Column(String(length=64), nullable=False)
    team = db.Column(String(length=64))
    phone = db.Column(String(length=32))
    employee_number = db.Column(String(length=128), nullable=False, unique=True)
    default_shift = db.Column(String(length=32), nullable=False)
    working_days = db.Column(ARRAY(Integer), nullable=False, default=[1,2,3,4,5], server_default="{1,2,3,4,5}")
    created_at = db.Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at = db.Column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())

class UnavailabilityWindow():
    __tablename__ = "unavailability_windows"
    __table_args__ = (
        CheckConstraint(
            "type IN ('LEAVE', 'SICK', 'TRAINING', 'OTHER')",
            name="check_valid_excuse_types"
        )
    )

    id = db.Column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    staff_id = db.Column(Uuid(as_uuid=True), ForeignKey('profiles.id', ondelete='CASCADE'), nullable=False)
    start_date = db.Column(Date(), nullable=False)
    end_date = db.Column(Date(), nullable=False)
    type = db.Column(String(length=32), nullable=False)
    note = db.Column(Text(length=256))
    created_by = db.Column(Uuid(as_uuid=True), nullable=False)
    