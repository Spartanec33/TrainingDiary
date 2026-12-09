import os
import re
from datetime import date
from pathlib import Path
from typing import Annotated

from bson import ObjectId
from bson.errors import InvalidId
from fastapi import FastAPI, HTTPException, Path as ApiPath, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from pymongo import MongoClient, ReturnDocument
from pymongo.errors import PyMongoError

app = FastAPI(title="Дневник тренировок — основной сервис", version="1.0.0")
client = MongoClient(os.getenv("MONGO_URL", "mongodb://localhost:27017"),
                     serverSelectionTimeoutMS=4000)
collection = client["training_diary"]["workouts"]

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Index = Annotated[int, ApiPath(ge=0, description="Индекс упражнения, начиная с 0")]


class Exercise(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Name = Field(description="Название упражнения")
    sets: int = Field(ge=1, description="Количество подходов")
    reps: int = Field(ge=1, description="Повторений в подходе")


class Workout(BaseModel):
    model_config = ConfigDict(extra="forbid")
    date: date
    name: Name
    duration: int = Field(ge=1, description="Продолжительность в минутах")
    exercises: list[Exercise] = Field(default_factory=list)


class WorkoutResponse(Workout):
    id: str


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    errors = [{"field": ".".join(map(str, e["loc"])), "message": e["msg"]}
              for e in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": "Проверьте введённые данные", "errors": errors})


@app.exception_handler(PyMongoError)
async def database_error(request: Request, exc: PyMongoError):
    return JSONResponse(status_code=503, content={"detail": "База данных недоступна или операция не выполнена"})


def object_id(value: str):
    try:
        return ObjectId(value)
    except (InvalidId, TypeError):
        raise HTTPException(400, "Некорректный идентификатор тренировки")


def public(document):
    if document is None:
        raise HTTPException(404, "Тренировка не найдена")
    return {"id": str(document["_id"]), **{k: v for k, v in document.items() if k != "_id"}}


@app.post("/workouts", response_model=WorkoutResponse, status_code=201, summary="Создать тренировку")
def create_workout(workout: Workout):
    # mode='json' превращает дату в строку YYYY-MM-DD, подходящую для MongoDB.
    document = workout.model_dump(mode="json")
    result = collection.insert_one(document)
    document["_id"] = result.inserted_id
    return public(document)


@app.get("/workouts", response_model=list[WorkoutResponse], summary="Список, поиск и фильтрация тренировок")
def list_workouts(
    start_date: Annotated[date | None, Query(description="Начало периода (включительно)")] = None,
    end_date: Annotated[date | None, Query(description="Конец периода (включительно)")] = None,
    exercise: Annotated[str | None, Query(max_length=120, description="Часть названия упражнения")] = None,
):
    if start_date and end_date and start_date > end_date:
        raise HTTPException(400, "Дата начала не может быть позже даты окончания")
    query = {}
    if start_date or end_date:
        query["date"] = {}
        if start_date:
            query["date"]["$gte"] = start_date.isoformat()
        if end_date:
            query["date"]["$lte"] = end_date.isoformat()
    if exercise and exercise.strip():
        query["exercises.name"] = {"$regex": re.escape(exercise.strip()), "$options": "i"}
    return [public(doc) for doc in collection.find(query).sort([("date", -1), ("_id", -1)])]


@app.get("/workouts/{workout_id}", response_model=WorkoutResponse, summary="Получить тренировку")
def get_workout(workout_id: str):
    return public(collection.find_one({"_id": object_id(workout_id)}))


@app.put("/workouts/{workout_id}", response_model=WorkoutResponse, summary="Изменить тренировку целиком")
def update_workout(workout_id: str, workout: Workout):
    return public(collection.find_one_and_update(
        {"_id": object_id(workout_id)}, {"$set": workout.model_dump(mode="json")},
        return_document=ReturnDocument.AFTER))


@app.delete("/workouts/{workout_id}", status_code=204, summary="Удалить тренировку")
def delete_workout(workout_id: str):
    result = collection.delete_one({"_id": object_id(workout_id)})
    if not result.deleted_count:
        raise HTTPException(404, "Тренировка не найдена")


@app.post("/workouts/{workout_id}/exercises", response_model=WorkoutResponse, status_code=201,
          summary="Добавить упражнение")
def add_exercise(workout_id: str, exercise: Exercise):
    return public(collection.find_one_and_update(
        {"_id": object_id(workout_id)}, {"$push": {"exercises": exercise.model_dump()}},
        return_document=ReturnDocument.AFTER))


def exercise_not_found(oid):
    if collection.find_one({"_id": oid}) is None:
        raise HTTPException(404, "Тренировка не найдена")
    raise HTTPException(404, "Упражнение не найдено")


@app.put("/workouts/{workout_id}/exercises/{index}", response_model=WorkoutResponse,
         summary="Изменить отдельное упражнение")
def update_exercise(workout_id: str, index: Index, exercise: Exercise):
    oid = object_id(workout_id)
    path = f"exercises.{index}"
    document = collection.find_one_and_update(
        {"_id": oid, path: {"$exists": True}}, {"$set": {path: exercise.model_dump()}},
        return_document=ReturnDocument.AFTER)
    if document is None:
        exercise_not_found(oid)
    return public(document)


@app.delete("/workouts/{workout_id}/exercises/{index}", response_model=WorkoutResponse,
            summary="Удалить отдельное упражнение")
def delete_exercise(workout_id: str, index: Index):
    oid = object_id(workout_id)
    document = collection.find_one({"_id": oid})
    if document is None:
        raise HTTPException(404, "Тренировка не найдена")
    old = document["exercises"]
    if index >= len(old):
        raise HTTPException(404, "Упражнение не найдено")
    # Удаляем по индексу, а не по значению (одинаковые упражнения допустимы).
    # Условие с исходным массивом предотвращает потерю параллельного изменения.
    updated = collection.find_one_and_update(
        {"_id": oid, "exercises": old}, {"$set": {"exercises": old[:index] + old[index+1:]}},
        return_document=ReturnDocument.AFTER)
    if updated is None:
        raise HTTPException(409, "Список упражнений изменился. Обновите страницу")
    return public(updated)


@app.get("/health", summary="Проверка соединения с базой")
def health():
    client.admin.command("ping")
    return {"status": "ok"}


static_dir = Path(__file__).resolve().parent / "static"
app.mount("/static", StaticFiles(directory=static_dir), name="static")


@app.get("/", include_in_schema=False)
def frontend():
    return FileResponse(static_dir / "index.html")
