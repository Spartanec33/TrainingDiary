import os
from datetime import date
from typing import Annotated

import httpx
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel

app = FastAPI(title="Дневник тренировок — сервис отчётов", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:18080", "http://127.0.0.1:18080"],
    allow_methods=["GET"], allow_headers=["*"],
)
WORKOUTS_API = os.getenv("WORKOUTS_API", "http://localhost:18080").rstrip("/")


class Report(BaseModel):
    start_date: date | None
    end_date: date | None
    count: int
    total_duration: int


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=422, content={"detail": "Проверьте параметры фильтрации",
        "errors": [{"field": ".".join(map(str, e["loc"])), "message": e["msg"]} for e in exc.errors()]})


@app.get("/reports", response_model=Report, summary="Количество и суммарная длительность тренировок по фильтрам")
async def get_report(
    start_date: Annotated[date | None, Query(description="Начало периода (включительно)")] = None,
    end_date: Annotated[date | None, Query(description="Конец периода (включительно)")] = None,
    exercise: Annotated[str | None, Query(max_length=120, description="Часть названия упражнения")] = None,
):
    if start_date and end_date and start_date > end_date:
        raise HTTPException(400, "Дата начала не может быть позже даты окончания")
    params = {}
    if start_date:
        params["start_date"] = start_date.isoformat()
    if end_date:
        params["end_date"] = end_date.isoformat()
    if exercise and exercise.strip():
        params["exercise"] = exercise.strip()
    # Сервис отчётов не подключается к MongoDB. Только HTTP + JSON.
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(f"{WORKOUTS_API}/workouts", params=params)
            response.raise_for_status()
            workouts = response.json()
        if not isinstance(workouts, list):
            raise ValueError("Expected a list")
        total = sum(workout["duration"] for workout in workouts)
    except (httpx.HTTPError, ValueError, TypeError, KeyError):
        raise HTTPException(502, "Не удалось получить тренировки от основного сервиса")
    return Report(start_date=start_date, end_date=end_date, count=len(workouts), total_duration=total)
