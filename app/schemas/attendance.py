from datetime import datetime

from pydantic import BaseModel, Field, field_validator


class AttendanceUpdateRequest(BaseModel):
    date: str
    time: str
    group_id: int
    student_id: int
    status: int = Field(default=0, ge=0, le=2)
    reason: str | None = ""

    @field_validator("time")
    @classmethod
    def validate_time(cls, v: str) -> str:
        try:
            datetime.strptime(v, "%H:%M")
        except ValueError as err:
            raise ValueError("Time must be in HH:MM format") from err
        return v

    @field_validator("date")
    @classmethod
    def validate_date(cls, v: str) -> str:
        try:
            datetime.strptime(v, "%Y-%m-%d")
        except ValueError as err:
            raise ValueError("Date must be in YYYY-MM-DD format") from err
        return v


class StudentAttendanceRow(BaseModel):
    id: int
    tg_id: int
    name: str
    status: int
    reason: str
    is_all_day: bool
    is_attendance_exempt: bool = False


class LessonDetailsResponse(BaseModel):
    students: list[StudentAttendanceRow]
    is_homeroom: bool = False
